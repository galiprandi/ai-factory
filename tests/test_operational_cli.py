"""Offline tests proving the MP-24 CLI is a thin two-mode SDK client."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts" / "events"))

import operational_cli  # noqa: E402


class OperationalCliTest(unittest.TestCase):
    def test_help_exposes_exactly_live_and_range_modes(self):
        stdout = io.StringIO()
        try:
            with redirect_stdout(stdout):
                operational_cli.main(["--help"])
        except SystemExit:
            pass
        help_text = stdout.getvalue()
        self.assertIn("live", help_text)
        self.assertIn("range", help_text)
        self.assertNotIn("rebuild", help_text)
        self.assertNotIn("query", help_text)

    def test_live_updates_projection_then_renders_sdk_result_without_event_payloads(self):
        sdk_result = {
            "chain_count": 1,
            "actors": {"actors": []},
            "chains": {"c": {"correlation_id": "c", "state": "in-flight", "events": [{"data": {"hidden": True}}]}},
            "visibility_note": "note",
        }
        stdout = io.StringIO()
        with mock.patch.object(operational_cli, "update_projection") as update, \
             mock.patch.object(operational_cli, "in_flight", return_value=sdk_result) as live, \
             redirect_stdout(stdout):
            code = operational_cli.main(["--database", "/tmp/x.sqlite", "live"])
        self.assertEqual(code, 0)
        update.assert_called_once()
        live.assert_called_once_with("/tmp/x.sqlite")
        rendered = json.loads(stdout.getvalue())
        self.assertEqual(rendered["mode"], "live")
        self.assertNotIn("events", rendered["chains"]["c"])

    def test_range_passes_dates_to_sdk_and_chain_drilldown_returns_full_events(self):
        chain = {"correlation_id": "c", "events": [{"data": {"acp_session_metadata": {"x": 1}}}]}
        stdout = io.StringIO()
        with mock.patch.object(operational_cli, "update_projection"), \
             mock.patch.object(operational_cli, "query_range", return_value={"visibility_note": "note"}) as query, \
             mock.patch.object(operational_cli, "get_chain", return_value=chain) as drill, \
             redirect_stdout(stdout):
            code = operational_cli.main([
                "--database", "db.sqlite", "range",
                "--start", "2026-01-01T00:00:00Z",
                "--end", "2026-01-31T00:00:00Z",
                "--chain", "c",
            ])
        self.assertEqual(code, 0)
        query.assert_called_once_with("db.sqlite", start="2026-01-01T00:00:00Z", end="2026-01-31T00:00:00Z")
        drill.assert_called_once_with("db.sqlite", "c")
        rendered = json.loads(stdout.getvalue())
        self.assertEqual(rendered["chain"]["events"][0]["data"]["acp_session_metadata"], {"x": 1})


if __name__ == "__main__":
    unittest.main()
