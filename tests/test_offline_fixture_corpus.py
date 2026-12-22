"""Offline SDK validation evidence against the contract fixture corpus.

This suite validates every fixture event in `contracts/events/fixtures/`
through the reusable SDK validation layer and asserts outcomes identical to
the explicit contract fixture expectations:

- every valid fixture passes validation with zero issues;
- every invalid fixture is rejected, and the machine-readable failure codes
  cover the explicit required codes declared in `invalid-expectations.json`.

Fixture files are validated as raw JSON text so duplicate-member detection
applies exactly as it does for the MP-02 harness. No broker or network access
is required or used. The MP-02 fixture harness is never imported.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from ai_factory_events import validate_event

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_ROOT = REPOSITORY_ROOT / "contracts" / "events" / "fixtures"
VALID_EVENTS_DIR = FIXTURES_ROOT / "events" / "valid"
INVALID_EVENTS_DIR = FIXTURES_ROOT / "events" / "invalid"
INVALID_EXPECTATIONS_PATH = FIXTURES_ROOT / "invalid-expectations.json"


def load_invalid_expectations() -> dict:
    manifest = json.loads(INVALID_EXPECTATIONS_PATH.read_text(encoding="utf-8"))
    return manifest["expectations"]


class ValidFixtureCorpusTest(unittest.TestCase):
    def test_valid_fixture_files_exist(self):
        valid_files = sorted(VALID_EVENTS_DIR.glob("*.json"))
        self.assertGreaterEqual(len(valid_files), 4, "the MP-02 corpus must contain valid fixtures")

    def test_all_valid_fixtures_pass(self):
        valid_files = sorted(VALID_EVENTS_DIR.glob("*.json"))
        failures = {}
        for path in valid_files:
            issues = validate_event(path.read_text(encoding="utf-8"))
            if issues:
                failures[path.name] = [(issue.code, issue.message) for issue in issues]
        self.assertEqual(
            failures,
            {},
            f"valid fixtures must pass validation with zero issues: {failures}",
        )
        self.assertEqual(
            len(valid_files),
            10,
            "this evidence run expects exactly 10 valid fixtures (4 MP-02 fixture-type fixtures plus the MP-05 pitch.approved fixture, the MP-06 implementation.completed and audit.completed fixtures, the MP-12/13 human_intervention fixtures, and the MP-16/17 merge.completed fixture)",
        )


class InvalidFixtureCorpusTest(unittest.TestCase):
    def test_all_invalid_fixtures_are_rejected_with_expected_codes(self):
        expectations = load_invalid_expectations()
        invalid_files = sorted(INVALID_EVENTS_DIR.glob("*.json"))
        self.assertEqual(
            len(invalid_files),
            79,
            "this evidence run expects exactly 79 invalid fixtures (31 pre-MP-05 fixtures plus 10 pitch.approved payload fixtures plus 22 MP-06 implementation.completed/audit.completed payload fixtures plus 8 MP-12/13 human_intervention payload fixtures plus 8 MP-16/17 merge.completed payload fixtures)",
        )
        self.assertEqual(
            len(expectations),
            len(invalid_files),
            "every invalid fixture must have explicit expected failure codes",
        )

        problems = []
        rejected_count = 0
        for path in invalid_files:
            issues = validate_event(path.read_text(encoding="utf-8"))
            actual_codes = {issue.code for issue in issues}
            required_codes = expectations[path.name]["required_codes"]
            missing_codes = [code for code in required_codes if code not in actual_codes]
            if not issues:
                problems.append(f"{path.name}: accepted but must be rejected")
            elif missing_codes:
                problems.append(
                    f"{path.name}: missing expected failure codes {missing_codes}; got {sorted(actual_codes)}"
                )
            else:
                rejected_count += 1

        self.assertEqual(problems, [], "invalid fixture outcome mismatches: " + "; ".join(problems))
        self.assertEqual(rejected_count, len(invalid_files))


if __name__ == "__main__":
    unittest.main()
