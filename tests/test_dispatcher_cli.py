"""Offline tests for dispatcher CLI broker-configuration consistency."""

from __future__ import annotations

import io
import os
import signal
import sys
import unittest
from pathlib import Path
from unittest import mock

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts" / "events"))

import dispatcher_cli  # noqa: E402
from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV  # noqa: E402


class DispatcherCliTest(unittest.TestCase):
    def test_explicit_bootstrap_servers_pin_publisher_environment(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_SERVERS_ENV: "env-broker:9092"}):
            servers = dispatcher_cli.bootstrap_servers("first:9092, second:9092")
            self.assertEqual(servers, ("first:9092", "second:9092"))
            self.assertEqual(os.environ[BOOTSTRAP_SERVERS_ENV], "first:9092,second:9092")


class _FakeHeartbeat:
    def __init__(self) -> None:
        self._active_job_id = None

    @property
    def active_job_id(self):
        return self._active_job_id


class _FakeDispatcher:
    """Minimal dispatcher double emulating the run_forever loop boundary."""

    def __init__(self) -> None:
        self.heartbeat = _FakeHeartbeat()
        self.log_events: list[dict] = []
        self.poll_count = 0
        self.launched_jobs: list[str] = []
        self.closed = False
        self.run_job_durations: list[str] = []

    def log(self, event: str, **fields):
        self.log_events.append({"event": event, **fields})

    def close(self) -> None:
        self.closed = True

    # The CLI drains through run_forever(stop=...), so the double mirrors the
    # real loop ordering: heartbeat, poll, due-job execution, stop-check at top.
    def run_forever(self, *, stop=None) -> None:
        should_stop = stop or (lambda: False)
        while not should_stop():
            self._poll_once()
            if should_stop():
                break
            self._process_one_due_job()

    def _poll_once(self) -> None:
        self.poll_count += 1

    def _process_one_due_job(self) -> None:
        # Overridden per-test to simulate idle or busy dispatchers.
        return None


def _sigterm(controller: dispatcher_cli._DrainController) -> None:
    """Deliver a SIGTERM through the controller's real handler."""
    controller._on_sigterm(signal.SIGTERM, None)


class DrainControllerTest(unittest.TestCase):
    def _make_controller(self) -> tuple[dispatcher_cli._DrainController, _FakeDispatcher]:
        dispatcher = _FakeDispatcher()
        return dispatcher_cli._DrainController(dispatcher), dispatcher

    def test_sigterm_while_idle_stops_loop_cleanly(self):
        controller, dispatcher = self._make_controller()
        # A due job exists but the dispatcher is idle when SIGTERM lands: the
        # drain must prevent the launch even though the signal arrives
        # mid-iteration, after the poll for this cycle already happened.
        due_jobs = ["job-never-launched"]

        def execute_job() -> None:
            if due_jobs:
                dispatcher.launched_jobs.append(due_jobs.pop(0))

        dispatcher._process_one_due_job = execute_job

        original_poll = dispatcher._poll_once
        polls = {"count": 0}

        def poll_then_sigterm() -> None:
            original_poll()
            polls["count"] += 1
            if polls["count"] == 1:
                _sigterm(controller)

        dispatcher._poll_once = poll_then_sigterm
        dispatcher.run_forever(stop=controller.stop)

        self.assertTrue(controller.draining)
        self.assertEqual(dispatcher.poll_count, 1, "no poll must happen after drain starts")
        self.assertEqual(dispatcher.launched_jobs, [])
        self.assertEqual(due_jobs, ["job-never-launched"], "drain must suppress the pending due job")
        drain_events = [e for e in dispatcher.log_events if e["event"] == "drain-started"]
        self.assertEqual(len(drain_events), 1)
        self.assertFalse(drain_events[0]["job_active"])

    def test_sigterm_mid_job_lets_job_finish_and_skips_further_work(self):
        controller, dispatcher = self._make_controller()
        state = {"pending_jobs": ["job-1", "job-2"]}

        def execute_job() -> None:
            if not state["pending_jobs"]:
                return
            job = state["pending_jobs"].pop(0)
            dispatcher.heartbeat._active_job_id = job
            # SIGTERM arrives in the middle of job execution.
            _sigterm(controller)
            # The running job finishes its natural boundary despite the drain.
            dispatcher.run_job_durations.append(job)
            dispatcher.launched_jobs.append(job)
            dispatcher.heartbeat._active_job_id = None

        dispatcher._process_one_due_job = execute_job
        dispatcher.run_forever(stop=controller.stop)

        # The active job completed; the second due job never launched.
        self.assertEqual(dispatcher.launched_jobs, ["job-1"])
        self.assertEqual(state["pending_jobs"], ["job-2"])
        self.assertEqual(dispatcher.poll_count, 1, "no polling after drain starts")

        started = [e for e in dispatcher.log_events if e["event"] == "drain-started"]
        self.assertEqual(len(started), 1)
        self.assertTrue(started[0]["job_active"])
        self.assertEqual(started[0]["active_job_id"], "job-1")

    def test_second_sigterm_forces_immediate_termination(self):
        controller, dispatcher = self._make_controller()
        _sigterm(controller)
        self.assertTrue(controller.draining)
        with mock.patch.object(os, "kill") as kill, mock.patch.object(signal, "signal") as sig:
            controller._on_sigterm(signal.SIGTERM, None)
            # Default disposition restored, then SIGTERM re-raised against self.
            sig.assert_called_with(signal.SIGTERM, signal.SIG_DFL)
            kill.assert_called_once_with(os.getpid(), signal.SIGTERM)
        self.assertTrue(controller._forced)

    def test_main_exits_zero_and_logs_drain_completed(self):
        dispatcher = _FakeDispatcher()
        controllers: list[dispatcher_cli._DrainController] = []

        real_controller = dispatcher_cli._DrainController

        def tracking_controller(d):
            instance = real_controller(d)
            controllers.append(instance)
            return instance

        def execute_job() -> None:
            if dispatcher.launched_jobs:
                return
            dispatcher.heartbeat._active_job_id = "job-1"
            # Operator SIGTERM lands mid-job through the installed handler.
            controllers[0]._on_sigterm(signal.SIGTERM, None)
            dispatcher.launched_jobs.append("job-1")
            dispatcher.heartbeat._active_job_id = None

        dispatcher._process_one_due_job = execute_job

        with mock.patch.object(dispatcher_cli, "make_dispatcher", return_value=dispatcher), mock.patch.object(
            dispatcher_cli, "_DrainController", side_effect=tracking_controller
        ), mock.patch.object(signal, "signal"):
            exit_code = dispatcher_cli.main(["run"])

        self.assertEqual(exit_code, 0)
        self.assertTrue(dispatcher.closed)
        completed = [e for e in dispatcher.log_events if e["event"] == "drain-completed"]
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["exit_code"], 0)

    def test_sigint_still_raises_keyboardinterrupt(self):
        dispatcher = _FakeDispatcher()

        def interrupt() -> None:
            raise KeyboardInterrupt

        dispatcher.run_forever = lambda **kwargs: interrupt()
        with mock.patch.object(dispatcher_cli, "make_dispatcher", return_value=dispatcher), mock.patch.object(
            signal, "signal"
        ):
            stderr = io.StringIO()
            with mock.patch.object(sys, "stderr", stderr):
                exit_code = dispatcher_cli.main(["run"])
        self.assertEqual(exit_code, 130)
        self.assertIn("interrupted", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
