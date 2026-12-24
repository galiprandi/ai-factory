"""Offline tests for MP-25 deterministic gatekeeper intake machinery."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

from ai_factory_events import construct_event
from ai_factory_runtime.gatekeeper import (
    build_pitch_text_from_submission,
    extract_explicit_path_references,
    feedback_for_hard_failures,
    mechanical_intake_report,
    validate_verdict_artifact,
)


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def submission_event(work_text: str, number: int = 7001) -> dict:
    return construct_event(
        type="ai_factory.intake.submitted.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={
            "title": "offline intake test",
            "work_text": work_text,
            "target_repository": "example/repository",
            "base_branch": "main",
        },
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
    )


def valid_artifact(verdict: str = "buildable") -> dict:
    feedback = []
    if verdict != "buildable":
        feedback = [
            {
                "kind": "missing-requirement",
                "message": "The requested observable outcome is not stated.",
                "action": "State the exact externally observable behavior expected after implementation.",
            }
        ]
    return {
        "verdict": verdict,
        "summary": "Concrete repo-grounded judgment.",
        "feedback": feedback,
        "reviewed_submission_id": fixed_uuid(7001),
        "base_commit": "0123456789abcdef0123456789abcdef01234567",
    }


class GatekeeperMechanicsTest(unittest.TestCase):
    def test_existing_reference_missing_is_hard_failure_with_actionable_feedback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ai_factory_runtime").mkdir()
            (root / "ai_factory_runtime" / "dispatcher.py").write_text("x", encoding="utf-8")
            report = mechanical_intake_report(
                work_text="Modify existing ai_factory_runtime/missing.py and update existing ai_factory_runtime/dispatcher.py.",
                repo_root=root,
            )
            self.assertEqual(report["hard_failures"], ["existing-reference-missing:ai_factory_runtime/missing.py"])
            feedback = feedback_for_hard_failures(report)
            self.assertEqual(feedback[0]["kind"], "repo-mismatch")
            self.assertIn("does not exist", feedback[0]["message"])
            self.assertIn("Correct the referenced path", feedback[0]["action"])
            self.assertEqual(feedback[0]["target"], "ai_factory_runtime/missing.py")

    def test_explicit_file_change_cardinality_contradiction_is_mechanical(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = mechanical_intake_report(
                work_text="Exactly one file must change and zero files may change.",
                repo_root=Path(tmp),
            )
            self.assertIn(
                "internal-contradiction:positive-file-change-requirement-conflicts-with-zero-file-change-permission",
                report["hard_failures"],
            )
            feedback = feedback_for_hard_failures(report)
            self.assertEqual(feedback[0]["kind"], "contradiction")
            self.assertIn("reconcile", feedback[0]["action"].lower())

    def test_creation_language_does_not_make_absent_new_path_a_hard_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = mechanical_intake_report(
                work_text="Create docs/new-file.md with a short operator note.",
                repo_root=Path(tmp),
            )
            self.assertEqual(report["explicit_references"][0]["assumption"], "unknown")
            self.assertEqual(report["hard_failures"], [])

    def test_extract_references_ignores_absolute_and_traversing_paths(self):
        references = extract_explicit_path_references("Modify /etc/passwd and ../outside.py; update existing a/b.py.")
        self.assertEqual([item["path"] for item in references], ["a/b.py"])

    def test_pitch_transposition_preserves_submission_text_byte_for_byte(self):
        event = submission_event("Line one\n\nLine two with unicode café\n")
        text = build_pitch_text_from_submission(event["data"])
        prefix = "---\ntarget_repository: example/repository\nbase_branch: main\n---\n\n"
        self.assertTrue(text.startswith(prefix))
        self.assertEqual(text[len(prefix):], event["data"]["work_text"])

    def test_verdict_artifact_accepts_structured_positive_evidence(self):
        document = valid_artifact("buildable")
        document["feedback"] = [
            {"kind": "positive-evidence", "message": "The target file exists.", "action": "No submission sharpening is required.", "target": "a/b.py"}
        ]
        valid, reason = validate_verdict_artifact(
            document,
            expected_submission_id=fixed_uuid(7001),
            expected_base_commit=document["base_commit"],
        )
        self.assertTrue(valid, reason)

    def test_negative_verdict_requires_structured_feedback(self):
        document = valid_artifact("not-buildable")
        document["feedback"] = []
        valid, reason = validate_verdict_artifact(
            document,
            expected_submission_id=fixed_uuid(7001),
            expected_base_commit=document["base_commit"],
        )
        self.assertFalse(valid)
        self.assertIn("require", reason)

    def test_verdict_causal_binding_is_enforced(self):
        document = valid_artifact("buildable")
        valid, reason = validate_verdict_artifact(
            document,
            expected_submission_id=fixed_uuid(7999),
            expected_base_commit=document["base_commit"],
        )
        self.assertFalse(valid)
        self.assertIn("submission", reason)

    def test_intention_value_and_priority_language_is_rejected(self):
        for phrase in ("not worth building", "low priority", "should not be built", "bad product"):
            document = valid_artifact("not-buildable")
            document["summary"] = f"This is {phrase}."
            valid, reason = validate_verdict_artifact(
                document,
                expected_submission_id=fixed_uuid(7001),
                expected_base_commit=document["base_commit"],
            )
            self.assertFalse(valid, phrase)
            self.assertIn("prohibited", reason)

    def test_feedback_item_shape_is_machine_actionable(self):
        document = valid_artifact("not-buildable")
        document["feedback"] = [{"kind": "ambiguity", "message": "Unclear boundary.", "action": "Sharpen the boundary.", "extra": True}]
        valid, reason = validate_verdict_artifact(
            document,
            expected_submission_id=fixed_uuid(7001),
            expected_base_commit=document["base_commit"],
        )
        self.assertFalse(valid)
        self.assertIn("unknown fields", reason)


if __name__ == "__main__":
    unittest.main()
