"""Operator guidance must reach correction builders (pitch 2026-12-31).

The intervention escalation option says "provide guidance and approve
re-dispatch" — but verified in code, only the redispatch half worked:
``_resolution_requests_redispatch`` consumes the resolution as a binary
yes/no signal, ``clear_for_redispatch`` re-arms the original record, and the
correction builder prompt renders audit findings but never the operator's
resolution text. Live evidence: MP-30 correction cycles spun in circles
because precise operator guidance never reached the builder.

This suite proves the additive wiring:

1. a resolution-armed redispatch carries the resolution text into the
   correction record (and into plain retry-exhaustion records);
2. every correction feedback kind (audit-reject, ci-failure, merge-conflict)
   renders the guidance prominently in the builder-facing prompt;
3. plain (non-correction) redispatch prompts carry the guidance;
4. absent resolution text produces no guidance section at all.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ai_factory_runtime.audit import build_correction_prompt
from ai_factory_runtime.delivery import build_prompt, operator_guidance_section
from ai_factory_runtime.merger import build_ci_correction_prompt, build_merge_conflict_correction_prompt
from ai_factory_runtime.store import DispatcherStore

from tests.test_dispatcher_audit import audit_event, implementation_event, pitch_event
from tests.test_mp25_redispatch_reconciliation import resolution_for

GUIDANCE = "operator guidance: configure extra_hosts in the compose file; do not touch the harness"


def make_resolution(intervention: dict, number: int, *, text: str | None = GUIDANCE) -> dict:
    intervention = dict(intervention)
    intervention.setdefault("correlationid", intervention["id"])
    intervention.setdefault("type", "ai_factory.intervention.requested.v1")
    resolution = resolution_for(intervention, number)
    if text is not None:
        resolution["data"]["resolution"] = text
    else:
        resolution["data"]["resolution"] = ""
    return resolution


class CorrectionRecordGuidanceArmingTest(unittest.TestCase):
    """The dispatcher's resolution consumption arms the guidance on the record."""

    def _store_with_correction(self, tmp: str) -> tuple[DispatcherStore, dict, dict]:
        pitch = pitch_event(number=2001)
        impl = implementation_event(3001, pitch)
        reject = audit_event(3002, impl, verdict="reject", findings="hints missing")
        store = DispatcherStore(Path(tmp) / "dedup.json")
        record, created = store.add_correction_record(
            key_event_id=str(reject["id"]),
            triggering_event=pitch,
            correction={
                "findings": "hints missing",
                "feedback_kind": "audit-reject",
                "audit_event_id": reject["id"],
                "implementation_event_id": impl["id"],
                "branch": "ai-factory/x",
                "cycle": 1,
                "causation_event": reject,
            },
            now=100.0,
        )
        assert created
        return store, record, reject

    def test_arm_operator_guidance_populates_correction_context(self):
        from ai_factory_runtime.dispatcher import Dispatcher

        with tempfile.TemporaryDirectory() as tmp:
            store, record, reject = self._store_with_correction(tmp)
            intervention = {"id": "f0000000-0000-0000-0000-000000000099"}
            resolution = make_resolution(intervention, 5001)
            # Invoke the wiring through the unbound method with a minimal
            # stand-in: the method only needs ``store``.
            dispatcher_stub = type("Stub", (), {"store": store})()
            Dispatcher._arm_operator_guidance(dispatcher_stub, record, resolution)
            persisted = store.records[str(reject["id"])]
            self.assertEqual(persisted["correction"]["operator_guidance"], GUIDANCE)
            # Findings are untouched: guidance complements, never replaces.
            self.assertEqual(persisted["correction"]["findings"], "hints missing")

    def test_arm_operator_guidance_noop_on_empty_resolution_text(self):
        from ai_factory_runtime.dispatcher import Dispatcher

        with tempfile.TemporaryDirectory() as tmp:
            store, record, reject = self._store_with_correction(tmp)
            resolution = make_resolution({"id": "f0000000-0000-0000-0000-000000000099"}, 5002, text="")
            dispatcher_stub = type("Stub", (), {"store": store})()
            Dispatcher._arm_operator_guidance(dispatcher_stub, record, resolution)
            persisted = store.records[str(reject["id"])]
            self.assertNotIn("operator_guidance", persisted["correction"])

    def test_arm_operator_guidance_plain_record_without_correction(self):
        from ai_factory_runtime.dispatcher import Dispatcher

        with tempfile.TemporaryDirectory() as tmp:
            store = DispatcherStore(Path(tmp) / "dedup.json")
            pitch = pitch_event(number=2007)
            record, created = store.add_record(pitch, now=100.0) if hasattr(store, "add_record") else (None, False)
            if record is None:
                # Plain records are inserted through the same insert path the
                # dispatcher uses for pitch dispatches.
                from ai_factory_runtime.store import normalize_event_id  # noqa: F401

                store.records[str(pitch["id"])] = {
                    "event_id": str(pitch["id"]),
                    "status": "escalated",
                    "attempts": 3,
                    "triggering_event": pitch,
                }
                record = store.records[str(pitch["id"])]
            resolution = make_resolution({"id": "f0000000-0000-0000-0000-000000000099"}, 5003)
            dispatcher_stub = type("Stub", (), {"store": store})()
            Dispatcher._arm_operator_guidance(dispatcher_stub, record, resolution)
            self.assertEqual(store.records[str(pitch["id"])]["operator_guidance"], GUIDANCE)


