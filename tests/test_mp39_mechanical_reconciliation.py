"""MP-39 offline tests: deterministic pre-merge mechanical reconciliation.

Acceptance-criteria evidence, all offline (local bare git remotes, every
GitHub API seam faked, no network):

(a) adjacent-line/append fixture: a delivery branch aged by mechanical
    sibling merges is reconciled (conflicts resolved deterministically),
    VERIFIED against the repository validation gate before any push, pushed,
    and merged end-to-end WITHOUT consuming any agent correction budget;
(b) semantic fixture (same-region opposing edits) is correctly classified,
    NOT force-resolved, and routed to the correction loop with the exact
    reconciliation facts attached;
(c) verification failure on a reconciled tree results in NO branch mutation
    and truthful facts;
(d) the e3942659 escalation class is impossible by construction: mechanical
    conflicts never enter the agent correction budget — budget accounting
    regression coverage;
(e) contract evidence: the reconciliation facts are contract-validated.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_events import validate_event
from ai_factory_github.adapter import (
    apply_merge_tree,
    capture_conflict_evidence,
)
from ai_factory_runtime.delivery import (
    MECHANICAL_CLASSIFICATION_MECHANICAL,
    MECHANICAL_CLASSIFICATION_SEMANTIC,
    ReconciliationVerificationError,
    attempt_mechanical_reconciliation,
    classify_conflict_hunk,
    classify_conflicts,
    validate_reconciled_tree,
)

from tests.test_dispatcher_audit import (
    FakeRuntime,
    audit_event,
    implementation_event,
    mediator_patch,
    pitch_event,
)
from tests.test_github_adapter import RepoFixture, git, make_secret
from tests.test_merger import COMMIT, fake_merger_context, green_report, make_dispatcher
from tests.test_mp29_merge_conflict_correction import make_conflict_pr_state


def seed_file_with_lines(root: Path, fixture, filename: str, lines: list[str]) -> None:
    """Seed the fixture remote main with one multi-line file plus a passing gate."""

    work = root / "seed-lines-work"
    git(["clone", str(fixture.bare), str(work)])
    (work / filename).write_text("\n".join(lines) + "\n")
    (work / "validate.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
    git(["add", filename, "validate.sh"], cwd=work)
    git(["commit", "-m", "seed lines"], cwd=work)
    git(["push", "origin", "main"], cwd=work)


def build_adjacent_addition_fixture(root: Path):
    """The exact adjacent-line branch-aging fixture from the pitch.

    Both the delivery branch and the sibling chain append DISTINCT blocks at
    the same end-of-file position of the same file: a diff3 conflict with an
    EMPTY base region and disjoint both-sides additions — the mechanically
    resolvable shape. Returns (fixture, branch, delivery_tip).
    """

    fixture = RepoFixture(root)
    seed_file_with_lines(root, fixture, "registry.txt", ["alpha", "omega"])
    branch = "ai-factory/aged-delivery"
    delivery = root / "delivery-work"
    git(["clone", str(fixture.bare), str(delivery)])
    git(["checkout", "-b", branch], cwd=delivery)
    lines = (delivery / "registry.txt").read_text().splitlines()
    lines.append("delivery-entry")
    (delivery / "registry.txt").write_text("\n".join(lines) + "\n")
    git(["add", "registry.txt"], cwd=delivery)
    git(["commit", "-m", "delivery appends its entry"], cwd=delivery)
    git(["push", "origin", branch], cwd=delivery)
    delivery_tip = git(["rev-parse", "HEAD"], cwd=delivery).stdout.strip()
    # Sibling chain merges: appends its own distinct entry at the same position.
    sibling = root / "sibling-work"
    git(["clone", str(fixture.bare), str(sibling)])
    git(["checkout", "main"], cwd=sibling)
    lines = (sibling / "registry.txt").read_text().splitlines()
    lines.append("sibling-entry")
    (sibling / "registry.txt").write_text("\n".join(lines) + "\n")
    git(["add", "registry.txt"], cwd=sibling)
    git(["commit", "-m", "sibling appends its entry"], cwd=sibling)
    git(["push", "origin", "main"], cwd=sibling)
    return fixture, branch, delivery_tip


def build_semantic_fixture(root: Path):
    """Same-region opposing edits: both sides rewrite the SAME lines."""

    fixture = RepoFixture(root)
    seed_file_with_lines(root, fixture, "config.txt", ["setting=original", "other=1"])
    branch = "ai-factory/semantic-delivery"
    delivery = root / "delivery-work"
    git(["clone", str(fixture.bare), str(delivery)])
    git(["checkout", "-b", branch], cwd=delivery)
    (delivery / "config.txt").write_text("setting=delivery\nother=1\n")
    git(["add", "config.txt"], cwd=delivery)
    git(["commit", "-m", "delivery rewrites the setting"], cwd=delivery)
    git(["push", "origin", branch], cwd=delivery)
    delivery_tip = git(["rev-parse", "HEAD"], cwd=delivery).stdout.strip()
    sibling = root / "sibling-work"
    git(["clone", str(fixture.bare), str(sibling)])
    git(["checkout", "main"], cwd=sibling)
    (sibling / "config.txt").write_text("setting=baseline\nother=1\n")
    git(["add", "config.txt"], cwd=sibling)
    git(["commit", "-m", "baseline rewrites the same setting"], cwd=sibling)
    git(["push", "origin", "main"], cwd=sibling)
    return fixture, branch, delivery_tip


class HunkClassificationTest(unittest.TestCase):
    """The conservative explicit mechanical definition, exactly."""

    def test_empty_base_disjoint_additions_are_mechanical(self):
        verdict = classify_conflict_hunk(
            {"ours": ["delivery-entry"], "base": [], "theirs": ["sibling-entry"], "raw_marker_bytes": 42}
        )
        self.assertEqual(verdict["classification"], MECHANICAL_CLASSIFICATION_MECHANICAL)
        # both sides preserved verbatim in stable order, neither discarded
        self.assertEqual(verdict["replacement"], ["delivery-entry", "sibling-entry"])

    def test_non_empty_base_region_is_always_semantic(self):
        verdict = classify_conflict_hunk(
            {"ours": ["x"], "base": ["original"], "theirs": ["y"], "raw_marker_bytes": 1}
        )
        self.assertEqual(verdict["classification"], MECHANICAL_CLASSIFICATION_SEMANTIC)

    def test_identical_additions_are_semantic(self):
        verdict = classify_conflict_hunk(
            {"ours": ["same"], "base": [], "theirs": ["same"], "raw_marker_bytes": 1}
        )
        self.assertEqual(verdict["classification"], MECHANICAL_CLASSIFICATION_SEMANTIC)

    def test_intersecting_additions_are_semantic(self):
        verdict = classify_conflict_hunk(
            {"ours": ["shared", "a"], "base": [], "theirs": ["shared", "b"], "raw_marker_bytes": 1}
        )
        self.assertEqual(verdict["classification"], MECHANICAL_CLASSIFICATION_SEMANTIC)

    def test_empty_side_is_semantic(self):
        verdict = classify_conflict_hunk(
            {"ours": [], "base": [], "theirs": ["addition"], "raw_marker_bytes": 1}
        )
        self.assertEqual(verdict["classification"], MECHANICAL_CLASSIFICATION_SEMANTIC)

    def test_unparsed_is_semantic(self):
        verdict = classify_conflict_hunk({"unparsed": True, "ours": [], "base": [], "theirs": []})
        self.assertEqual(verdict["classification"], MECHANICAL_CLASSIFICATION_SEMANTIC)

    def test_one_semantic_hunk_makes_the_whole_conflict_semantic(self):
        conflicts = [
            {
                "path": "mixed.txt",
                "non_textual": False,
                "hunks": [
                    {"ours": ["a"], "base": [], "theirs": ["b"], "raw_marker_bytes": 1},
                    {"ours": ["x"], "base": ["base-line"], "theirs": ["y"], "raw_marker_bytes": 1},
                ],
            }
        ]
        classification = classify_conflicts(conflicts)
        self.assertEqual(classification["classification"], MECHANICAL_CLASSIFICATION_SEMANTIC)
        self.assertEqual(classification["resolutions"], [], "partial resolution never happens")
        self.assertEqual(len(classification["semantic_hunks"]), 1)
        self.assertEqual(classification["semantic_hunks"][0]["path"], "mixed.txt")

    def test_non_textual_conflict_is_semantic(self):
        classification = classify_conflicts(
            [{"path": "blob.bin", "non_textual": True, "hunks": []}]
        )
        self.assertEqual(classification["classification"], MECHANICAL_CLASSIFICATION_SEMANTIC)


class ReconciliationEndToEndTest(unittest.TestCase):
    """(a) adjacent-line fixture reconciled, verified, pushed — real git, no fakes."""

    def test_adjacent_addition_fixture_reconciles_verifies_and_pushes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch, delivery_tip = build_adjacent_addition_fixture(root)
            receipt = attempt_mechanical_reconciliation(
                repository=str(fixture.bare),
                branch=branch,
                base_branch="main",
                workdir_root=root / "workdirs",
                job_id="job-mp39-adjacent",
                secret=make_secret(),
            )
            self.assertEqual(receipt["outcome"], "reconciled")
            self.assertEqual(receipt["conflict_classification"], "mechanical")
            # verification ran BEFORE the push and passed
            self.assertTrue(receipt["verification"]["validated"])
            self.assertEqual(receipt["verification"]["exit_code"], 0)
            # resolutions recorded: exactly one hunk, both sides preserved
            self.assertEqual(len(receipt["resolutions"]), 1)
            self.assertEqual(receipt["resolutions"][0]["path"], "registry.txt")
            self.assertEqual(receipt["resolutions"][0]["hunks"][0]["replacement_line_count"], 2)
            # the branch moved forward without any history rewriting
            new_tip = fixture.ref_sha(f"refs/heads/{branch}")
            self.assertEqual(new_tip, receipt["head_sha"])
            self.assertNotEqual(new_tip, delivery_tip)
            self.assertFalse(receipt["push"]["force"])
            ancestors = git(["rev-list", new_tip], cwd=fixture.bare).stdout
            self.assertIn(delivery_tip, ancestors)
            main_tip = fixture.ref_sha("refs/heads/main")
            self.assertIn(main_tip, ancestors)
            # the merged tree carries BOTH entries: neither side discarded
            content = git(["show", f"{new_tip}:registry.txt"], cwd=fixture.bare).stdout
            self.assertIn("delivery-entry", content)
            self.assertIn("sibling-entry", content)
            self.assertIn("alpha", content)
            self.assertIn("omega", content)
            # no conflict markers survive anywhere
            self.assertNotIn("<<<<<<<", content)
            self.assertNotIn(">>>>>>>", content)
            self.assertFalse((root / "workdirs" / "job-mp39-adjacent-mechanical-reconciliation").exists())

    def test_semantic_fixture_is_never_force_resolved_and_mutates_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch, delivery_tip = build_semantic_fixture(root)
            receipt = attempt_mechanical_reconciliation(
                repository=str(fixture.bare),
                branch=branch,
                base_branch="main",
                workdir_root=root / "workdirs",
                job_id="job-mp39-semantic",
                secret=make_secret(),
            )
            self.assertEqual(receipt["outcome"], "semantic-conflict")
            # exact evidence: which path, which hunk, why semantic, both sides' content
            self.assertEqual(len(receipt["semantic_hunks"]), 1)
            hunk = receipt["semantic_hunks"][0]
            self.assertEqual(hunk["path"], "config.txt")
            self.assertIn("base region", hunk["reason"])
            self.assertEqual(hunk["ours"], ["setting=delivery"])
            self.assertEqual(hunk["base"], ["setting=original"])
            self.assertEqual(hunk["theirs"], ["setting=baseline"])
            # nothing mutated: the remote delivery branch is untouched
            self.assertEqual(fixture.ref_sha(f"refs/heads/{branch}"), delivery_tip)
            self.assertFalse((root / "workdirs" / "job-mp39-semantic-mechanical-reconciliation").exists())

    def test_verification_failure_mutates_nothing_and_reports_truthfully(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch, delivery_tip = build_adjacent_addition_fixture(root)
            # poison the gate on main so the merged tree fails validation
            poisoned = root / "poison-work"
            git(["clone", str(fixture.bare), str(poisoned)])
            git(["checkout", "main"], cwd=poisoned)
            (poisoned / "validate.sh").write_text("#!/usr/bin/env bash\necho validation-failure-evidence\nexit 1\n")
            git(["add", "validate.sh"], cwd=poisoned)
            git(["commit", "-m", "gate now fails"], cwd=poisoned)
            git(["push", "origin", "main"], cwd=poisoned)
            receipt = attempt_mechanical_reconciliation(
                repository=str(fixture.bare),
                branch=branch,
                base_branch="main",
                workdir_root=root / "workdirs",
                job_id="job-mp39-verfail",
                secret=make_secret(),
            )
            self.assertEqual(receipt["outcome"], "verification-failed")
            self.assertIn("validation-failure-evidence", receipt["verification_error"])
            # TRUTHFUL: the branch is untouched — the reconciliation did not happen
            self.assertEqual(fixture.ref_sha(f"refs/heads/{branch}"), delivery_tip)
            self.assertNotIn("push", receipt)
            self.assertFalse((root / "workdirs" / "job-mp39-verfail-mechanical-reconciliation").exists())

    def test_missing_validation_gate_is_unverifiable_by_construction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = RepoFixture(root)
            branch = "ai-factory/x"
            work = root / "delivery-work"
            git(["clone", str(fixture.bare), str(work)])
            git(["checkout", "-b", branch], cwd=work)
            (work / "d.txt").write_text("d\n")
            git(["add", "d.txt"], cwd=work)
            git(["commit", "-m", "d"], cwd=work)
            git(["push", "origin", branch], cwd=work)
            delivery_tip = git(["rev-parse", "HEAD"], cwd=work).stdout.strip()
            sibling = root / "sibling-work"
            git(["clone", str(fixture.bare), str(sibling)])
            (sibling / "s.txt").write_text("s\n")
            git(["add", "s.txt"], cwd=sibling)
            git(["commit", "-m", "s"], cwd=sibling)
            git(["push", "origin", "main"], cwd=sibling)
            receipt = attempt_mechanical_reconciliation(
                repository=str(fixture.bare),
                branch=branch,
                base_branch="main",
                workdir_root=root / "workdirs",
                job_id="job-mp39-nogate",
                secret=make_secret(),
            )
            # no validate.sh anywhere: unverifiable-by-construction, nothing pushed
            self.assertEqual(receipt["outcome"], "verification-failed")
            self.assertIn("no discoverable validation gate", receipt["verification_error"])
            self.assertEqual(fixture.ref_sha(f"refs/heads/{branch}"), delivery_tip)


class ValidateReconciledTreeTest(unittest.TestCase):
    def test_failing_gate_raises_with_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "validate.sh").write_text("#!/usr/bin/env bash\necho boom\nexit 3\n")
            with self.assertRaises(ReconciliationVerificationError) as raised:
                validate_reconciled_tree(workdir=root)
            self.assertIn("boom", str(raised.exception))
            self.assertIn("exit 3", str(raised.exception))

    def test_passing_gate_returns_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "validate.sh").write_text("#!/usr/bin/env bash\necho fine\nexit 0\n")
            receipt = validate_reconciled_tree(workdir=root)
            self.assertTrue(receipt["validated"])
            self.assertIn("fine", receipt["output_tail"])


class MergerEndToEndAccountingTest(unittest.TestCase):
    """(a)+(d) dispatcher-level: mechanical conflict merges with ZERO correction budget consumed."""

    def _setup(self, tmp, runtime, verdict_doc=None):
        dispatcher, pub = make_dispatcher(tmp, runtime)
        p = pitch_event()
        impl = implementation_event(3001, p)
        audit = audit_event(3002, impl, verdict="pass")
        seed = [p, impl]
        workdir = Path(tmp) / "merger-wd"
        workdir.mkdir(parents=True, exist_ok=True)
        if verdict_doc is not None:
            (workdir / "merge_verdict.json").write_text(json.dumps(verdict_doc), encoding="utf-8")
        context = fake_merger_context(workdir, impl, audit, p)

        def dynamic_scanner():
            docs = list(seed) + [e for e in pub.published if e not in seed]
            return iter(docs)

        dispatcher._replay_scanner = dynamic_scanner
        return dispatcher, pub, p, impl, audit, context, workdir

    def test_mechanical_conflict_merges_without_consuming_any_correction_budget(self):
        """The e3942659 regression class: budget exhausted by pure branch aging
        becomes impossible by construction — the mechanical path never touches
        the correction budget counters at all."""

        reconciled_head = "cd" * 20
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "small additive change", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            pr_states = [
                make_conflict_pr_state(mergeable=False, number=7),
                make_conflict_pr_state(mergeable=True, head_sha=reconciled_head, number=7),
            ]
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_open_pr_state", side_effect=pr_states),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.find_open_pr",
                    return_value={"number": 7, "url": "https://x/7", "head_sha": reconciled_head},
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.merge_pr",
                    return_value={
                        "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
                        "pr_url": "https://x/7", "branch": "ai-factory/x", "merge_method": "squash",
                    },
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                    return_value={
                        "outcome": "reconciled",
                        "head_sha": reconciled_head,
                        "conflict_classification": "mechanical",
                        "base_tip_sha": "bb" * 20,
                        "resolutions": [{"path": "registry.txt", "hunks": [{"index": 0, "replacement_line_count": 2}]}],
                        "verification": {"validated": True, "command": "bash validate.sh", "exit_code": 0, "output_tail": "ok"},
                        "push": {"force": False},
                    },
                ),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "succeeded")
            record = dispatcher.store.records[audit["id"]]
            # THE ACCOUNTING PROOF: no correction was ever dispatched — the
            # implementation count never advanced, no correction context exists.
            self.assertNotIn("correction", record)
            corrections = [
                e for e in pub.published if e["type"].startswith("ai_factory.implementation.completed")
            ]
            self.assertEqual(corrections, [], "no builder correction run ever happened")
            interventions = [e for e in pub.published if "intervention" in e["type"]]
            self.assertEqual(interventions, [], "no escalation: the e3942659 class is impossible here")
            # The reconciliation fact is on the bus, contract-valid, causally
            # rooted in the chain.
            facts = [
                e for e in pub.published
                if e["type"] == "ai_factory.merge.reconciliation_recorded.v1"
            ]
            self.assertEqual(len(facts), 1)
            fact = facts[0]
            self.assertEqual(validate_event(json.dumps(fact, sort_keys=True)), [])
            self.assertEqual(fact["causationid"], audit["id"])
            self.assertEqual(fact["data"]["classification"], "mechanical")
            self.assertEqual(fact["data"]["outcome"], "reconciled")
            self.assertEqual(fact["data"]["audited_commit"], COMMIT)
            self.assertEqual(fact["data"]["reconciled_head"], reconciled_head)
            self.assertEqual(fact["data"]["resolutions"][0]["path"], "registry.txt")
            self.assertTrue(fact["data"]["verification"]["validated"])
            # the merge completed through the ordinary path
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(len(merges), 1)
            self.assertEqual(merges[0]["data"]["merged_head_sha"], reconciled_head)
            self.assertTrue(merges[0]["data"]["mechanically_reconciled"])

    def test_at_most_one_reconciliation_per_arbitration_cycle_is_enforced(self):
        """Boundedness: a second reconciliation attempt inside one arbitration cycle
        never happens — the guard degrades loudly to bounded re-verification."""

        reconciled_head = "cd" * 20
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "small additive change", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            calls = []

            def counting_reconciliation(**kwargs):
                calls.append(kwargs)
                return {
                    "outcome": "reconciled",
                    "head_sha": reconciled_head,
                    "conflict_classification": "clean",
                    "verification": {"validated": True, "command": "bash validate.sh", "exit_code": 0},
                    "push": {"force": False},
                }

            pr_states = [
                make_conflict_pr_state(mergeable=False, number=7),
                make_conflict_pr_state(mergeable=True, head_sha=reconciled_head, number=7),
            ]
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_open_pr_state", side_effect=pr_states),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.find_open_pr",
                    return_value={"number": 7, "url": "https://x/7", "head_sha": reconciled_head},
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.merge_pr",
                    return_value={
                        "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
                        "pr_url": "https://x/7", "branch": "ai-factory/x", "merge_method": "squash",
                    },
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                    side_effect=counting_reconciliation,
                ),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "succeeded")
            # exactly one reconciliation attempt happened within the whole
            # arbitration cycle even though the merge path re-verify steps ran
            self.assertEqual(len(calls), 1)

    def test_semantic_conflict_fact_and_correction_carry_exact_hunk_evidence(self):
        """(b) semantic classification: truthful fact on the bus + the correction
        context names exactly which hunks are semantic."""

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            semantic_hunks = [
                {
                    "path": "config.txt",
                    "index": 0,
                    "reason": "conflict hunk has a non-empty base region",
                    "ours": ["setting=delivery"],
                    "base": ["setting=original"],
                    "theirs": ["setting=baseline"],
                }
            ]
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.read_open_pr_state",
                    return_value=make_conflict_pr_state(mergeable=False, number=7),
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.find_open_pr",
                    return_value={"number": 7, "url": "https://x/7", "head_sha": COMMIT},
                ),
                unittest.mock.patch("ai_factory_runtime.dispatcher.merge_pr"),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                    return_value={
                        "outcome": "semantic-conflict",
                        "conflict_classification": "semantic",
                        "base_tip_sha": "bb" * 20,
                        "semantic_hunks": semantic_hunks,
                    },
                ),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "correction-dispatched")
            # the truthful semantic fact is on the bus and contract-valid
            facts = [
                e for e in pub.published
                if e["type"] == "ai_factory.merge.reconciliation_recorded.v1"
            ]
            self.assertEqual(len(facts), 1)
            fact = facts[0]
            self.assertEqual(validate_event(json.dumps(fact, sort_keys=True)), [])
            self.assertEqual(fact["data"]["classification"], "semantic")
            self.assertEqual(fact["data"]["outcome"], "semantic-conflict")
            self.assertEqual(fact["data"]["semantic_hunks"][0]["path"], "config.txt")
            # the correction carries the exact hunk evidence in both the
            # structured evidence and the rendered findings text
            correction = dispatcher.store.records[audit["id"]]["correction"]
            evidence = correction["conflict_evidence"]
            self.assertEqual(evidence["reconciliation_outcome"], "semantic-conflict")
            self.assertEqual(evidence["reconciliation_semantic_hunks"][0]["ours"], ["setting=delivery"])
            findings = correction["findings"]
            self.assertIn("SEMANTIC CONFLICT", findings)
            self.assertIn("config.txt", findings)
            self.assertIn("setting=delivery", findings)
            self.assertIn("setting=baseline", findings)

    def test_verification_failure_fact_is_truthful_and_correction_carries_evidence(self):
        """(c) verification failure: truthful fact, no mutation, correction knows why."""

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.read_open_pr_state",
                    return_value=make_conflict_pr_state(mergeable=False, number=7),
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.find_open_pr",
                    return_value={"number": 7, "url": "https://x/7", "head_sha": COMMIT},
                ),
                unittest.mock.patch("ai_factory_runtime.dispatcher.merge_pr"),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                    return_value={
                        "outcome": "verification-failed",
                        "conflict_classification": "mechanical",
                        "base_tip_sha": "bb" * 20,
                        "verification_error": "the reconciled tree FAILED the repository validation gate (exit 1)",
                    },
                ),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "correction-dispatched")
            facts = [
                e for e in pub.published
                if e["type"] == "ai_factory.merge.reconciliation_recorded.v1"
            ]
            self.assertEqual(len(facts), 1)
            fact = facts[0]
            self.assertEqual(validate_event(json.dumps(fact, sort_keys=True)), [])
            self.assertEqual(fact["data"]["outcome"], "verification-failed")
            self.assertIn("FAILED", fact["data"]["verification_error"])
            correction = dispatcher.store.records[audit["id"]]["correction"]
            self.assertEqual(correction["conflict_evidence"]["reconciliation_outcome"], "verification-failed")
            self.assertIn("VERIFICATION FAILED", correction["findings"])


class AdapterPrimitiveTest(unittest.TestCase):
    """apply_merge_tree + capture_conflict_evidence against real git fixtures."""

    def test_resolution_application_reproduces_exact_merged_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch, delivery_tip = build_adjacent_addition_fixture(root)
            # reproduce what the reconciler does, step by step
            work = root / "probe-work"
            git(["clone", str(fixture.bare), str(work)])
            git(["checkout", branch], cwd=work)
            git(["fetch", "origin"], cwd=work)
            git(["config", "user.name", "probe"], cwd=work)
            git(["config", "user.email", "probe@example.com"], cwd=work)
            probe = apply_merge_tree(workdir=work, merge_ref="origin/main", resolutions=None)
            self.assertEqual(probe["outcome"], "unresolved")
            self.assertEqual(len(probe["conflicts"]), 1)
            entry = probe["conflicts"][0]
            self.assertEqual(entry["path"], "registry.txt")
            self.assertEqual(len(entry["hunks"]), 1)
            hunk = entry["hunks"][0]
            self.assertEqual(hunk["base"], [], "empty base region: both-sides-added")
            self.assertEqual(hunk["ours"], ["delivery-entry"])
            self.assertEqual(hunk["theirs"], ["sibling-entry"])
            # classification is mechanical; applying the resolution yields a clean tree
            classification = classify_conflicts(probe["conflicts"])
            self.assertEqual(classification["classification"], MECHANICAL_CLASSIFICATION_MECHANICAL)
            applied = apply_merge_tree(
                workdir=work, merge_ref="origin/main", resolutions=classification["resolutions"]
            )
            self.assertEqual(applied["outcome"], "tree-applied")
            content = (work / "registry.txt").read_text()
            self.assertIn("delivery-entry", content)
            self.assertIn("sibling-entry", content)
            self.assertNotIn("<<<<<<<", content)
            # stable order: delivery-side first, then base-branch side
            self.assertLess(content.index("delivery-entry"), content.index("sibling-entry"))

    def test_resolution_application_fails_closed_on_uncovered_hunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch, delivery_tip = build_adjacent_addition_fixture(root)
            work = root / "probe-work"
            git(["clone", str(fixture.bare), str(work)])
            git(["checkout", branch], cwd=work)
            git(["fetch", "origin"], cwd=work)
            git(["config", "user.name", "probe"], cwd=work)
            git(["config", "user.email", "probe@example.com"], cwd=work)
            # an empty resolution list against a conflicting merge: unresolved, aborted
            probe = apply_merge_tree(workdir=work, merge_ref="origin/main", resolutions=[])
            self.assertEqual(probe["outcome"], "unresolved")
            self.assertIn("registry.txt", probe["unresolved"])
            # workdir is never left half-merged
            head = git(["rev-parse", "HEAD"], cwd=work).stdout.strip()
            self.assertEqual(head, delivery_tip)
            self.assertFalse((work / ".git" / "MERGE_HEAD").exists())


if __name__ == "__main__":
    unittest.main()
