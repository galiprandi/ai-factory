"""Offline tests for runtime contract artifact loading.

The SDK must load schemas and the event-type registry from `contracts/events/`
at runtime through a configurable path, never from embedded copies. These
tests prove both the default repository loading and the configurable-path
behavior, including loud failure when artifacts are inconsistent.

No broker or network access is required or used by any test in this module.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from ai_factory_events import Contract, validate_event
from ai_factory_events.contract import default_contract_root
from ai_factory_events.errors import ContractError

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
CONTRACT_ROOT = REPOSITORY_ROOT / "contracts" / "events"


def valid_event_text() -> str:
    return (CONTRACT_ROOT / "fixtures" / "events" / "valid" / "root.json").read_text(
        encoding="utf-8"
    )


def copy_contract_artifacts(target: Path) -> Path:
    destination = target / "contracts-copy"
    shutil.copytree(CONTRACT_ROOT, destination)
    return destination


class DefaultContractLoadingTest(unittest.TestCase):
    def test_default_contract_root_is_repository_copy(self):
        self.assertEqual(default_contract_root(), CONTRACT_ROOT.resolve())

    def test_default_contract_loads_and_validates(self):
        contract = Contract.load()
        self.assertIn("ai_factory.contract_fixture.recorded.v1", contract.registry_entries)
        self.assertIn("ai_factory.pitch.approved.v1", contract.registry_entries)
        self.assertEqual(validate_event(valid_event_text()), [])

    def test_registry_distinguishes_fixture_and_operational_entries(self):
        registry = json.loads(
            (CONTRACT_ROOT / "registry" / "event-types.v1.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertIs(registry["fixture_only"], False)
        entries = {entry["type"]: entry for entry in registry["entries"]}
        fixture = entries["ai_factory.contract_fixture.recorded.v1"]
        operational = entries["ai_factory.pitch.approved.v1"]
        self.assertEqual((fixture["operational"], fixture["status"]), (False, "fixture-only"))
        self.assertEqual((operational["operational"], operational["status"]), (True, "operational"))
        self.assertEqual(
            operational["dataschema"], "urn:ai-factory:schema:pitch.approved.v1"
        )
        self.assertEqual(
            operational["payload_schema_file"],
            "schemas/payloads/pitch.approved.v1.schema.json",
        )

    def test_validation_patterns_compiled_from_envelope_schema(self):
        contract = Contract.load()
        envelope = json.loads(
            (CONTRACT_ROOT / "schemas" / "base-envelope.v1.schema.json").read_text(
                encoding="utf-8"
            )
        )
        # the runtime validation patterns must come from the schema artifact itself
        self.assertEqual(
            contract.type_pattern.pattern, envelope["properties"]["type"]["pattern"]
        )
        self.assertEqual(
            contract.uuid_pattern.pattern, envelope["properties"]["id"]["pattern"]
        )
        self.assertEqual(
            contract.dataschema_pattern.pattern,
            envelope["properties"]["dataschema"]["pattern"],
        )


class ConfigurableContractPathTest(unittest.TestCase):
    def test_contract_loads_from_explicit_configurable_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            copied = copy_contract_artifacts(Path(tmp))
            contract = Contract.load(copied, use_cache=False)
            issues = validate_event(valid_event_text(), contract=contract)
            self.assertEqual(issues, [])

    def test_missing_payload_schema_file_fails_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            copied = copy_contract_artifacts(Path(tmp))
            (copied / "schemas" / "payloads" / "contract_fixture.recorded.v1.schema.json").unlink()
            with self.assertRaises(ContractError) as context:
                Contract.load(copied, use_cache=False)
            codes = [code for code, _message in context.exception.issues]
            self.assertIn("artifact-missing", codes)

    def test_registry_dataschema_mismatch_fails_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            copied = copy_contract_artifacts(Path(tmp))
            registry_path = copied / "registry" / "event-types.v1.json"
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["entries"][0]["dataschema"] = "urn:ai-factory:schema:contract_fixture.other.v1"
            registry_path.write_text(json.dumps(registry), encoding="utf-8")
            with self.assertRaises(ContractError):
                Contract.load(copied, use_cache=False)

    def test_missing_contract_root_fails_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist"
            with self.assertRaises(ContractError):
                Contract.load(missing, use_cache=False)

    def test_sdk_has_no_embedded_schema_copies(self):
        sdk_dir = REPOSITORY_ROOT / "ai_factory_events"
        for path in sdk_dir.rglob("*.json"):
            self.fail(f"SDK must not embed schema copies as JSON files, found {path}")


if __name__ == "__main__":
    unittest.main()
