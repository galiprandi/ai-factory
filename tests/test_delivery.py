"""Offline tests for the MP-14 git-delivery lifecycle wrapper.

All git transport happens against local bare repositories in temporary
directories — no network. PR opening uses a faked GitHub API seam.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_github import adapter as adapter_module
from ai_factory_github.adapter import GitHubApi
from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.delivery import (
    DeliveryError,
    NonDeliveryError,
    build_prompt,
    delivery_context_checkpoint,
    delivery_context_from_checkpoint,
    finalize_delivery,
    prepare_delivery,
)
from ai_factory_runtime.routing import RoutingBlockError
from tests.test_github_adapter import ACTOR_EMAIL, ACTOR_NAME, RepoFixture, actor_commit, git, make_secret

PITCH_WITH_BLOCK = """---
target_repository: {repo}
base_branch: main
---

# Test pitch

Build the thing.
"""


def make_triggering_event(repo: str) -> dict:
    return {
        "id": "11111111-2222-4333-8444-555555555555",
        "type": "ai_factory.pitch.approved.v1",
        "data": {
            "title": "test pitch",
            "pitch_text": PITCH_WITH_BLOCK.format(repo=repo),
        },
    }


def builder_actor():
    catalog = load_actor_catalog("contracts/actors/actor-catalog.v1.json")
    return catalog.actor_for_type("ai_factory.pitch.approved.v1")


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object]] = []

    def request(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if method == "GET":
            return 200, []
        return 201, {"number": 42, "html_url": "https://example.test/pr/42"}


class DeliveryLifecycleTest(unittest.TestCase):
    def test_prepare_delivery_clones_credential_free_workdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = RepoFixture(root)
            event = make_triggering_event(str(fixture.bare))
            actor = builder_actor()
            assert actor is not None
            context = prepare_delivery(
                actor=actor,
                triggering_event=event,
                job_id="job-1",
                workdir_root=root / "workdirs",
                secret=make_secret(),
            )
            self.assertEqual(context.routing.target_repository, str(fixture.bare))
            self.assertEqual(context.routing.base_branch, "main")
            self.assertEqual(context.branch, "ai-factory/11111111-2222-4333-8444-555555555555")
            self.assertTrue((context.workdir / ".git").exists())
            self.assertEqual(context.base_sha, fixture.base_sha)
            # The MP-11 invariant: prepare receipt certifies the credential scan.
            self.assertEqual(context.prepare_receipt["credential_scan"]["token_occurrences"], 0)

    def test_prepare_delivery_fails_closed_without_routing_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = RepoFixture(root)
            event = make_triggering_event(str(fixture.bare))
            event["data"]["pitch_text"] = "# no block here\n"
            actor = builder_actor()
            assert actor is not None
            with self.assertRaises(RoutingBlockError):
                prepare_delivery(
                    actor=actor,
                    triggering_event=event,
                    job_id="job-2",
                    workdir_root=root / "workdirs",
                    secret=make_secret(),
                )

    def test_finalize_delivery_pushes_and_opens_pr(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = RepoFixture(root)
            event = make_triggering_event(str(fixture.bare))
            actor = builder_actor()
            assert actor is not None
            secret = make_secret()
            context = prepare_delivery(
                actor=actor,
                triggering_event=event,
                job_id="job-3",
                workdir_root=root / "workdirs",
                secret=secret,
            )
            actor_commit(context.workdir, "hello.txt", "hello world\n", name="ai-factory-builder", email="ai-factory-builder@ai-factory.local")
            pr_calls = []

            def fake_open_pr(*, repo, branch, base, title, body, secret):
                pr_calls.append({"repo": repo, "branch": branch, "base": base})
                return {
                    "created": True,
                    "already_existed": False,
                    "pr_number": 42,
                    "pr_url": "https://example.test/pr/42",
                    "branch": branch,
                    "base": base,
                }

            # open_pr's GitHub API seam needs real HTTP even in loopback-free
            # offline tests; the MP-11 adapter suite covers it against faked
            # API seams. Here the lifecycle orchestration is under test.
            with unittest.mock.patch("ai_factory_runtime.delivery.open_pr", side_effect=fake_open_pr):
                receipt = finalize_delivery(context, secret=secret)
            self.assertEqual(pr_calls[0]["base"], "main")
            self.assertEqual(pr_calls[0]["branch"], context.branch)
            self.assertTrue(receipt["push"]["pushed"])
            self.assertFalse(receipt["push"]["force"])
            self.assertEqual(receipt["pull_request"]["pr_number"], 42)
            self.assertEqual(receipt["credential_rescan"]["token_occurrences"], 0)
            self.assertEqual(
                fixture.ref_sha(f"refs/heads/{context.branch}"),
                receipt["head_sha"],
            )

    def test_finalize_delivery_empty_delivery_is_non_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = RepoFixture(root)
            event = make_triggering_event(str(fixture.bare))
            actor = builder_actor()
            assert actor is not None
            secret = make_secret()
            context = prepare_delivery(
                actor=actor,
                triggering_event=event,
                job_id="job-4",
                workdir_root=root / "workdirs",
                secret=secret,
            )
            # The agent exits without committing anything.
            with self.assertRaises(NonDeliveryError):
                finalize_delivery(context, secret=secret)
            # Nothing was pushed.
            self.assertIsNone(fixture.ref_sha(f"refs/heads/{context.branch}"))

    def test_finalize_delivery_credential_hit_refuses_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = RepoFixture(root)
            event = make_triggering_event(str(fixture.bare))
            actor = builder_actor()
            assert actor is not None
            secret = make_secret()
            context = prepare_delivery(
                actor=actor,
                triggering_event=event,
                job_id="job-5",
                workdir_root=root / "workdirs",
                secret=secret,
            )
            actor_commit(context.workdir, "leak.txt", secret.token + "\n", name="ai-factory-builder", email="ai-factory-builder@ai-factory.local")
            with self.assertRaisesRegex(DeliveryError, "credential scan"):
                finalize_delivery(context, secret=secret)
            self.assertIsNone(fixture.ref_sha(f"refs/heads/{context.branch}"))

    def test_delivery_context_checkpoint_roundtrip_is_credential_free(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = RepoFixture(root)
            event = make_triggering_event(str(fixture.bare))
            actor = builder_actor()
            assert actor is not None
            secret = make_secret()
            context = prepare_delivery(
                actor=actor,
                triggering_event=event,
                job_id="job-checkpoint",
                workdir_root=root / "workdirs",
                secret=secret,
            )
            document = delivery_context_checkpoint(context)
            serialized = json.dumps(document, sort_keys=True)
            self.assertNotIn(secret.token, serialized)
            recovered = delivery_context_from_checkpoint(document)
            self.assertEqual(recovered.workdir, context.workdir)
            self.assertEqual(recovered.branch, context.branch)
            self.assertEqual(recovered.base_sha, context.base_sha)
            self.assertEqual(recovered.routing.target_repository, context.routing.target_repository)

    def test_finalize_delivery_marks_external_operation_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = RepoFixture(root)
            event = make_triggering_event(str(fixture.bare))
            actor = builder_actor()
            assert actor is not None
            secret = make_secret()
            context = prepare_delivery(
                actor=actor,
                triggering_event=event,
                job_id="job-windows",
                workdir_root=root / "workdirs",
                secret=secret,
            )
            actor_commit(context.workdir, "hello.txt", "hello\n", name="ai-factory-builder", email="ai-factory-builder@ai-factory.local")
            stages = []

            def fake_open_pr(*, repo, branch, base, title, body, secret):
                return {"created": True, "already_existed": False, "pr_number": 42, "pr_url": "https://example.test/pr/42", "branch": branch, "base": base}

            with unittest.mock.patch("ai_factory_runtime.delivery.open_pr", side_effect=fake_open_pr):
                finalize_delivery(context, secret=secret, checkpoint=lambda stage, **_fields: stages.append(stage))
            self.assertIn("delivery-push-started", stages)
            self.assertLess(stages.index("delivery-push-started"), stages.index("delivery-push-completed"))
            self.assertLess(stages.index("delivery-open-pr-started"), stages.index("delivery-open-pr-completed"))
            self.assertEqual(stages[-1], "delivery-finalized")


class PromptTemplateTest(unittest.TestCase):
    def test_prompt_embeds_pitch_and_instructions(self):
        prompt = build_prompt(pitch_text="PITCH-TEXT-MARKER")
        self.assertIn("PITCH-TEXT-MARKER", prompt)
        self.assertIn("/work", prompt)
        self.assertIn("Delivery is not your job", prompt)
        self.assertIn("request_human_help", prompt)

    def test_prompt_makes_contradiction_a_stop_condition(self):
        # Adjudicated (silent-reconciliation defect): internal contradiction must
        # stop the builder into request_human_help, never a self-authored reshape.
        prompt = build_prompt(pitch_text="x")
        self.assertIn("STOP CONDITION", prompt)
        self.assertIn("contradict", prompt)
        self.assertIn("Do NOT implement a reconciliation", prompt)
        self.assertIn("request_human_help", prompt)
        # mere ambiguity may be reconciled but never silently
        self.assertIn("never reconcile silently", prompt)


if __name__ == "__main__":
    unittest.main()
