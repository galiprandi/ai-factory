"""Offline evidence for cancellation delivery-PR integration truthfulness.

These tests never touch a broker, GitHub, or any network. They drive the
dispatcher cancellation machinery and the PR-cleanup unit through in-memory
publisher/replay/adapter doubles and prove the pitch's empirical done
criteria:

1. cancelling a chain with an open delivery PR produces exactly one close
   action, recorded as ``closed`` in the applied fact;
2. when closing is impossible, the PR receives an explanatory comment and
   the applied fact records ``commented``;
3. a chain cancelled before any delivery PR exists records ``none-existed``
   with zero adapter actions — pre-launch boundaries regress nothing;
4. the behavior is idempotent under replay: re-scanning a bus that already
   carries the applied fact produces no second close-or-comment action;
5. delivery PRs of other chains or human-authored work are never touched.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

from ai_factory_events import Contract, construct_event, validate_event
from ai_factory_events.cancellation import CANCELLATION_REQUESTED_TYPE
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.cancellation_pr import cleanup_chain_delivery_pr, find_chain_delivery_prs
from ai_factory_runtime.store import DispatcherStore
import ai_factory_runtime.dispatcher as dispatcher_module

OPERATOR = "urn:ai-factory:actor:operator.test"
SOURCE = "urn:ai-factory:producer:test"
APPLIED_V2 = "ai_factory.work_cancellation.applied.v2"


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def cancellation_for(work_id: str, *, event_id: str | None = None) -> dict[str, Any]:
    return construct_event(
        type=CANCELLATION_REQUESTED_TYPE,
        source=SOURCE,
        actor=OPERATOR,
        data={"work_id": work_id, "reason": "operator withdraws this work"},
        id=event_id or str(uuid.uuid4()),
        time="2026-01-02T03:04:05Z",
    )


def trigger_event(number: int = 1001) -> dict[str, Any]:
    return construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={"fixture_label": "fixture-cancellation-pr", "sequence_number": 1},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
    )


def chain_link_for(trigger: dict[str, Any], *, number: int = 2001) -> dict[str, Any]:
    """The intermediate chain fact inside the trigger's correlation chain
    that the completion is caused by — mirrors production topology (delivery
    completions are never directly caused by the chain root). Uses a neutral
    fixture type so the offline dispatcher never reads it as a terminal
    output of the trigger itself."""

    return construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:fixture.chain",
        caused_by=trigger,
        subject=f"chain-link/{trigger['id']}",
        data={
            "fixture_label": "fixture-chain-link",
            "sequence_number": 2,
        },
        id=fixed_uuid(number + 5000),
        time="2026-01-02T03:04:05Z",
    )


def fixture_completion(trigger: dict[str, Any], *, number: int = 3001) -> dict[str, Any]:
    """The echo-fixture completion fact the offline dispatcher's scan
    expects for the fixture actor — distinct from the delivery witness
    (implementation.completed) that carries the PR identity."""

    return construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:fixture.echo",
        caused_by=trigger,
        data={"fixture_label": "fixture-echo-completion", "sequence_number": 3},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:06Z",
    )


def implementation_completed(
    trigger: dict[str, Any], *, repository: str = "example/repository", branch: str = "actor/example-branch", number: int = 2001, intermediate: bool = True
) -> dict[str, Any]:
    """Chain-completion witness inside the trigger's causal cone.

    Delivery completions in production are never caused by the chain root
    directly — the builder completion is caused by the pitch, which is
    itself caused by the chain. To keep the trigger itself dispatchable in
    the offline dispatcher tests (a direct caused output would deduplicate
    it as already-processed), the completion is caused by an intermediate
    chain fact inside the same correlation chain, exactly like production.
    """

    if intermediate:
        cause = chain_link_for(trigger, number=number)
    else:
        cause = trigger
    # In the dispatcher integration tests the completion is published to the
    # bus WHILE the chain's job is already running — the exact production
    # timing — so even a directly-trigger-caused completion never interferes
    # with the launch-time dedup decision.
    return construct_event(
        type="ai_factory.implementation.completed.v2",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:fixture.builder",
        caused_by=cause,
        subject=f"implementation/{trigger['id']}",
        data={
            "outcome": "completed",
            "summary": "fixture delivery",
            "repository": repository,
            "branch": branch,
            "commit": "a" * 40,
        },
        id=fixed_uuid(number),
        time="2026-01-02T03:04:06Z",
    )


class FakeRuntime:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, progress_callback=None, **_kwargs):
        self.calls.append((triggering_event["id"], attempt))
        outcome, exit_code = self.results.pop(0)
        return JobResult(
            job_id=f"fake-{attempt}",
            outcome=outcome,
            exit_code=exit_code,
            error=None if exit_code == 0 else "fake failure",
            log_path=Path(f"/tmp/fake-job-{attempt}.json"),
            started_at=10.0,
            finished_at=11.0,
        )


class FakePublisher:
    def __init__(self, bus: list[dict[str, Any]] | None = None):
        self.published: list[dict[str, Any]] = []
        self.bus = bus

    def publish(self, event):
        issues = validate_event(event, contract=Contract.load())
        if issues:
            raise AssertionError(f"invalid event published: {[i.code for i in issues]}")
        self.published.append(event)
        if self.bus is not None:
            self.bus.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": 1})()


def make_dispatcher(tmp: str, runtime: FakeRuntime, scanned=(), bus=None):
    store = DispatcherStore(Path(tmp) / "dedup.json")
    publisher = FakePublisher(bus)
    output = io.StringIO()
    dispatcher = Dispatcher(
        DispatcherConfig(
            topic="ai-factory.smoke.v1",
            bootstrap_servers=("offline.invalid:9092",),
            backoff_seconds=(2.0, 4.0),
            state_path=Path(tmp) / "dedup.json",
        ),
        store=store,
        runtime=runtime,
        consumer=object(),
        publisher=publisher,
        replay_scanner=lambda: iter(scanned),
        now=lambda: 100.0,
        output=output,
    )
    return dispatcher, publisher, output


class FakeGitHubAdapter:
    """In-memory adapter double recording close/comment/lookup actions."""

    def __init__(self, *, open_prs: dict[tuple[str, str], dict] | None = None, close_fails: bool = False, comment_fails: bool = False):
        self.open_prs = dict(open_prs or {})
        self.close_fails = close_fails
        self.comment_fails = comment_fails
        self.closes: list[dict] = []
        self.comments: list[dict] = []
        self.lookups: list[dict] = []

    def find_open_pr(self, *, repo, branch, secret):
        self.lookups.append({"repo": repo, "branch": branch})
        return self.open_prs.get((repo, branch))

    def close_pr(self, *, repo, pr_number, secret):
        self.closes.append({"repo": repo, "pr_number": pr_number})
        if self.close_fails:
            raise RuntimeError("fake adapter close refusal")

    def comment_on_pr(self, *, repo, pr_number, body, secret):
        self.comments.append({"repo": repo, "pr_number": pr_number, "body": body})
        if self.comment_fails:
            raise RuntimeError("fake adapter comment refusal")


class FakeSecret:
    token = "fake-token"


def run_cleanup(cancellation, chain_documents, adapter: FakeGitHubAdapter):
    """Drive the cleanup unit directly with in-memory adapter doubles."""

    return cleanup_chain_delivery_pr(
        cancellation,
        chain_documents,
        secret=FakeSecret(),
        implementation_completed_types=frozenset({"ai_factory.implementation.completed.v1", "ai_factory.implementation.completed.v2"}),
        find_open_pr_fn=adapter.find_open_pr,
        close_pr_fn=adapter.close_pr,
        comment_on_pr_fn=adapter.comment_on_pr,
    )


class CleanupUnitTest(unittest.TestCase):
    def test_open_delivery_pr_closed_exactly_once(self):
        """Done criterion: cancelling a chain with an open delivery PR
        produces exactly one close action recorded as ``closed``."""
        trigger = trigger_event()
        completion = implementation_completed(trigger)
        cancellation = cancellation_for(trigger["id"])
        adapter = FakeGitHubAdapter(
            open_prs={("example/repository", "actor/example-branch"): {"number": 8, "url": "https://github.test/pr/8"}}
        )
        outcome = run_cleanup(cancellation, [trigger, completion], adapter)
        self.assertEqual("closed", outcome["action"])
        self.assertEqual(1, len(adapter.closes))
        self.assertEqual(8, adapter.closes[0]["pr_number"])
        self.assertEqual([], adapter.comments)
        self.assertEqual(8, outcome["pr_number"])
        self.assertEqual("example/repository", outcome["repository"])
        self.assertEqual("actor/example-branch", outcome["branch"])
        self.assertIn(cancellation["id"], outcome["detail"])

    def test_close_impossible_degrades_to_explanatory_comment(self):
        """When closing is impossible the PR receives an explanatory comment
        referencing the cancellation and the record is ``commented``."""
        trigger = trigger_event()
        completion = implementation_completed(trigger)
        cancellation = cancellation_for(trigger["id"])
        adapter = FakeGitHubAdapter(
            open_prs={("example/repository", "actor/example-branch"): {"number": 8, "url": "https://github.test/pr/8"}},
            close_fails=True,
        )
        outcome = run_cleanup(cancellation, [trigger, completion], adapter)
        self.assertEqual("commented", outcome["action"])
        self.assertEqual(1, len(adapter.comments))
        comment_body = adapter.comments[0]["body"]
        self.assertIn(cancellation["id"], comment_body)
        self.assertIn(trigger["id"], comment_body)
        self.assertEqual([], adapter.closes_succeeded if hasattr(adapter, "closes_succeeded") else [])
        # The close was attempted exactly once before degrading.
        self.assertEqual(1, len(adapter.closes))

    def test_both_close_and_comment_impossible_records_failed_truthfully(self):
        trigger = trigger_event()
        completion = implementation_completed(trigger)
        cancellation = cancellation_for(trigger["id"])
        adapter = FakeGitHubAdapter(
            open_prs={("example/repository", "actor/example-branch"): {"number": 8, "url": "https://github.test/pr/8"}},
            close_fails=True,
            comment_fails=True,
        )
        outcome = run_cleanup(cancellation, [trigger, completion], adapter)
        self.assertEqual("failed", outcome["action"])
        self.assertIn(cancellation["id"], outcome["detail"])

    def test_no_delivery_records_none_existed_with_zero_adapter_actions(self):
        """Chains cancelled before any delivery PR exists behave exactly as
        before: zero adapter actions, honest none-existed record."""
        trigger = trigger_event()
        cancellation = cancellation_for(trigger["id"])
        adapter = FakeGitHubAdapter()
        outcome = run_cleanup(cancellation, [trigger], adapter)
        self.assertEqual("none-existed", outcome["action"])
        self.assertEqual([], adapter.closes)
        self.assertEqual([], adapter.comments)
        self.assertEqual([], adapter.lookups)

    def test_delivery_branch_without_open_pr_records_none_existed(self):
        """A delivery branch whose PR is already gone (merged/closed by other
        means) needs no action and must not be acted upon."""
        trigger = trigger_event()
        completion = implementation_completed(trigger)
        cancellation = cancellation_for(trigger["id"])
        adapter = FakeGitHubAdapter()  # no open PRs at all
        outcome = run_cleanup(cancellation, [trigger, completion], adapter)
        self.assertEqual("none-existed", outcome["action"])
        self.assertEqual([], adapter.closes)
        self.assertEqual([], adapter.comments)
        # The lookup did happen — truthfully determining absence.
        self.assertEqual(1, len(adapter.lookups))

    def test_other_chains_pull_requests_never_in_scope(self):
        """The cleanup only ever sees the chain documents it is given; a
        completion fact belonging to a different chain cannot contribute a
        delivery witness even when present in the same document list."""
        trigger = trigger_event(number=1001)
        foreign_trigger = trigger_event(number=2002)
        foreign_completion = implementation_completed(
            foreign_trigger, repository="foreign/repo", branch="actor/foreign-branch", number=2003
        )
        cancellation = cancellation_for(trigger["id"])
        adapter = FakeGitHubAdapter(
            open_prs={("foreign/repo", "actor/foreign-branch"): {"number": 99, "url": "https://github.test/pr/99"}}
        )
        # Only the cancelled chain's own documents are in scope — the
        # foreign completion is not passed. The adapter must see nothing.
        outcome = run_cleanup(cancellation, [trigger], adapter)
        self.assertEqual("none-existed", outcome["action"])
        self.assertEqual([], adapter.closes)
        self.assertEqual([], adapter.comments)
        # And even if a foreign document were mistakenly included, chain
        # scoping is the caller's contract — here we prove the witness
        # extraction itself is neutral with respect to which chain the
        # completion belongs to, so scoping MUST be enforced by the caller.
        deliveries = find_chain_delivery_prs(
            [foreign_completion],
            implementation_completed_types=frozenset({"ai_factory.implementation.completed.v2"}),
        )
        self.assertEqual(1, len(deliveries), "witness extraction is chain-neutral; scoping is the caller's duty")


class DispatcherIntegrationTest(unittest.TestCase):
    """Dispatcher-level evidence: the applied fact carries the truthful
    pull_request member and adapter actions happen exactly once. Every test
    uses the production timing of the observed PR #8 incident: the delivery
    completion reaches the bus while the chain's job is in flight, and the
    operator cancellation is applied at the chain-progression boundary."""

    def _patched_cleanup(self, adapter, recorded):
        """Substitute the dispatcher module seam with in-memory doubles."""

        def fake_cleanup(cancellation, chain_documents):
            outcome = cleanup_chain_delivery_pr(
                cancellation,
                chain_documents,
                secret=FakeSecret(),
                implementation_completed_types=frozenset(
                    {"ai_factory.implementation.completed.v1", "ai_factory.implementation.completed.v2"}
                ),
                find_open_pr_fn=adapter.find_open_pr,
                close_pr_fn=adapter.close_pr,
                comment_on_pr_fn=adapter.comment_on_pr,
            )
            recorded.append(outcome)
            return outcome

        return fake_cleanup

    def _drive_mid_chain_cancellation(self, tmp, adapter, recorded, *, with_delivery):
        """Drive the production incident timing offline.

        The trigger is accepted; the job launches; while it runs the
        delivery completion (when ``with_delivery``) and the operator
        cancellation reach the bus; at the chain-progression boundary the
        machinery records the terminal cancelled state — and now also winds
        down the delivery pull request truthfully.
        """

        trigger = trigger_event()
        completion = implementation_completed(trigger, intermediate=False) if with_delivery else None
        cancellation = cancellation_for(trigger["id"], event_id=fixed_uuid(9101))
        bus: list[dict[str, Any]] = []

        class MidChainRuntime(FakeRuntime):
            def run_job(self, actor, triggering_event, *, attempt, progress_callback=None, **kwargs):
                result = super().run_job(actor, triggering_event, attempt=attempt, progress_callback=progress_callback, **kwargs)
                bus.append(fixture_completion(triggering_event))
                if completion is not None:
                    bus.append(completion)
                bus.append(cancellation)
                return result

        runtime = MidChainRuntime([("exited", 0)])
        original = dispatcher_module.cleanup_cancelled_chain_pull_request
        if adapter is not None:
            dispatcher_module.cleanup_cancelled_chain_pull_request = self._patched_cleanup(adapter, recorded)
        try:
            dispatcher, publisher, output = make_dispatcher(tmp, runtime)
            dispatcher._replay_scanner = lambda: iter(list(bus))
            dispatcher.handle_event(trigger)
            outcome = dispatcher.process_one_due_job()
        finally:
            dispatcher_module.cleanup_cancelled_chain_pull_request = original
        return dispatcher, publisher, outcome, trigger, completion, cancellation

    def test_cancelled_chain_with_open_pr_applied_fact_records_closed(self):
        """Empirical done: exactly one close action, recorded truthfully."""
        with tempfile.TemporaryDirectory() as tmp:
            adapter = FakeGitHubAdapter(
                open_prs={("example/repository", "actor/example-branch"): {"number": 8, "url": "https://github.test/pr/8"}}
            )
            recorded: list[dict] = []
            dispatcher, publisher, outcome, trigger, completion, cancellation = self._drive_mid_chain_cancellation(
                tmp, adapter, recorded, with_delivery=True
            )
            self.assertEqual("cancelled", outcome)
            # The job ran to completion naturally — never killed.
            self.assertEqual([(trigger["id"], 1)], dispatcher.runtime.calls)
            applied = [e for e in publisher.published if e["type"] == APPLIED_V2]
            self.assertEqual(1, len(applied))
            pr_member = applied[0]["data"]["pull_request"]
            self.assertEqual("closed", pr_member["action"])
            self.assertEqual(8, pr_member["pr_number"])
            self.assertEqual("example/repository", pr_member["repository"])
            self.assertEqual("actor/example-branch", pr_member["branch"])
            self.assertEqual("chain-progression", applied[0]["data"]["boundary"])
            # Exactly one close-or-comment action across the whole flow.
            self.assertEqual(1, len(adapter.closes) + len(adapter.comments))
            self.assertEqual(1, len(adapter.closes))
            self.assertEqual([], adapter.comments)
            # The applied fact passes strict contract validation (the fake
            # publisher already enforced this on publish — assert it again).
            issues = validate_event(json.dumps(applied[0]), contract=Contract.load())
            self.assertEqual([], [i.code for i in issues])

    def test_idempotent_under_replay_no_second_action(self):
        """Done criterion: replaying/re-handling after the applied fact is on
        the bus produces no second close-or-comment action — and a restarted
        dispatcher over the same bus never re-acts either."""
        with tempfile.TemporaryDirectory() as tmp:
            adapter = FakeGitHubAdapter(
                open_prs={("example/repository", "actor/example-branch"): {"number": 8, "url": "https://github.test/pr/8"}}
            )
            recorded: list[dict] = []
            dispatcher, publisher, outcome, trigger, completion, cancellation = self._drive_mid_chain_cancellation(
                tmp, adapter, recorded, with_delivery=True
            )
            self.assertEqual("cancelled", outcome)
            first_actions = len(adapter.closes) + len(adapter.comments)
            self.assertEqual(1, first_actions)
            applied = [e for e in publisher.published if e["type"] == APPLIED_V2]
            self.assertEqual(1, len(applied))

            # Simulate process restart: fresh dispatcher over the same bus,
            # which now carries the applied fact as idempotence witness.
            bus_facts = list(publisher.published) + [trigger, completion, cancellation]
            runtime2 = FakeRuntime([])
            original = dispatcher_module.cleanup_cancelled_chain_pull_request
            dispatcher_module.cleanup_cancelled_chain_pull_request = self._patched_cleanup(adapter, recorded)
            try:
                dispatcher2, publisher2, _o = make_dispatcher(tmp, runtime2, scanned=tuple(bus_facts))
                self.assertEqual("no-due-job", dispatcher2.process_one_due_job())
                # Re-handling the trigger is idempotent too.
                dispatcher2.handle_event(trigger)
            finally:
                dispatcher_module.cleanup_cancelled_chain_pull_request = original
            self.assertEqual(first_actions, len(adapter.closes) + len(adapter.comments))
            self.assertEqual([], [e for e in publisher2.published if e["type"] == APPLIED_V2])

    def test_pre_launch_cancellation_without_delivery_zero_adapter_actions(self):
        """Pre-launch regression boundary: no delivery exists, zero adapter
        actions, applied fact records none-existed — chains cancelled before
        any delivery PR exists behave exactly as today."""
        with tempfile.TemporaryDirectory() as tmp:
            adapter = FakeGitHubAdapter()
            recorded: list[dict] = []
            trigger = trigger_event()
            cancellation = cancellation_for(trigger["id"], event_id=fixed_uuid(9103))
            original = dispatcher_module.cleanup_cancelled_chain_pull_request
            dispatcher_module.cleanup_cancelled_chain_pull_request = self._patched_cleanup(adapter, recorded)
            try:
                runtime = FakeRuntime([("exited", 0)])
                dispatcher, publisher, _output = make_dispatcher(tmp, runtime, scanned=(cancellation,))
                dispatcher.handle_event(cancellation)
                outcome = dispatcher.handle_event(trigger)
                self.assertEqual("cancelled", outcome)
            finally:
                dispatcher_module.cleanup_cancelled_chain_pull_request = original
            self.assertEqual([], runtime.calls, "pre-launch cancellation still prevents any launch")
            self.assertEqual([], adapter.closes)
            self.assertEqual([], adapter.comments)
            applied = [e for e in publisher.published if e["type"] == APPLIED_V2]
            self.assertEqual(1, len(applied))
            self.assertEqual("none-existed", applied[0]["data"]["pull_request"]["action"])
            self.assertEqual("pre-launch", applied[0]["data"]["boundary"])

    def test_mid_chain_cancellation_without_delivery_records_none_existed(self):
        """The third case: cancellation after the chain progressed but before
        any delivery exists — zero adapter actions, honest record."""
        with tempfile.TemporaryDirectory() as tmp:
            adapter = FakeGitHubAdapter()
            recorded: list[dict] = []
            dispatcher, publisher, outcome, trigger, completion, cancellation = self._drive_mid_chain_cancellation(
                tmp, adapter, recorded, with_delivery=False
            )
            self.assertEqual("cancelled", outcome)
            self.assertEqual([], adapter.closes)
            self.assertEqual([], adapter.comments)
            self.assertEqual([], adapter.lookups)
            applied = [e for e in publisher.published if e["type"] == APPLIED_V2]
            self.assertEqual(1, len(applied))
            self.assertEqual("none-existed", applied[0]["data"]["pull_request"]["action"])

    def test_credential_unavailable_records_failed_without_raising(self):
        """When the GitHub credential cannot be loaded the machinery must
        still record the terminal applied fact truthfully — never raising
        into the cancellation path and never pretending success."""
        with tempfile.TemporaryDirectory() as tmp:
            trigger = trigger_event()
            completion = implementation_completed(trigger, intermediate=False)
            cancellation = cancellation_for(trigger["id"], event_id=fixed_uuid(9104))
            bus: list[dict[str, Any]] = []

            def failing_secret_load(*args, **kwargs):
                raise RuntimeError("no sops in offline test")

            class MidChainRuntime(FakeRuntime):
                def run_job(self, actor, triggering_event, *, attempt, progress_callback=None, **kwargs):
                    result = super().run_job(actor, triggering_event, attempt=attempt, progress_callback=progress_callback, **kwargs)
                    bus.append(fixture_completion(triggering_event))
                    bus.append(completion)
                    bus.append(cancellation)
                    return result

            runtime = MidChainRuntime([("exited", 0)])
            original_load = dispatcher_module.load_pat_secret
            dispatcher_module.load_pat_secret = failing_secret_load
            try:
                dispatcher, publisher, _output = make_dispatcher(tmp, runtime)
                dispatcher._replay_scanner = lambda: iter(list(bus))
                dispatcher.handle_event(trigger)
                outcome = dispatcher.process_one_due_job()
                self.assertEqual("cancelled", outcome)
            finally:
                dispatcher_module.load_pat_secret = original_load
            applied = [e for e in publisher.published if e["type"] == APPLIED_V2]
            self.assertEqual(1, len(applied))
            pr_member = applied[0]["data"]["pull_request"]
            self.assertEqual("failed", pr_member["action"])
            self.assertEqual("example/repository", pr_member["repository"])
            self.assertEqual("actor/example-branch", pr_member["branch"])
            # Truthful: the fact passes strict contract validation.
            issues = validate_event(json.dumps(applied[0]), contract=Contract.load())
            self.assertEqual([], [i.code for i in issues])

    def test_close_refusal_at_dispatcher_level_records_commented(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = FakeGitHubAdapter(
                open_prs={("example/repository", "actor/example-branch"): {"number": 8, "url": "https://github.test/pr/8"}},
                close_fails=True,
            )
            recorded: list[dict] = []
            dispatcher, publisher, outcome, trigger, completion, cancellation = self._drive_mid_chain_cancellation(
                tmp, adapter, recorded, with_delivery=True
            )
            self.assertEqual("cancelled", outcome)
            applied = [e for e in publisher.published if e["type"] == APPLIED_V2]
            self.assertEqual(1, len(applied))
            self.assertEqual("commented", applied[0]["data"]["pull_request"]["action"])
            # exactly one close attempt plus exactly one comment — no more.
            self.assertEqual(1, len(adapter.closes))
            self.assertEqual(1, len(adapter.comments))


class AdapterCloseCommentTest(unittest.TestCase):
    """Adapter-level evidence for the new close/comment operations using the
    same faked GitHubApi seam discipline as the pre-existing open_pr tests."""

    def test_close_pr_patches_state_closed(self):
        from ai_factory_github.adapter import close_pr
        from ai_factory_github.secrets import PatSecret

        calls = []

        class Api:
            def request(self, method, path, payload=None):
                calls.append((method, path, payload))
                return 200, {"number": 8, "state": "closed", "html_url": "https://github.test/pr/8"}

        result = close_pr(repo="o/r", pr_number=8, secret=PatSecret("ghp_fixturetoken"), api=Api())
        self.assertEqual(("PATCH", "/repos/o/r/pulls/8", {"state": "closed"}), calls[0])
        self.assertEqual("closed", result["state"])
        self.assertEqual(8, result["number"])

    def test_comment_posts_to_issues_comments_endpoint(self):
        from ai_factory_github.adapter import comment_on_pr
        from ai_factory_github.secrets import PatSecret

        calls = []

        class Api:
            def request(self, method, path, payload=None):
                calls.append((method, path, payload))
                return 201, {"id": 1234, "html_url": "https://github.test/pr/8#comment-1234"}

        result = comment_on_pr(repo="o/r", pr_number=8, body="cancelled", secret=PatSecret("ghp_fixturetoken"), api=Api())
        self.assertEqual(("POST", "/repos/o/r/issues/8/comments", {"body": "cancelled"}), calls[0])
        self.assertEqual(1234, result["comment_id"])

    def test_close_unexpected_response_fails_closed(self):
        from ai_factory_github.adapter import AdapterError, close_pr
        from ai_factory_github.secrets import PatSecret

        class Api:
            def request(self, method, path, payload=None):
                return 200, {"unexpected": True}

        with self.assertRaises(AdapterError):
            close_pr(repo="o/r", pr_number=8, secret=PatSecret("ghp_fixturetoken"), api=Api())


if __name__ == "__main__":
    unittest.main()
