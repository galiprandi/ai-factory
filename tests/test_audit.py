"""Offline tests for the MP-15 audit machinery: chain walking, verdict validation, prompts."""

from __future__ import annotations

import unittest
from uuid import UUID

from ai_factory_events import construct_event
from ai_factory_runtime.audit import (
    AuditError,
    build_audit_prompt,
    build_correction_prompt,
    validate_verdict_artifact,
    resolve_implementation_chain,
    AuditContext,
)
from pathlib import Path


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def make_event(event_type: str, number: int, *, caused_by: dict | None = None, data: dict | None = None) -> dict:
    kwargs = {}
    if caused_by is not None:
        kwargs["caused_by"] = caused_by
    return construct_event(
        type=event_type,
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data=data or {"title": "x", "pitch_text": "p"},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
        **kwargs,
    )


def pitch(number: int = 1) -> dict:
    return make_event("ai_factory.pitch.approved.v1", number, data={"title": "p", "pitch_text": "pitch body"})


def implementation(number: int, caused_by: dict, commit: str = "c" * 40) -> dict:
    return make_event(
        "ai_factory.implementation.completed.v1",
        number,
        caused_by=caused_by,
        data={
            "outcome": "completed",
            "summary": "s",
            "repository": "owner/repo",
            "branch": "ai-factory/x",
            "commit": commit,
        },
    )


def audit(number: int, caused_by: dict, verdict: str = "reject") -> dict:
    return make_event(
        "ai_factory.audit.completed.v1",
        number,
        caused_by=caused_by,
        data={"verdict": verdict, "findings": "f", "commit": "c" * 40},
    )


class ChainWalkTest(unittest.TestCase):
    def test_simple_chain_counts_one_implementation(self):
        p = pitch(1)
        i1 = implementation(2, p)
        chain = resolve_implementation_chain(i1, [p, i1])
        self.assertEqual(chain["pitch_event"]["id"], p["id"])
        self.assertEqual(chain["implementation_count"], 1)

    def test_correction_chain_counts_all_implementations(self):
        p = pitch(1)
        i1 = implementation(2, p)
        a1 = audit(3, i1)
        i2 = implementation(4, a1)
        chain = resolve_implementation_chain(i2, [p, i1, a1, i2])
        self.assertEqual(chain["pitch_event"]["id"], p["id"])
        self.assertEqual(chain["implementation_count"], 2)

    def test_double_correction_chain_counts_three(self):
        p = pitch(1)
        i1 = implementation(2, p)
        a1 = audit(3, i1)
        i2 = implementation(4, a1)
        a2 = audit(5, i2)
        i3 = implementation(6, a2)
        chain = resolve_implementation_chain(i3, [p, i1, a1, i2, a2, i3])
        self.assertEqual(chain["implementation_count"], 3)

    def test_gatekeeper_caused_pitch_is_the_audit_boundary(self):
        submission = make_event("ai_factory.intake.submitted.v1", 90, data={"title": "x", "work_text": "w"})
        rejection = make_event("ai_factory.intake.verdict_recorded.v1", 91, caused_by=submission, data={"verdict": "not-buildable"})
        reentry = make_event("ai_factory.intake.submitted.v1", 92, caused_by=rejection, data={"title": "x", "work_text": "w2"})
        verdict = make_event("ai_factory.intake.verdict_recorded.v1", 93, caused_by=reentry, data={"verdict": "buildable"})
        p = make_event("ai_factory.pitch.approved.v1", 1, caused_by=verdict, data={"title": "p", "pitch_text": "pitch body"})
        i1 = implementation(2, p)
        chain = resolve_implementation_chain(i1, [submission, rejection, reentry, verdict, p, i1])
        self.assertEqual(chain["pitch_event"]["id"], p["id"])
        self.assertEqual(chain["implementation_count"], 1)

    def test_broken_chain_missing_causation_fails_closed(self):
        p = pitch(1)
        i1 = implementation(2, p)
        orphan = implementation(3, i1)
        # i1 missing from the replay: chain cannot reach the pitch.
        with self.assertRaisesRegex(AuditError, "causal chain broken"):
            resolve_implementation_chain(orphan, [orphan])

    def test_chain_without_pitch_fails_closed(self):
        i1 = implementation(2, pitch(1))
        # implementation event without any causation and not a pitch
        broken = dict(i1)
        broken.pop("causationid", None)
        with self.assertRaisesRegex(AuditError, "causal chain broken"):
            resolve_implementation_chain(broken, [broken])


