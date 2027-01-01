"""Offline no-network tests for the model-capacity probe preflight.

Incident fix (builder chain 1c613320, 2027-01-01): a free-tier model that was
not actually serving burned the bounded automated retry budget with clean
exit-0 attempts delivering nothing. These tests prove mechanically, without
any network or Docker access, that:

- a successful probe lets dispatch proceed;
- a probe failure holds the job WITHOUT consuming the bounded attempt budget;
- the hold backoff progresses 60 -> 300 -> 900 seconds;
- after the third failed probe cycle the dispatcher escalates exactly once
  with the distinct ``model probe failed`` reason;
- the probe is skipped entirely for actors without a provider mount (echo
  fixture);
- broken probe bodies (empty content, zero usage) are probe failures;
- the credential is never embedded in probe evidence.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from ai_factory_events import construct_event
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.dispatcher import INTERVENTION_REQUESTED, PROBE_BACKOFF_SECONDS
from ai_factory_runtime.model_probe import (
    PROBE_ESCALATION_REASON,
    actor_probe_config,
    probe_model_capacity,
)
from ai_factory_runtime.runtime import AcpDockerRuntime
from ai_factory_runtime.store import DispatcherStore
from tests.test_dispatcher import fixed_uuid, trigger_event


def materialize_provider(root: Path, *, model: str = "or-free-strong") -> Path:
    """Write the deployment-materialized provider layout into a temp root."""

    config = root / "config"
    custom = config / "custom_providers"
    auth = root / "auth"
    custom.mkdir(parents=True)
    auth.mkdir(parents=True)
    (auth / "openai-compatible-credential").write_text("offline-probe-double-token\n", encoding="utf-8")
    (config / "config.yaml").write_text(
        "active_provider: operator_openai_compatible\n"
        "providers:\n"
        "  operator_openai_compatible:\n"
        "    enabled: true\n"
        f"    model: {model}\n"
        "    configured: true\n",
        encoding="utf-8",
    )
    (custom / "operator_openai_compatible.json").write_text(
        json.dumps(
            {
                "name": "operator_openai_compatible",
                "engine": "openai",
                "base_url": "https://provider.invalid/v1",
                "models": [{"name": model, "context_limit": 200000}],
                "requires_auth": True,
            }
        ),
        encoding="utf-8",
    )
    return root


def goose_actor_with_mounts(tmp: str):
    """A goose catalog actor whose mount host paths point at temp material."""

    import dataclasses

    catalog = load_actor_catalog()
    actor = next(a for a in catalog.actors if a.runtime.image.startswith("ai-factory-goose-acp:"))
    root = materialize_provider(Path(tmp) / "material")
    mounts = tuple(
        dataclasses.replace(
            mount,
            host_path=mount.host_path.replace("~/.ai-factory/goose-openai-compatible", str(root)),
        )
        for mount in actor.runtime.auth_mounts
    )
    return dataclasses.replace(actor, runtime=dataclasses.replace(actor.runtime, auth_mounts=mounts))


def ok_response() -> bytes:
    return json.dumps(
        {
            "choices": [{"message": {"role": "assistant", "content": "p"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
        }
    ).encode("utf-8")


class FakeHTTPResponse:
    def __init__(self, payload: bytes, status: int = 200):
        self.status = status
        self._payload = payload

    def read(self, _limit: int = -1) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class ProbeUnitTest(unittest.TestCase):
    def test_probe_success_reports_model_and_usage_without_credential(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            actor = goose_actor_with_mounts(tmp)
            with patch(
                "ai_factory_runtime.model_probe.urllib.request.urlopen",
                return_value=FakeHTTPResponse(ok_response()),
            ):
                evidence = probe_model_capacity(actor)
            self.assertTrue(evidence["ok"])
            self.assertFalse(evidence["skipped"])
            self.assertEqual(evidence["model"], "or-free-strong")
            self.assertEqual(evidence["usage"]["total_tokens"], 4)
            serialized = json.dumps(evidence)
            self.assertNotIn("offline-probe-double-token", serialized)
            self.assertNotIn("provider.invalid", serialized)

    def test_probe_one_token_request_body(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            actor = goose_actor_with_mounts(tmp)
            captured = {}

            def capture(request, timeout=None):
                captured["body"] = json.loads(request.data.decode("utf-8"))
                captured["auth"] = request.headers.get("Authorization")
                captured["timeout"] = timeout
                return FakeHTTPResponse(ok_response())

            with patch("ai_factory_runtime.model_probe.urllib.request.urlopen", side_effect=capture):
                self.assertTrue(probe_model_capacity(actor)["ok"])
            self.assertEqual(captured["body"]["max_tokens"], 1)
            self.assertEqual(captured["body"]["model"], "or-free-strong")
            self.assertEqual(captured["auth"], "Bearer offline-probe-double-token")
            self.assertIsNotNone(captured["timeout"])

    def test_transport_failure_is_probe_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            actor = goose_actor_with_mounts(tmp)
            with patch(
                "ai_factory_runtime.model_probe.urllib.request.urlopen",
                side_effect=urllib.error.URLError("connection refused"),
            ):
                evidence = probe_model_capacity(actor)
            self.assertFalse(evidence["ok"])
            self.assertIn("transport failure", evidence["error"])

    def test_non_2xx_response_is_probe_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            actor = goose_actor_with_mounts(tmp)
            error = urllib.error.HTTPError("https://x", 429, "rate limited", {}, None)
            with patch("ai_factory_runtime.model_probe.urllib.request.urlopen", side_effect=error):
                evidence = probe_model_capacity(actor)
            self.assertFalse(evidence["ok"])
            self.assertIn("429", evidence["error"])

    def test_zero_usage_body_is_probe_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            actor = goose_actor_with_mounts(tmp)
            payload = json.dumps(
                {"choices": [{"message": {"content": ""}}], "usage": {"total_tokens": 0, "completion_tokens": 0}}
            ).encode("utf-8")
            with patch("ai_factory_runtime.model_probe.urllib.request.urlopen", return_value=FakeHTTPResponse(payload)):
                evidence = probe_model_capacity(actor)
            self.assertFalse(evidence["ok"])
            self.assertIn("zero or absent usage", evidence["error"])

    def test_missing_provider_material_is_probe_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            actor = goose_actor_with_mounts(tmp)
            # Remove the materialized config: deployment never ran.
            for path in sorted(Path(tmp).rglob("*"), reverse=True):
                if path.is_file():
                    path.unlink()
            evidence = probe_model_capacity(actor)
            self.assertFalse(evidence["ok"])
            self.assertIn("not materialized", evidence["error"])

    def test_echo_fixture_actor_has_no_probe_config(self) -> None:
        catalog = load_actor_catalog()
        echo = next(a for a in catalog.actors if a.actor_identity_suffix == "fixture.echo")
        self.assertIsNone(actor_probe_config(echo))
        evidence = probe_model_capacity(echo)
        self.assertTrue(evidence["ok"])
        self.assertTrue(evidence["skipped"])


class ProbeRunJobTest(unittest.TestCase):
    """run_job behavior: probe failure fast-fails before any container launch."""

    def test_probe_failure_aborts_before_container_launch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            actor = goose_actor_with_mounts(tmp)
            runtime = AcpDockerRuntime(job_log_root=tmp, bootstrap_servers=[], output_topic="ai-factory.smoke.v1")
            docker_calls = []

            def fake_docker(cmd, **kwargs):
                docker_calls.append(cmd)
                from types import SimpleNamespace

                if cmd[:2] == ["docker", "image"]:
                    return SimpleNamespace(returncode=0, stdout="sha256:abc\n", stderr="")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with (
                patch("ai_factory_runtime.runtime.subprocess.run", side_effect=fake_docker),
                patch(
                    "ai_factory_runtime.runtime.probe_model_capacity",
                    return_value={"ok": False, "skipped": False, "error": "provider returned HTTP 503"},
                ),
            ):
                result = runtime.run_job(actor, {"id": fixed_uuid(3001), "data": {}}, attempt=1, job_id="probe-fail")
            self.assertEqual(result.outcome, "model-probe-failed")
            self.assertIn("model probe failed", result.error)
            final = json.loads((Path(tmp) / "probe-fail.json").read_text(encoding="utf-8"))
            self.assertEqual(final["outcome"], "model-probe-failed")
            self.assertEqual(final["model_probe"]["error"], "provider returned HTTP 503")
            self.assertEqual(final["protocol_message_count"], 0)
            # No docker run invocation ever happened: only the image inspection.
            self.assertFalse(any(cmd[:2] == ["docker", "run"] for cmd in docker_calls))

    def test_probe_success_records_evidence_in_job_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            actor = goose_actor_with_mounts(tmp)
            runtime = AcpDockerRuntime(job_log_root=tmp, bootstrap_servers=[], output_topic="ai-factory.smoke.v1")

            def fake_docker(cmd, **kwargs):
                from types import SimpleNamespace

                return SimpleNamespace(returncode=0, stdout="sha256:abc\n", stderr="")

            with (
                patch("ai_factory_runtime.runtime.subprocess.run", side_effect=fake_docker),
                patch(
                    "ai_factory_runtime.runtime.probe_model_capacity",
                    return_value={"ok": True, "skipped": False, "model": "or-free-strong", "usage": {"total_tokens": 4}},
                ),
                patch("ai_factory_runtime.runtime.asyncio.run", side_effect=RuntimeError("offline-acp-abort")),
            ):
                result = runtime.run_job(actor, {"id": fixed_uuid(3002), "data": {}}, attempt=1, job_id="probe-ok")
            # The probe passed; the run then failed inside the offline-aborted
            # ACP layer, proving dispatch proceeded past the probe gate.
            self.assertNotEqual(result.outcome, "model-probe-failed")
            final = json.loads((Path(tmp) / "probe-ok.json").read_text(encoding="utf-8"))
            self.assertTrue(final["model_probe"]["ok"])


class FakeRuntime:
    """Runtime double returning scripted outcomes, honoring probe-failure job logs."""

    def __init__(self, outcomes, log_root: Path):
        self.outcomes = list(outcomes)
        self.calls = []
        self.log_root = log_root

    def run_job(self, actor, triggering_event, *, attempt, progress_callback=None):
        self.calls.append((triggering_event["id"], attempt))
        outcome = self.outcomes.pop(0)
        job_id = f"fake-{len(self.calls)}"
        log_path = self.log_root / f"{job_id}.json"
        log_path.write_text(
            json.dumps({"job_id": job_id, "outcome": outcome, "model_probe": {"ok": False, "error": "provider returned HTTP 503"}}),
            encoding="utf-8",
        )
        return JobResult(
            job_id=job_id,
            outcome=outcome,
            exit_code=None,
            error="model probe failed: provider returned HTTP 503" if outcome == "model-probe-failed" else "fake failure",
            log_path=log_path,
            started_at=10.0,
            finished_at=11.0,
        )


class FakePublisher:
    def __init__(self):
        self.published = []

    def publish(self, event):
        self.published.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": 1})()


class ProbeDispatcherTest(unittest.TestCase):
    def make_dispatcher(self, tmp: str, runtime: FakeRuntime, now_value=100.0):
        store = DispatcherStore(Path(tmp) / "dedup.json")
        publisher = FakePublisher()
        output = io.StringIO()
        dispatcher = Dispatcher(
            DispatcherConfig(
                topic="ai-factory.smoke.v1",
                bootstrap_servers=("offline.invalid:9092",),
                backoff_seconds=(2.0, 4.0),
                state_path=Path(tmp) / "dedup.json",
            ),
            store=store,
            runtime=runtime,
            consumer=object(),
            publisher=publisher,
            replay_scanner=lambda: iter(()),
            now=lambda: now_value,
            output=output,
        )
        return dispatcher, publisher, output

    def test_probe_failure_holds_without_consuming_attempts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime(["model-probe-failed"], Path(tmp))
            dispatcher, publisher, _output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            self.assertEqual(dispatcher.process_one_due_job(), "probe-hold")
            record = dispatcher.store.records[trigger["id"]]
            # The bounded attempt budget was rolled back: probe wait time
            # never consumes it.
            self.assertEqual(record["attempts"], 0)
            self.assertEqual(record["model_probe_failures"], 1)
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(record["next_attempt_at"], 100.0 + PROBE_BACKOFF_SECONDS[0])
            self.assertFalse(any(event["type"] == INTERVENTION_REQUESTED for event in publisher.published))

    def test_probe_hold_visible_in_dispatcher_state_and_heartbeat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime(["model-probe-failed"], Path(tmp))
            dispatcher, _publisher, _output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            dispatcher.process_one_due_job()
            record = dispatcher.store.records[trigger["id"]]
            # Dispatcher state: the hold is durably visible.
            self.assertEqual(record["status"], "scheduled")
            self.assertIn("model probe failed", record["last_failure"])
            # Heartbeat payload: the hold must not look like healthy idleness.
            snapshot = dispatcher.heartbeat.snapshot()
            self.assertIsNotNone(snapshot["probe_hold"])
            self.assertEqual(snapshot["probe_hold"]["triggering_event_id"], trigger["id"])
            self.assertEqual(snapshot["probe_hold"]["model_probe_failures"], 1)
            self.assertEqual(snapshot["probe_hold"]["next_probe_at_unix"], 100.0 + PROBE_BACKOFF_SECONDS[0])
            # The snapshot stays valid against the liveness contract schema.
            from jsonschema import Draft202012Validator

            schema = json.loads(
                Path("contracts/events/schemas/payloads/liveness.heartbeat.v1.schema.json").read_text(encoding="utf-8")
            )
            self.assertEqual(list(Draft202012Validator(schema).iter_errors(snapshot)), [])

    def test_probe_hold_cleared_when_actor_launch_resumes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime(["model-probe-failed", "exit-error"], Path(tmp))
            dispatcher, _publisher, _output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            dispatcher.process_one_due_job()
            self.assertIsNotNone(dispatcher.heartbeat.snapshot()["probe_hold"])
            record = dispatcher.store.records[trigger["id"]]
            record["next_attempt_at"] = 100.0
            dispatcher.process_one_due_job()
            self.assertIsNone(dispatcher.heartbeat.snapshot()["probe_hold"])

    def test_probe_backoff_progression(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime(["model-probe-failed", "model-probe-failed"], Path(tmp))
            dispatcher, _publisher, output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            dispatcher.process_one_due_job()
            record = dispatcher.store.records[trigger["id"]]
            record["next_attempt_at"] = 100.0
            dispatcher.process_one_due_job()
            self.assertEqual(record["model_probe_failures"], 2)
            self.assertEqual(record["next_attempt_at"], 100.0 + PROBE_BACKOFF_SECONDS[1])
            self.assertEqual(record["attempts"], 0)
            holds = [json.loads(line) for line in output.getvalue().splitlines() if '"event": "model-probe-hold"' in line]
            self.assertEqual(len(holds), 2)
            self.assertEqual(holds[0]["next_probe_in_seconds"], 60.0)
            self.assertEqual(holds[1]["next_probe_in_seconds"], 300.0)

    def test_escalation_after_probe_exhaustion_with_distinct_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime(["model-probe-failed"] * 3, Path(tmp))
            dispatcher, publisher, output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            dispatcher.process_one_due_job()
            record = dispatcher.store.records[trigger["id"]]
            record["next_attempt_at"] = 100.0
            dispatcher.process_one_due_job()
            record["next_attempt_at"] = 100.0
            self.assertEqual(dispatcher.process_one_due_job(), "escalated")
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["status"], "escalated")
            self.assertEqual(record["attempts"], 0)
            self.assertEqual(record["model_probe_failures"], 3)
            interventions = [event for event in publisher.published if event["type"] == INTERVENTION_REQUESTED]
            self.assertEqual(len(interventions), 1)
            self.assertEqual(interventions[0]["data"]["summary"], PROBE_ESCALATION_REASON)
            self.assertEqual(record["intervention_request_id"], interventions[0]["id"])

    def test_probe_success_then_normal_dispatch_consumes_attempts(self) -> None:
        """After a probe hold, a passing probe lets the actor run and the
        ordinary attempt accounting resumes exactly as before."""
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime(["model-probe-failed", "exit-error"], Path(tmp))
            dispatcher, _publisher, _output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            self.assertEqual(dispatcher.process_one_due_job(), "probe-hold")
            record = dispatcher.store.records[trigger["id"]]
            record["next_attempt_at"] = 100.0
            # Second dispatch: the probe passed inside the (fake) runtime and
            # the actor ran, failing in the ordinary way — the normal retry
            # machinery, not probe policy, now applies.
            self.assertEqual(dispatcher.process_one_due_job(), "retry-scheduled")
            self.assertEqual(record["attempts"], 1)
            self.assertEqual(record["next_attempt_at"], 102.0)

    def test_probe_skipped_actor_dispatches_without_probe_state(self) -> None:
        """Echo-fixture-shaped dispatches carry no probe accounting at all:
        the probe never runs for actors without a provider mount."""
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime(["exit-error"], Path(tmp))
            dispatcher, _publisher, output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            self.assertEqual(dispatcher.process_one_due_job(), "retry-scheduled")
            record = dispatcher.store.records[trigger["id"]]
            self.assertNotIn("model_probe_failures", record)
            self.assertFalse(
                any('"event": "model-probe-hold"' in line for line in output.getvalue().splitlines())
            )


if __name__ == "__main__":
    unittest.main()
