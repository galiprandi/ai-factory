"""Offline tests for dispatcher CLI broker-configuration consistency."""

from __future__ import annotations

import os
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


if __name__ == "__main__":
    unittest.main()