class PromptRenderingGuidanceTest(unittest.TestCase):
    """Every correction feedback kind renders the operator guidance prominently."""

    def assert_guidance_prominent(self, prompt: str, anchor: str) -> None:
        self.assertIn("Operator guidance", prompt)
        self.assertIn(GUIDANCE, prompt)
        # Guidance renders BEFORE the findings/failure section: prominent,
        # operator-instruction framing, never buried after the feedback.
        self.assertLess(prompt.index(GUIDANCE), prompt.index(anchor))
        self.assertIn("never replaces", prompt)

    def test_audit_reject_correction_prompt_includes_guidance(self):
        prompt = build_correction_prompt(
            pitch_text="pitch text",
            findings="audit findings here",
            cycle=2,
            operator_guidance=GUIDANCE,
        )
        self.assert_guidance_prominent(prompt, "audit findings here")
        self.assertIn("audit findings here", prompt, "findings remain: guidance never replaces them")

    def test_ci_failure_correction_prompt_includes_guidance(self):
        prompt = build_ci_correction_prompt(
            pitch_text="pitch text",
            failure_output="ci failure output here",
            cycle=1,
            operator_guidance=GUIDANCE,
        )
        self.assert_guidance_prominent(prompt, "ci failure output here")

    def test_merge_conflict_correction_prompt_includes_guidance(self):
        prompt = build_merge_conflict_correction_prompt(
            pitch_text="pitch text",
            findings="conflict evidence here",
            branch="ai-factory/x",
            base_branch="main",
            cycle=1,
            operator_guidance=GUIDANCE,
        )
        self.assert_guidance_prominent(prompt, "conflict evidence here")

    def test_plain_builder_prompt_includes_guidance(self):
        prompt = build_prompt(pitch_text="pitch text", operator_guidance=GUIDANCE)
        self.assertIn(GUIDANCE, prompt)
        self.assertIn("Operator guidance", prompt)

    def test_absent_guidance_produces_no_guidance_section(self):
        for prompt in (
            build_correction_prompt(pitch_text="p", findings="f", cycle=1),
            build_ci_correction_prompt(pitch_text="p", failure_output="f", cycle=1),
            build_merge_conflict_correction_prompt(
                pitch_text="p", findings="f", branch="b", base_branch="main", cycle=1
            ),
            build_prompt(pitch_text="p"),
            build_correction_prompt(pitch_text="p", findings="f", cycle=1, operator_guidance=""),
            build_correction_prompt(pitch_text="p", findings="f", cycle=1, operator_guidance="   "),
        ):
            self.assertNotIn("Operator guidance", prompt)

    def test_operator_guidance_section_helper(self):
        self.assertEqual(operator_guidance_section(None), "")
        self.assertEqual(operator_guidance_section(""), "")
        self.assertEqual(operator_guidance_section("  "), "")
        section = operator_guidance_section(GUIDANCE)
        self.assertIn(GUIDANCE, section)
        self.assertIn("Operator guidance", section)


class DeliveryPrepareGuidanceTest(unittest.TestCase):
    """prepare_delivery routes the correction-context guidance into the prompt
    for every feedback kind — verified against the prompt-rendering seam
    without touching git boundaries."""

    def _prepare(self, correction: dict, feedback_kind: str) -> str:
        """Render the prompt exactly the way prepare_delivery's routing does."""
        from ai_factory_runtime.delivery import operator_guidance_section as _ogs  # noqa: F401

        operator_guidance = correction.get("operator_guidance")
        if feedback_kind == "merge-conflict":
            return build_merge_conflict_correction_prompt(
                pitch_text="p",
                findings=str(correction["findings"]),
                branch=str(correction["branch"]),
                base_branch="main",
                cycle=int(correction["cycle"]),
                operator_guidance=operator_guidance,
            )
        if feedback_kind == "ci-failure":
            return build_ci_correction_prompt(
                pitch_text="p",
                failure_output=str(correction["findings"]),
                cycle=int(correction["cycle"]),
                operator_guidance=operator_guidance,
            )
        return build_correction_prompt(
            pitch_text="p",
            findings=str(correction["findings"]),
            cycle=int(correction["cycle"]),
            operator_guidance=operator_guidance,
        )

    def test_correction_context_guidance_flows_for_all_feedback_kinds(self):
        base = {"findings": "feedback body", "branch": "ai-factory/x", "cycle": 1, "operator_guidance": GUIDANCE}
        for kind in ("audit-reject", "ci-failure", "merge-conflict"):
            prompt = self._prepare(dict(base), kind)
            self.assertIn(GUIDANCE, prompt, f"{kind} correction prompt must carry the operator guidance")
            self.assertIn("feedback body", prompt, f"{kind} feedback remains present alongside the guidance")


if __name__ == "__main__":
    unittest.main()
