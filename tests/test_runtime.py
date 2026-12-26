"""Offline tests for ephemeral runtime command construction."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.runtime import AcpDockerRuntime


class RuntimeCommandTest(unittest.TestCase):
    def test_docker_command_is_ephemeral_nonprivileged_and_resource_limited(self):
        actor = load_actor_catalog().actors[0]
        runtime = AcpDockerRuntime(bootstrap_servers=[], output_topic="ai-factory.smoke.v1")
        args = runtime.docker_args(actor)
        self.assertIn("--rm", args)
        self.assertIn("-i", args)
        self.assertIn("--init", args)
        self.assertIn("no-new-privileges", args)
        self.assertIn("ALL", args)
        self.assertIn("--read-only", args)
        self.assertIn("0.25", args)
        self.assertIn("128m", args)
        self.assertIn("64", args)
        self.assertNotIn("--privileged", args)
        self.assertEqual(args[-2:], ["python", "/app/echo_agent.py"])

    def test_bootstrap_hostname_is_mapped_using_host_resolution(self):
        actor = load_actor_catalog().actors[0]
        runtime = AcpDockerRuntime(
            bootstrap_servers=["lenovo.local:9092"], output_topic="ai-factory.smoke.v1"
        )
        with patch("socket.gethostbyname", return_value="172.27.0.1"):
            args = runtime.docker_args(actor)
        index = args.index("--add-host")
        self.assertEqual(args[index + 1], "lenovo.local:172.27.0.1")

    def test_raw_key_named_auth_file_is_generically_redacted(self):
        import tempfile
        from pathlib import Path
        from ai_factory_runtime.catalog import AuthMountSpec
        from ai_factory_runtime.runtime import _redact_harness_auth

        secret_value = "raw-openai-compatible-test-secret-value"
        with tempfile.TemporaryDirectory() as tmp:
            auth = Path(tmp) / "openai-compatible-key"
            auth.write_text(secret_value + "\n", encoding="utf-8")
            serialized = json.dumps({"message": f"echoed {secret_value} here"})
            redacted = _redact_harness_auth(
                serialized,
                (AuthMountSpec(host_path=str(auth), container_path="/run/auth/openai-compatible-key"),),
            )
            self.assertNotIn(secret_value, redacted)
            self.assertIn("***REDACTED***", redacted)

    def test_delivery_command_uses_generic_catalog_auth_mounts_and_environment(self):
        import tempfile
        from pathlib import Path
        from ai_factory_runtime.delivery import DeliveryContext
        from ai_factory_runtime.routing import RoutingConfig

        catalog = load_actor_catalog()
        actor = catalog.actors[1]
        with tempfile.TemporaryDirectory() as tmp:
            auth = Path(tmp) / "credentials.toml"
            auth.write_text("api_key = 'test-secret-material'", encoding="utf-8")
            raw_key = Path(tmp) / "openai-compatible-credential"
            raw_key.write_text("test-raw-key-material\n", encoding="utf-8")
            mutable = json.loads(Path("contracts/actors/actor-catalog.v1.json").read_text(encoding="utf-8"))
            mutable["actors"][1]["runtime"]["auth_mounts"][0]["host_path"] = str(auth)
            mutable["actors"][1]["runtime"]["auth_mounts"][1]["host_path"] = str(raw_key)
            catalog_path = Path(tmp) / "catalog.json"
            catalog_path.write_text(json.dumps(mutable), encoding="utf-8")
            actor = load_actor_catalog(catalog_path).actors[1]
            delivery = DeliveryContext(
                workdir=Path(tmp) / "work",
                routing=RoutingConfig(target_repository="example/repo", base_branch="main"),
                branch="ai-factory/test",
                actor_name="ai-factory-builder",
                actor_email="ai-factory-builder@ai-factory.local",
                base_sha="0" * 40,
                prepare_receipt={},
                prompt="prompt",
            )
            runtime = AcpDockerRuntime(bootstrap_servers=[], output_topic="ai-factory.smoke.v1")
            args = runtime.docker_args(actor, delivery=delivery)
            self.assertIn(f"{auth}:/home/builder/.config/goose:ro", args)
            self.assertIn(f"{raw_key}:/run/auth/openai-compatible-credential:ro", args)
            self.assertNotIn("DEVIN_MODEL=swe-2-1-medium", args)
            self.assertNotIn("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", " ".join(args))
            self.assertIn("--user", args)
            self.assertIn(f"/home/builder/.config:rw,exec,nosuid,size=32m,uid={os.getuid()},gid={os.getgid()}", args)


if __name__ == "__main__":
    unittest.main()


class RuntimeDurabilityTest(unittest.TestCase):
    def test_post_capture_teardown_sigkill_does_not_invalidate_session(self):
        """ACP completion remains logically successful when teardown kills the process."""
        import asyncio
        import tempfile
        from contextlib import asynccontextmanager
        from pathlib import Path

        class Response:
            stop_reason = "end_turn"
            usage = {"inputTokens": 11, "outputTokens": 7}

        class Session:
            session_id = "session-test"

        class Initialized:
            protocol_version = 1

        class Connection:
            async def initialize(self, **_kwargs):
                return Initialized()

            async def new_session(self, **_kwargs):
                return Session()

            async def prompt(self, **_kwargs):
                return Response()

        class Process:
            returncode = -9
            stderr = None

        @asynccontextmanager
        async def fake_spawn(*_args, **_kwargs):
            yield Connection(), Process()

        actor = load_actor_catalog().actors[0]
        event = {"id": "12345678-1234-1234-1234-123456789abc", "data": {}}
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AcpDockerRuntime(job_log_root=tmp, bootstrap_servers=[], output_topic="ai-factory.smoke.v1")
            import socket
            import _socket

            # The offline runner hard-disables even local socketpairs, while
            # asyncio requires one for its internal self-pipe. Restoring the
            # interpreter primitive here permits no network access: it is a
            # process-local asynchronous wakeup primitive only.
            with patch("socket.socketpair", _socket.socketpair), patch("acp.spawn_agent_process", fake_spawn):
                result = runtime.run_job(actor, event, attempt=1, job_id="durability-test")
            self.assertEqual(result.outcome, "exited")
            self.assertEqual(result.exit_code, -9)
            self.assertTrue(result.session_completed)
            final = json.loads((Path(tmp) / "durability-test.json").read_text())
            checkpoint = json.loads((Path(tmp) / "durability-test.checkpoint.json").read_text())
            self.assertTrue(final["teardown_death_after_completion"])
            self.assertEqual(final["protocol_result"]["stop_reason"], "end_turn")
            self.assertEqual(final["usage_accounting"]["token_measurement"]["input_tokens"], 11)
            self.assertEqual(checkpoint["lifecycle_stage"], "host-runtime-finalized")
            self.assertEqual(checkpoint["protocol_result"]["usage"], {"inputTokens": 11, "outputTokens": 7})

    def test_usage_checkpoint_extraction_skips_checkpoint_only_when_final_exists(self):
        import json as _json
        import tempfile
        from pathlib import Path
        from scripts.economics.extract_usage_evidence import scan_roots

        base = {
            "job_id": "job-partial",
            "triggering_event_id": "12345678-1234-1234-1234-123456789abc",
            "actor_identity": "urn:ai-factory:actor:builder.test",
            "protocol_exchanges": [],
            "session_updates": [
                {"session_id": "s", "update": {"sessionUpdate": "usage_update", "usage": {"inputTokens": 3, "outputTokens": 2}}}
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "job-partial.checkpoint.json").write_text(_json.dumps(base), encoding="utf-8")
            measured, _raw, _skipped = scan_roots([root])
            self.assertEqual(len(measured), 1)
            self.assertEqual(measured[0]["artifact_kind"], "incremental-checkpoint")
            (root / "job-partial.json").write_text(_json.dumps(base), encoding="utf-8")
            measured, _raw, _skipped = scan_roots([root])
            self.assertEqual(len(measured), 1)
            self.assertNotIn("artifact_kind", measured[0])
