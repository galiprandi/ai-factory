"""Offline tests for ACP-native usage accounting extraction."""

from __future__ import annotations

import unittest

from ai_factory_runtime.usage import (
    build_usage_accounting,
    extract_prompt_response_usage,
)


class UsageAccountingTest(unittest.TestCase):
    def test_prompt_usage_and_native_cost_are_preserved_without_estimation(self):
        prompt_usage = {
            "totalTokens": 39377,
            "inputTokens": 38576,
            "outputTokens": 801,
            "cachedReadTokens": 38176,
        }
        session_updates = [
            {
                "session_id": "s",
                "update": {
                    "sessionUpdate": "usage_update",
                    "used": 12005,
                    "size": 262144,
                    "cost": {"amount": 0.0123, "currency": "USD"},
                },
            },
            {"session_id": "s", "update": {"sessionUpdate": "agent_message_chunk"}},
        ]

        accounting = build_usage_accounting(prompt_usage, session_updates)

        self.assertEqual(accounting["token_measurement"]["basis"], "prompt_response_usage")
        self.assertEqual(accounting["token_measurement"]["total_tokens"], 39377)
        self.assertEqual(accounting["usage_update_count"], 1)
        self.assertEqual(accounting["final_native_cost_report"]["amount"], 0.0123)
        self.assertEqual(accounting["final_native_cost_report"]["currency"], "USD")
        self.assertEqual(
            accounting["usage_updates"][0]["update"]["used"],
            12005,
            "raw context-occupancy updates are preserved but not substituted for turn usage",
        )

    def test_missing_prompt_usage_is_coverage_limitation_not_estimate(self):
        accounting = build_usage_accounting(
            None,
            [
                {
                    "session_id": "s",
                    "update": {"sessionUpdate": "usage_update", "used": 10, "size": 100},
                }
            ],
        )

        self.assertEqual(accounting["token_measurement"]["basis"], "unavailable")
        self.assertIsNone(accounting["token_measurement"]["total_tokens"])
        self.assertIn("did not populate", accounting["token_measurement"]["coverage_limitation"])

    def test_historical_prompt_response_usage_can_be_recovered_from_raw_exchange(self):
        usage = {"totalTokens": 7, "inputTokens": 5, "outputTokens": 2}
        exchanges = [
            {"message": {"jsonrpc": "2.0", "id": 1, "result": {"stopReason": "end_turn", "usage": usage}}}
        ]

        self.assertEqual(extract_prompt_response_usage(exchanges), usage)
        self.assertIsNone(extract_prompt_response_usage([{"message": {"result": {}}}]))


if __name__ == "__main__":
    unittest.main()
