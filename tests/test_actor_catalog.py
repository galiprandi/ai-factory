"""Offline tests for the MP-12 declarative actor catalog."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from ai_factory_runtime.catalog import ActorCatalogError, load_actor_catalog

CATALOG_PATH = Path("contracts/actors/actor-catalog.v1.json")


class ActorCatalogTest(unittest.TestCase):
    def test_repository_catalog_has_fixture_echo_and_goose_operational_entries(self):
        catalog = load_actor_catalog(CATALOG_PATH)
        self.assertEqual(catalog.catalog_version, 1)
        self.assertEqual(len(catalog.actors), 5)
        actor = catalog.actors[0]
        self.assertEqual(actor.catalog_identity, "fixture.echo.v1")
        self.assertEqual(actor.actor_identity_suffix, "fixture.echo")
        self.assertEqual(actor.reacts_to, ("ai_factory.contract_fixture.recorded.v1",))
        self.assertEqual(actor.expected_completion_fact_types, ("ai_factory.contract_fixture.recorded.v1",))
        self.assertEqual(actor.runtime.image, "ai-factory-echo-fixture-actor:local")
        self.assertEqual(actor.runtime.cpu_limit, "0.25")
        self.assertEqual(actor.runtime.memory_limit, "128m")
        self.assertEqual(actor.runtime.pids_limit, 64)
        self.assertIsNone(actor.git)
        builder = catalog.actors[1]
        self.assertEqual(builder.catalog_identity, "builder.goose.v1")
        self.assertEqual(builder.reacts_to, ("ai_factory.pitch.approved.v1",))
        self.assertEqual(builder.expected_completion_fact_types, ("ai_factory.implementation.completed.v2",))
        self.assertIsNotNone(builder.git)
        assert builder.git is not None
        self.assertEqual(builder.git.actor_name, "ai-factory-builder")
        self.assertTrue(builder.git.branch_prefix)
        self.assertIsNone(builder.audit)
        auditor = catalog.actors[2]
        self.assertEqual(auditor.catalog_identity, "auditor.goose.v1")
        self.assertEqual(auditor.reacts_to, ("ai_factory.implementation.completed.v1", "ai_factory.implementation.completed.v2"))
        self.assertEqual(auditor.expected_completion_fact_types, ("ai_factory.audit.completed.v2",))
        self.assertEqual(auditor.runtime.image, "ai-factory-goose-acp:1.64.0")
        self.assertEqual(auditor.runtime.command, ("goose-acp",))
        self.assertIsNone(auditor.git)
        self.assertIsNotNone(auditor.audit)
        merger = catalog.actors[3]
        self.assertEqual(merger.catalog_identity, "merger.goose.v1")
        self.assertEqual(merger.reacts_to, ("ai_factory.audit.completed.v1", "ai_factory.audit.completed.v2"))
        self.assertEqual(merger.expected_completion_fact_types, ("ai_factory.merge.completed.v2",))
        self.assertEqual(merger.runtime.image, "ai-factory-goose-acp:1.64.0")
        self.assertEqual(merger.runtime.command, ("goose-acp",))
        self.assertIsNone(merger.git)
        self.assertIsNone(merger.audit)
        self.assertIsNotNone(merger.merger)
        gatekeeper = catalog.actors[4]
        self.assertEqual(gatekeeper.catalog_identity, "gatekeeper.goose.v1")
        self.assertEqual(gatekeeper.reacts_to, ("ai_factory.intake.submitted.v1",))
        self.assertEqual(gatekeeper.expected_completion_fact_types, ("ai_factory.intake.verdict_recorded.v1",))
        self.assertEqual(gatekeeper.runtime.image, "ai-factory-goose-acp:1.64.0")
        self.assertEqual(gatekeeper.runtime.command, ("goose-acp",))
        self.assertIsNone(gatekeeper.git)
        self.assertIsNone(gatekeeper.audit)
        self.assertIsNone(gatekeeper.merger)
        self.assertIsNotNone(gatekeeper.gatekeeper)

    def test_mp25_validation_and_e2e_catalogs_load_with_unique_trigger_ownership(self):
        validation = load_actor_catalog("contracts/actors/actor-catalog.mp25-validation.v1.json")
        self.assertEqual(len(validation.actors), 1)
        self.assertEqual(validation.actors[0].reacts_to, ("ai_factory.intake.submitted.v1",))
        self.assertIsNotNone(validation.actors[0].gatekeeper)
        e2e = load_actor_catalog("contracts/actors/actor-catalog.mp25-e2e-agy.v1.json")
        self.assertEqual(len(e2e.actors), 5)
        self.assertEqual(e2e.actor_for_type("ai_factory.intake.submitted.v1").catalog_identity, "gatekeeper.agy.v1")
        self.assertEqual(e2e.actor_for_type("ai_factory.pitch.approved.v1").catalog_identity, "builder.agy.v1")
        self.assertEqual(e2e.actor_for_type("ai_factory.implementation.completed.v2").catalog_identity, "auditor.devin.v1")

    def test_mp26_goose_validation_catalogs_load_with_unique_trigger_ownership(self):
        validation = load_actor_catalog("contracts/actors/actor-catalog.goose-validation.v1.json")
        self.assertEqual(len(validation.actors), 5)
        self.assertEqual(validation.actor_for_type("ai_factory.intake.submitted.v1").catalog_identity, "gatekeeper.goose.v1")
        self.assertEqual(validation.actor_for_type("ai_factory.pitch.approved.v1").catalog_identity, "builder.goose.v1")
        self.assertEqual(validation.actor_for_type("ai_factory.implementation.completed.v2").catalog_identity, "auditor.goose.v1")
        self.assertEqual(validation.actor_for_type("ai_factory.audit.completed.v2").catalog_identity, "merger.goose.v1")
        for actor in validation.actors[1:]:
            self.assertEqual(actor.runtime.image, "ai-factory-goose-acp:1.64.0")
            self.assertEqual(actor.runtime.command, ("goose-acp",))
            self.assertEqual(len(actor.runtime.auth_mounts), 2)
            for env_name, _value in actor.runtime.environment:
                self.assertNotIn("KEY", env_name.upper())
                self.assertNotIn("TOKEN", env_name.upper())
        corpus = load_actor_catalog("contracts/actors/actor-catalog.goose-gatekeeper-validation.v1.json")
        self.assertEqual(len(corpus.actors), 1)
        self.assertEqual(corpus.actors[0].catalog_identity, "gatekeeper.goose.v1")
        self.assertIsNotNone(corpus.actors[0].gatekeeper)

    def test_generic_runtime_auth_injection_schema_is_loaded(self):
        catalog = load_actor_catalog(CATALOG_PATH)
        builder = catalog.actors[1]
        self.assertEqual(builder.runtime.environment, ())
        self.assertEqual(len(builder.runtime.auth_mounts), 2)
        mount = builder.runtime.auth_mounts[0]
        self.assertEqual(mount.host_path, "~/.ai-factory/goose-openai-compatible/config")
        self.assertEqual(mount.container_path, "/home/builder/.config/goose")

    def test_devin_fallback_catalog_is_preserved_and_loads(self):
        fallback = load_actor_catalog("contracts/actors/actor-catalog.devin-fallback.v1.json")
        self.assertEqual(len(fallback.actors), 5)
        self.assertEqual(fallback.actor_for_type("ai_factory.pitch.approved.v1").catalog_identity, "builder.devin.v1")
        self.assertEqual(fallback.actor_for_type("ai_factory.intake.submitted.v1").catalog_identity, "gatekeeper.devin.v1")
        self.assertEqual(fallback.actor_for_type("ai_factory.implementation.completed.v2").catalog_identity, "auditor.devin.v1")
        self.assertEqual(fallback.actor_for_type("ai_factory.audit.completed.v2").catalog_identity, "merger.devin.v1")

    def test_credential_shaped_static_environment_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._copy_catalog(tmp)
            document = json.loads(path.read_text(encoding="utf-8"))
            document["actors"][0]["runtime"]["environment"] = {"EXAMPLE_API_KEY": "not-a-real-secret"}
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(ActorCatalogError, "credential-shaped"):
                load_actor_catalog(path)

    def test_auth_mount_rejects_traversing_container_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._copy_catalog(tmp)
            document = json.loads(path.read_text(encoding="utf-8"))
            document["actors"][0]["runtime"]["auth_mounts"] = [
                {"host_path": "/tmp/auth", "container_path": "/home/builder/../auth"}
            ]
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(ActorCatalogError, "non-traversing"):
                load_actor_catalog(path)

    def test_missing_catalog_fails_closed(self):
        with self.assertRaisesRegex(ActorCatalogError, "missing"):
            load_actor_catalog("does-not-exist.json")

    def _copy_catalog(self, directory: str) -> Path:
        path = Path(directory) / "catalog.json"
        shutil.copyfile(CATALOG_PATH, path)
        return path

    def test_malformed_catalog_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.json"
            path.write_text("{not-json", encoding="utf-8")
            with self.assertRaisesRegex(ActorCatalogError, "malformed JSON"):
                load_actor_catalog(path)

    def test_unknown_event_type_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._copy_catalog(tmp)
            document = json.loads(path.read_text(encoding="utf-8"))
            document["actors"][0]["reacts_to"] = ["ai_factory.unknown.triggered.v1"]
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(ActorCatalogError, "unregistered event types"):
                load_actor_catalog(path)

    def test_corrupt_runtime_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._copy_catalog(tmp)
            document = json.loads(path.read_text(encoding="utf-8"))
            document["actors"][0]["runtime"]["timeout_seconds"] = 0
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(ActorCatalogError, "timeout_seconds"):
                load_actor_catalog(path)


if __name__ == "__main__":
    unittest.main()