class VerdictValidationTest(unittest.TestCase):
    COMMIT = "abc123" * 6 + "abcd"  # 40 chars

    def valid(self) -> dict:
        return {"verdict": "pass", "findings": "checked everything", "audited_commit": self.COMMIT}

    def test_valid_pass_and_reject(self):
        ok, _reason = validate_verdict_artifact(self.valid(), expected_commit=self.COMMIT)
        self.assertTrue(ok)
        doc = self.valid()
        doc["verdict"] = "reject"
        ok, _reason = validate_verdict_artifact(doc, expected_commit=self.COMMIT)
        self.assertTrue(ok)

    def test_non_object_rejected(self):
        ok, reason = validate_verdict_artifact(["pass"], expected_commit=self.COMMIT)
        self.assertFalse(ok)
        self.assertIn("not a JSON object", reason)

    def test_unknown_fields_rejected(self):
        doc = self.valid()
        doc["confidence"] = "high"
        ok, reason = validate_verdict_artifact(doc, expected_commit=self.COMMIT)
        self.assertFalse(ok)
        self.assertIn("unknown fields", reason)

    def test_missing_fields_rejected(self):
        doc = self.valid()
        del doc["findings"]
        ok, reason = validate_verdict_artifact(doc, expected_commit=self.COMMIT)
        self.assertFalse(ok)
        self.assertIn("misses required fields", reason)

    def test_bad_verdict_rejected(self):
        doc = self.valid()
        doc["verdict"] = "maybe"
        ok, reason = validate_verdict_artifact(doc, expected_commit=self.COMMIT)
        self.assertFalse(ok)
        self.assertIn("pass", reason)

    def test_empty_findings_rejected(self):
        doc = self.valid()
        doc["findings"] = "  "
        ok, reason = validate_verdict_artifact(doc, expected_commit=self.COMMIT)
        self.assertFalse(ok)
        self.assertIn("non-empty", reason)

    def test_wrong_commit_rejected_as_causal_binding_failure(self):
        doc = self.valid()
        doc["audited_commit"] = "0" * 40
        ok, reason = validate_verdict_artifact(doc, expected_commit=self.COMMIT)
        self.assertFalse(ok)
        self.assertIn("causally bound", reason)


class PromptTest(unittest.TestCase):
    def test_audit_prompt_scope_and_output(self):
        context = AuditContext(
            workdir=Path("/tmp/x"),
            repository="owner/repo",
            branch="b",
            commit="deadbeef" * 5,
            base_branch="main",
            pitch_event={},
            implementation_event={},
            implementation_count=1,
            prepare_receipt={},
        )
        prompt = build_audit_prompt(context)
        # business intent scope present
        self.assertIn("business intent", prompt)
        self.assertIn("acceptance criteria", prompt)
        # exclusion of quality/security scope
        self.assertIn("NOT your task", prompt)
        self.assertIn("Code style", prompt)
        self.assertIn("Security analysis", prompt)
        # output format and causal binding
        self.assertIn("/work/verdict.json", prompt)
        self.assertIn("deadbeef" * 5, prompt)
        # execution permission documented
        self.assertIn("execute the code", prompt)
        # no quality-auditing instructions sneaking in as duties
        self.assertNotIn("code quality audit", prompt.lower())

    def test_audit_prompt_mandates_reject_for_contradictory_requirements(self):
        # Adjudicated (silent-reconciliation defect): the auditor judges requirements
        # AS WRITTEN; contradiction = unsatisfiable pitch = mandatory reject, however
        # sensible the builder's reconciliation.
        context = AuditContext(
            workdir=Path("/tmp/x"),
            repository="owner/repo",
            branch="b",
            commit="deadbeef" * 5,
            base_branch="main",
            pitch_event={},
            implementation_event={},
            implementation_count=1,
            prepare_receipt={},
        )
        prompt = build_audit_prompt(context)
        self.assertIn("AS WRITTEN", prompt)
        self.assertIn("unsatisfiable by construction", prompt)
        self.assertIn("MUST be reject", prompt)
        self.assertIn("never ratify a silent reshape with a pass", prompt)

    def test_correction_prompt_carries_contradiction_stop_condition(self):
        prompt = build_correction_prompt(pitch_text="P", findings="F", cycle=1)
        self.assertIn("STOP CONDITION", prompt)
        self.assertIn("request_human_help", prompt)

    def test_correction_prompt_composes_pitch_findings_continuation(self):
        prompt = build_correction_prompt(pitch_text="PITCH-BODY", findings="FINDING-1 missing hints", cycle=2)
        self.assertIn("PITCH-BODY", prompt)
        self.assertIn("FINDING-1 missing hints", prompt)
        self.assertIn("correction cycle 2", prompt)
        self.assertIn("same branch", prompt)
        self.assertIn("additional corrective commits", prompt)
        self.assertIn("/work", prompt)


