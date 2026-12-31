"""Contract-exactness proof for the event-type constants causal truth folds on.

The intake-verdict defect that motivates this module: a misspelled event-type
string in a locally duplicated constant silently never matched any bus fact,
making causal-truth folding wrong in exactly the invisible way. Every type
string causal truth logic uses must match the registered contract exactly.
"""

import json
import unittest
from pathlib import Path

from ai_factory_runtime import causal_truth

REGISTRY_PATH = Path(__file__).resolve().parent.parent / "contracts" / "events" / "registry" / "event-types.v1.json"


def _registered_types() -> set[str]:
    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return {entry["type"] for entry in registry["entries"]}


class CausalTruthEventTypeContractTest(unittest.TestCase):
    def test_intake_verdict_type_matches_registered_contract(self) -> None:
        """The intake verdict type string used in causal truth logic is the registered contract type."""

        registered = _registered_types()
        canonical = "ai_factory.intake.verdict_recorded.v1"
        self.assertIn(canonical, registered)
        # The defective duplicate constant is gone: causal truth must not
        # define any intake-verdict constant of its own.
        self.assertFalse(hasattr(causal_truth, "INTAKE_VERDICT_TYPES"))

    def test_every_type_constant_used_by_causal_truth_is_registered(self) -> None:
        """No misspelled or unregistered type string remains in causal truth."""

        registered = _registered_types()
        module_types: set[str] = set()
        for name in ("INTERVENTION_REQUESTED", "INTERVENTION_RESOLVED"):
            value = getattr(causal_truth, name, None)
            self.assertIsInstance(value, str, name)
            module_types.add(value)
        for name in ("MERGE_COMPLETED_TYPES",):
            value = getattr(causal_truth, name, None)
            self.assertIsNotNone(value, name)
            module_types.update(value)
        for type_string in sorted(module_types):
            self.assertIn(type_string, registered, f"unregistered event type in causal truth: {type_string}")

    def test_no_duplicate_local_event_type_definitions_in_causal_truth(self) -> None:
        """causal_truth.py must not locally define raw ai_factory.* type literals."""

        source = (Path(causal_truth.__file__)).read_text(encoding="utf-8")
        self.assertNotIn('"ai_factory.', source, "causal_truth.py defines raw event-type literals locally")
        self.assertNotIn("'ai_factory.", source, "causal_truth.py defines raw event-type literals locally")


if __name__ == "__main__":
    unittest.main()
