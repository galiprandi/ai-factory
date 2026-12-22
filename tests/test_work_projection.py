"""Offline tests for MP-07 work-item state folding and SQLite materialization."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
from uuid import UUID

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts" / "events"))

import event_cli  # noqa: E402

from ai_factory_events import (  # noqa: E402
    FACTORY_EVENTS_TOPIC,
    annotate_message,
    construct_event,
    serialize_event,
)
from ai_factory_events.work_projection import (  # noqa: E402
    derive_work_projection,
    projection_content_snapshot,
    rebuild_work_projection,
)

SOURCE = "urn:ai-factory:producer:test"
ACTOR = "urn:ai-factory:actor:test.actor"


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def alpha_uuid(number: int) -> str:
    """Deterministic UUID text containing alphabetic hex digits.

    The pre-correction tests only exercised numeric/zero-heavy UUIDs where
    uppercasing is a no-op; these values make case sensitivity observable.
    """

    return str(
        UUID(fields=(0xABCDEF00 + number, 0x1234, 0x4567, 0x89, 0xAB, 0xCDEF01234567))
    )


def uppercased_ids(event: dict, *, correlation=True, causation=True, identity=True) -> dict:
    """Copy one event with hex letters of its UUID fields uppercased."""

    copy = dict(event)
    if identity:
        copy["id"] = copy["id"].upper()
    if correlation:
        copy["correlationid"] = copy["correlationid"].upper()
    if causation and isinstance(copy.get("causationid"), str):
        copy["causationid"] = copy["causationid"].upper()
    return copy


def make_event(event_type: str, data: dict, number: int, caused_by=None, uuid_factory=fixed_uuid) -> dict:
    return construct_event(
        type=event_type,
        source=SOURCE,
        actor=ACTOR,
        data=data,
        caused_by=caused_by,
        id=uuid_factory(number),
        time=f"2026-01-02T03:04:{number % 60:02d}Z",
    )


def make_alpha_event(event_type: str, data: dict, number: int, caused_by=None) -> dict:
    """Event whose ids contain alphabetic hex digits, exposing case handling."""

    return make_event(event_type, data, number, caused_by, uuid_factory=alpha_uuid)


def pitch(number: int, title: str) -> dict:
    return make_event(
        "ai_factory.pitch.approved.v1",
        {"title": title, "pitch_text": "synthetic approved pitch"},
        number,
    )


def implementation(number: int, caused_by: dict, outcome: str = "completed") -> dict:
    return make_event(
        "ai_factory.implementation.completed.v1",
        {
            "outcome": outcome,
            "summary": "synthetic implementation fact",
            "repository": "ai-factory/penguin",
        },
        number,
        caused_by=caused_by,
    )


def audit(number: int, caused_by: dict, verdict: str) -> dict:
    return make_event(
        "ai_factory.audit.completed.v1",
        {"verdict": verdict, "findings": "synthetic audit fact"},
        number,
        caused_by=caused_by,
    )


def merge(number: int, caused_by: dict) -> dict:
    return make_event(
        "ai_factory.merge.completed.v1",
        {"repository": "ai-factory/penguin", "summary": "synthetic merge fact"},
        number,
        caused_by=caused_by,
    )


def intervention(number: int, caused_by: dict) -> dict:
    return make_event(
        "ai_factory.human_intervention.requested.v1",
        {"summary": "synthetic intervention", "context": "synthetic context"},
        number,
        caused_by=caused_by,
    )


def resolution(number: int, caused_by: dict) -> dict:
    return make_event(
        "ai_factory.human_intervention.resolved.v1",
        {"resolution": "synthetic resolution"},
        number,
        caused_by=caused_by,
    )


def replayed(event_or_raw, offset: int):
    raw = (
        event_or_raw
        if isinstance(event_or_raw, bytes)
        else serialize_event(event_or_raw)
    )
    return annotate_message(
        topic=FACTORY_EVENTS_TOPIC,
        partition=0,
        offset=offset,
        key=None,
        value=raw,
    )


def replayed_chain(events: list[dict | bytes]):
    return [replayed(event, index) for index, event in enumerate(events)]


def only_item(projection):
    assert len(projection.work_items) == 1
    return projection.work_items[0]


class StateFoldTest(unittest.TestCase):
    def test_pitch_without_implementation_is_approved(self):
        root = pitch(1, "approved fixture")
        item = only_item(derive_work_projection(replayed_chain([root])))
        self.assertEqual(item.state, "approved")
        self.assertEqual(item.pitch_title, "approved fixture")
        self.assertEqual(item.event_count, 1)
        self.assertEqual(item.last_event_type, "ai_factory.pitch.approved.v1")

    def test_completed_implementation_without_matching_audit_is_implemented(self):
        root = pitch(1, "implemented fixture")
        impl = implementation(2, root)
        item = only_item(derive_work_projection(replayed_chain([root, impl])))
        self.assertEqual(item.state, "implemented")
        self.assertEqual(item.event_count, 2)
        self.assertEqual(item.last_event_type, "ai_factory.implementation.completed.v1")

    def test_pass_audit_of_latest_implementation_is_audit_passed(self):
        root = pitch(1, "pass fixture")
        impl = implementation(2, root)
        audit_pass = audit(3, impl, "pass")
        item = only_item(derive_work_projection(replayed_chain([root, impl, audit_pass])))
        self.assertEqual(item.state, "audit-passed")

    def test_reject_audit_of_latest_implementation_is_audit_rejected(self):
        root = pitch(1, "reject fixture")
        impl = implementation(2, root)
        audit_reject = audit(3, impl, "reject")
        item = only_item(derive_work_projection(replayed_chain([root, impl, audit_reject])))
        self.assertEqual(item.state, "audit-rejected")

    def test_blocked_latest_implementation_is_blocked(self):
        root = pitch(1, "blocked fixture")
        impl = implementation(2, root, outcome="blocked")
        item = only_item(derive_work_projection(replayed_chain([root, impl])))
        self.assertEqual(item.state, "blocked")

    def test_correction_implementation_supersedes_rejecting_audit(self):
        root = pitch(1, "correction fixture")
        first_impl = implementation(2, root)
        rejection = audit(3, first_impl, "reject")
        corrected_impl = implementation(4, rejection)
        item = only_item(
            derive_work_projection(
                replayed_chain([root, first_impl, rejection, corrected_impl])
            )
        )
        self.assertEqual(item.state, "implemented")
        self.assertEqual(item.event_count, 4)
        self.assertEqual(item.last_event_type, "ai_factory.implementation.completed.v1")

    def test_audit_of_superseded_implementation_does_not_change_new_state(self):
        root = pitch(1, "stale audit fixture")
        first_impl = implementation(2, root)
        rejection = audit(3, first_impl, "reject")
        corrected_impl = implementation(4, rejection)
        stale_pass = audit(5, first_impl, "pass")
        item = only_item(
            derive_work_projection(
                replayed_chain([root, first_impl, rejection, corrected_impl, stale_pass])
            )
        )
        self.assertEqual(item.state, "implemented")

    def test_merge_completed_is_terminal_merged_state(self):
        root = pitch(1, "merged fixture")
        impl = implementation(2, root)
        audit_pass = audit(3, impl, "pass")
        merged = merge(4, audit_pass)
        item = only_item(derive_work_projection(replayed_chain([root, impl, audit_pass, merged])))
        self.assertEqual(item.state, "merged")
        self.assertEqual(item.last_event_type, "ai_factory.merge.completed.v1")

    def test_unresolved_intervention_is_escalated_state(self):
        root = pitch(1, "escalated fixture")
        request = intervention(2, root)
        item = only_item(derive_work_projection(replayed_chain([root, request])))
        self.assertEqual(item.state, "escalated")

    def test_resolved_intervention_reveals_underlying_state(self):
        root = pitch(1, "resolved fixture")
        impl = implementation(2, root)
        request = intervention(3, impl)
        resolved = resolution(4, request)
        item = only_item(derive_work_projection(replayed_chain([root, impl, request, resolved])))
        self.assertEqual(item.state, "implemented")

    def test_later_lifecycle_progress_supersedes_stale_intervention(self):
        root = pitch(1, "progress fixture")
        request = intervention(2, root)
        impl = implementation(3, root)
        item = only_item(derive_work_projection(replayed_chain([root, request, impl])))
        self.assertEqual(item.state, "implemented")

    def test_merge_dominates_spurious_post_merge_intervention(self):
        root = pitch(1, "post-merge noise fixture")
        impl = implementation(2, root)
        audit_pass = audit(3, impl, "pass")
        merged = merge(4, audit_pass)
        spurious = intervention(5, audit_pass)
        item = only_item(derive_work_projection(replayed_chain([root, impl, audit_pass, merged, spurious])))
        self.assertEqual(item.state, "merged")

    def test_unknown_type_is_ignored_for_state_but_counted(self):
        root = pitch(1, "unknown fixture")
        unknown = make_event(
            "ai_factory.future.unknown.v1",
            {"future": True},
            2,
            caused_by=root,
        )
        projection = derive_work_projection(replayed_chain([root, unknown]))
        item = only_item(projection)
        self.assertEqual(item.state, "approved")
        self.assertEqual(item.event_count, 2)
        self.assertEqual(item.unknown_type_count, 1)
        self.assertEqual(item.invalid_event_count, 1)
        self.assertEqual(len(projection.invalid_messages), 1)
        self.assertIn(
            "unregistered-event-type", projection.invalid_messages[0].failure_codes
        )

    def test_invalid_known_type_is_counted_but_does_not_mutate_state(self):
        root = pitch(1, "invalid implementation fixture")
        invalid_impl = implementation(2, root)
        invalid_impl["data"]["outcome"] = "not-an-outcome"
        projection = derive_work_projection(replayed_chain([root, invalid_impl]))
        item = only_item(projection)
        self.assertEqual(item.state, "approved")
        self.assertEqual(item.event_count, 2)
        self.assertEqual(item.invalid_event_count, 1)

    def test_malformed_message_surfaces_without_crashing(self):
        root = pitch(1, "malformed neighbor fixture")
        projection = derive_work_projection(
            replayed_chain([root, b"this is raw non-JSON evidence"])
        )
        item = only_item(projection)
        self.assertEqual(item.state, "approved")
        self.assertEqual(item.event_count, 1)
        self.assertEqual(projection.malformed_message_count, 1)
        self.assertEqual(len(projection.invalid_messages), 1)
        invalid = projection.invalid_messages[0]
        self.assertEqual(invalid.offset, 1)
        self.assertIn("event-json-malformed", invalid.failure_codes)
        self.assertIsNotNone(invalid.decode_error)

    def test_independent_synthetic_chains_fold_to_the_closed_state_set(self):
        chains = []
        base = 100
        outcomes = []
        for index, flavor in enumerate(
            ["approved", "implemented", "passed", "rejected", "blocked"]
        ):
            root = pitch(base + index * 10, f"{flavor} chain")
            events = [root]
            if flavor != "approved":
                impl = implementation(
                    base + index * 10 + 1,
                    root,
                    outcome="blocked" if flavor == "blocked" else "completed",
                )
                events.append(impl)
                if flavor in {"passed", "rejected"}:
                    events.append(
                        audit(
                            base + index * 10 + 2,
                            impl,
                            "pass" if flavor == "passed" else "reject",
                        )
                    )
            chains.extend(events)
            outcomes.append(
                {
                    "approved": "approved",
                    "implemented": "implemented",
                    "passed": "audit-passed",
                    "rejected": "audit-rejected",
                    "blocked": "blocked",
                }[flavor]
            )
        projection = derive_work_projection(replayed_chain(chains))
        self.assertEqual(
            sorted(item.state for item in projection.work_items),
            sorted(outcomes),
        )
        self.assertTrue(all(item.state in {
            "approved", "implemented", "audit-passed", "audit-rejected", "blocked", "merged", "escalated"
        } for item in projection.work_items))


class UUIDCaseFoldTest(unittest.TestCase):
    """Adversarial case-canonicalization coverage with alphabetic-hex UUIDs."""

    def alpha_pitch(self, number: int, title: str) -> dict:
        return make_alpha_event(
            "ai_factory.pitch.approved.v1",
            {"title": title, "pitch_text": "synthetic approved pitch"},
            number,
        )

    def alpha_implementation(self, number: int, caused_by: dict, outcome: str = "completed") -> dict:
        return make_alpha_event(
            "ai_factory.implementation.completed.v1",
            {
                "outcome": outcome,
                "summary": "synthetic implementation fact",
                "repository": "ai-factory/penguin",
            },
            number,
            caused_by=caused_by,
        )

    def alpha_audit(self, number: int, caused_by: dict, verdict: str) -> dict:
        return make_alpha_event(
            "ai_factory.audit.completed.v1",
            {"verdict": verdict, "findings": "synthetic audit fact"},
            number,
            caused_by=caused_by,
        )

    def test_uppercase_correlated_chain_folds_to_implemented_and_does_not_vanish(self):
        root = uppercased_ids(self.alpha_pitch(1, "uppercase chain"))
        impl = self.alpha_implementation(2, root)
        impl["correlationid"] = root["correlationid"].upper()
        impl["causationid"] = root["id"].upper()
        impl["id"] = impl["id"].upper()
        projection = derive_work_projection(replayed_chain([root, impl]))
        item = only_item(projection)
        self.assertEqual(item.state, "implemented")
        self.assertEqual(item.event_count, 2)
        # Reported correlation id preserves the pitch envelope's original text.
        self.assertEqual(item.correlation_id, root["correlationid"])
        self.assertEqual(item.correlation_id, root["correlationid"].upper())

    def test_uppercase_causation_audit_yields_audit_passed(self):
        root = self.alpha_pitch(1, "uppercase causation chain")
        impl = self.alpha_implementation(2, root)
        audit_pass = self.alpha_audit(3, impl, "pass")
        audit_pass["causationid"] = impl["id"].upper()
        self.assertNotEqual(audit_pass["causationid"], impl["id"])
        item = only_item(
            derive_work_projection(replayed_chain([root, impl, audit_pass]))
        )
        self.assertEqual(item.state, "audit-passed")
        self.assertEqual(item.event_count, 3)

    def test_mixed_case_correlation_events_share_one_chain(self):
        root = self.alpha_pitch(1, "mixed-case chain")
        impl = self.alpha_implementation(2, root)
        impl["correlationid"] = impl["correlationid"].upper()
        self.assertNotEqual(impl["correlationid"], root["correlationid"])
        projection = derive_work_projection(replayed_chain([root, impl]))
        item = only_item(projection)
        self.assertEqual(item.state, "implemented")
        self.assertEqual(item.event_count, 2)

    def test_mixed_case_chain_with_audit_folds_to_audit_rejected(self):
        root = uppercased_ids(self.alpha_pitch(1, "mixed reject chain"))
        impl = self.alpha_implementation(2, root)
        # implementation shares the chain semantically but uses lowercase text
        impl["correlationid"] = impl["correlationid"].lower()
        rejection = self.alpha_audit(3, impl, "reject")
        rejection["correlationid"] = rejection["correlationid"].upper()
        rejection["causationid"] = impl["id"].upper()
        item = only_item(
            derive_work_projection(replayed_chain([root, impl, rejection]))
        )
        self.assertEqual(item.state, "audit-rejected")
        self.assertEqual(item.event_count, 3)

    def test_case_variant_chains_do_not_split_into_two_work_items(self):
        root = self.alpha_pitch(1, "anti-split chain")
        impl = self.alpha_implementation(2, root)
        impl["correlationid"] = impl["correlationid"].upper()
        audit_pass = self.alpha_audit(3, impl, "pass")
        audit_pass["correlationid"] = root["correlationid"]
        audit_pass["causationid"] = impl["id"].upper()
        projection = derive_work_projection(replayed_chain([root, impl, audit_pass]))
        self.assertEqual(len(projection.work_items), 1)
        self.assertEqual(projection.work_items[0].state, "audit-passed")


class SQLiteMaterializationTest(unittest.TestCase):
    def projection_fixture(self):
        root = pitch(1, "sqlite fixture")
        impl = implementation(2, root)
        audit_pass = audit(3, impl, "pass")
        messages = replayed_chain([root, impl, audit_pass, b"raw non-json"])
        return messages

    def test_delete_and_rebuild_produces_identical_content(self):
        messages = self.projection_fixture()
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "projection.sqlite"
            rebuild_work_projection(messages, database)
            first = projection_content_snapshot(database)
            database.unlink()
            rebuild_work_projection(messages, database)
            second = projection_content_snapshot(database)
        self.assertEqual(first, second)
        content = json.loads(first)
        self.assertEqual(content["workItems"][0]["state"], "audit-passed")
        self.assertEqual(len(content["invalidMessages"]), 1)

    def test_two_consecutive_full_rebuilds_produce_identical_content(self):
        messages = self.projection_fixture()
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "projection.sqlite"
            rebuild_work_projection(messages, database)
            first = projection_content_snapshot(database)
            rebuild_work_projection(messages, database)
            second = projection_content_snapshot(database)
        self.assertEqual(first, second)


class QueryCommandOfflineTest(unittest.TestCase):
    def test_query_rebuilds_and_prints_machine_parseable_work_item_and_summary(self):
        root = pitch(1, "query fixture")
        impl = implementation(2, root)
        messages = replayed_chain([root, impl, b"raw non-json"])
        with tempfile.TemporaryDirectory() as directory:
            database = str(Path(directory) / "projection.sqlite")
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch.object(event_cli, "replay_events", return_value=iter(messages)):
                with mock.patch.dict(
                    os.environ,
                    {event_cli.BOOTSTRAP_SERVERS_ENV: "offline.invalid:9092"},
                    clear=True,
                ):
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        code = event_cli.main(
                            ["query", FACTORY_EVENTS_TOPIC, "--database", database]
                        )

        self.assertEqual(code, 0, stderr.getvalue())
        lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["kind"], "work-item")
        self.assertEqual(lines[0]["correlationId"], root["correlationid"])
        self.assertEqual(lines[0]["pitchTitle"], "query fixture")
        self.assertEqual(lines[0]["state"], "implemented")
        self.assertEqual(lines[0]["eventCount"], 2)
        self.assertEqual(lines[1]["kind"], "invalid-message-summary")
        self.assertEqual(lines[1]["totalInvalidMessageCount"], 1)
        self.assertEqual(lines[1]["malformedMessageCount"], 1)
        self.assertEqual(lines[1]["invalidMessages"][0]["offset"], 2)

    def test_query_rejects_empty_database_path_as_usage_error(self):
        for bad_path in ("", "   "):
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = event_cli.main(
                    ["query", FACTORY_EVENTS_TOPIC, "--database", bad_path]
                )
            self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
            self.assertEqual(stdout.getvalue(), "")
            self.assertIn("--database must be a non-empty", stderr.getvalue())

    def test_query_rejects_deadletter_projection_as_usage_error(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = event_cli.main(
                ["query", "ai-factory.deadletter.v1", "--database", "/tmp/unused.sqlite"]
            )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("deadletter topic is not projected", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