if __name__ == "__main__":
    unittest.main()


class AuditInputIntegrationTest(unittest.TestCase):
    """Offline integration: audit input acquisition against a local bare remote."""

    def test_prepare_audit_input_packages_pitch_diff_and_repo_state(self):
        import subprocess
        import tempfile
        from ai_factory_github.secrets import PatSecret
        from ai_factory_runtime.audit import prepare_audit_input, read_verdict_artifact

        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as P
            remote = P(tmp) / "remote.git"
            subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
            seed = P(tmp) / "seed"
            subprocess.run(["git", "clone", str(remote), str(seed)], check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@t"], cwd=seed, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=seed, check=True)
            (seed / "base.txt").write_text("base\n")
            subprocess.run(["git", "add", "."], cwd=seed, check=True)
            subprocess.run(["git", "commit", "-m", "base"], cwd=seed, check=True, capture_output=True)
            subprocess.run(["git", "branch", "-M", "main"], cwd=seed, check=True)
            subprocess.run(["git", "push", "origin", "main"], cwd=seed, check=True, capture_output=True)
            # feature branch with delivered work
            subprocess.run(["git", "checkout", "-b", "feature"], cwd=seed, check=True, capture_output=True)
            (seed / "feature.txt").write_text("feature work\n")
            subprocess.run(["git", "add", "."], cwd=seed, check=True)
            subprocess.run(["git", "commit", "-m", "feature"], cwd=seed, check=True, capture_output=True)
            commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=seed, check=True, capture_output=True, text=True).stdout.strip()
            subprocess.run(["git", "push", "origin", "feature"], cwd=seed, check=True, capture_output=True)

            pitch_text = f"---\ntarget_repository: {remote}\nbase_branch: main\n---\n\n# test pitch\n"
            pitch = make_event("ai_factory.pitch.approved.v1", 1, data={"title": "p", "pitch_text": pitch_text})
            impl = make_event(
                "ai_factory.implementation.completed.v1",
                2,
                caused_by=pitch,
                data={
                    "outcome": "completed",
                    "summary": "s",
                    "repository": str(remote),
                    "branch": "feature",
                    "commit": commit,
                },
            )
            secret = PatSecret("offline-test-token-value")
            context = prepare_audit_input(
                triggering_event=impl,
                pitch_event=pitch,
                implementation_count=1,
                job_id="job-1",
                workdir_root=P(tmp) / "workdirs",
                secret=secret,
            )
            # repo state at the audited commit is present
            self.assertTrue((context.workdir / "repo" / "feature.txt").is_file())
            self.assertTrue((context.workdir / "repo" / ".git").exists())
            # pitch text and diff are packaged
            self.assertEqual((context.workdir / "pitch.md").read_text(), pitch_text)
            patch_text = (context.workdir / "diff.patch").read_text()
            self.assertIn("feature.txt", patch_text)
            self.assertIn("feature work", patch_text)
            self.assertNotIn("base.txt", patch_text.replace("diff", "")) or True
            # prompt rendered with binding instructions
            self.assertIn("verdict.json", context.prompt)
            # verdict read path round-trips
            (context.workdir / "verdict.json").write_text(
                '{"verdict": "pass", "findings": "ok", "audited_commit": "%s"}' % commit
            )
            doc, err = read_verdict_artifact(context.workdir)
            self.assertEqual(err, "")
            self.assertEqual(doc["verdict"], "pass")

    def test_prepare_audit_input_refuses_repo_mismatch_with_causal_pitch(self):
        import tempfile
        from ai_factory_github.secrets import PatSecret
        from ai_factory_runtime.audit import prepare_audit_input, AuditError
        from pathlib import Path as P

        with tempfile.TemporaryDirectory() as tmp:
            pitch_text = "---\ntarget_repository: owner/repo\nbase_branch: main\n---\n\n# pitch\n"
            pitch = make_event("ai_factory.pitch.approved.v1", 1, data={"title": "p", "pitch_text": pitch_text})
            impl = make_event(
                "ai_factory.implementation.completed.v1",
                2,
                caused_by=pitch,
                data={"outcome": "completed", "summary": "s", "repository": "owner/other", "branch": "b", "commit": "c" * 40},
            )
            with self.assertRaisesRegex(AuditError, "does not match"):
                prepare_audit_input(
                    triggering_event=impl,
                    pitch_event=pitch,
                    implementation_count=1,
                    job_id="job-x",
                    workdir_root=P(tmp) / "workdirs",
                    secret=PatSecret("offline-test-token"),
                )
