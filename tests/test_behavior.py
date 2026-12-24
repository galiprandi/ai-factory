"""Tests for the MP-23 behavioral distiller."""

from __future__ import annotations

import unittest

from ai_factory_runtime.behavior import DECISION_QUESTIONS, distill_job, distill_session_updates


def _update(utype: str, **fields):
    update = {"sessionUpdate": utype}
    update.update(fields)
    return {"session_id": "s", "update": update}


def _tool_call(kind="execute", title="Ran x", raw_input=None, tool_id="call-1"):
    return _update("tool_call", kind=kind, title=title, rawInput=raw_input or {}, toolCallId=tool_id)


class DistillSessionUpdatesTest(unittest.TestCase):
    def test_counts_update_types(self):
        updates = [
            _update("agent_thought_chunk", content={"text": "thinking about the diff"}),
            _update("agent_message_chunk", content={"text": "answer"}),
            _tool_call(),
            _update("tool_call_update", status="completed", toolCallId="call-1"),
        ]
        result = distill_session_updates(updates)
        self.assertEqual(result["update_type_counts"]["agent_thought_chunk"], 1)
        self.assertEqual(result["thinking"]["thought_chunk_chars"], len("thinking about the diff"))
        self.assertEqual(result["thinking"]["message_chunk_chars"], len("answer"))
        self.assertEqual(result["iteration"]["tool_call_count"], 1)
        self.assertEqual(result["iteration"]["tool_call_status_counts"], {"completed": 1})

    def test_no_raw_text_in_output(self):
        secretish = "the reason is sk-abcdefgh12345678abcdefgh super secret reasoning"
        updates = [
            _update("agent_thought_chunk", content={"text": secretish}),
            _tool_call(raw_input={"command": "cat /work/diff.patch && echo hello world this is a long command"}),
        ]
        result = distill_session_updates(updates)
        import json

        serialized = json.dumps(result)
        self.assertNotIn("secret reasoning", serialized)
        self.assertNotIn("echo hello world", serialized)
        self.assertNotIn("cat /work/diff.patch", serialized)

    def test_exec_verb_extracted_not_command(self):
        updates = [_tool_call(raw_input={"command": "git -C /work status"})]
        result = distill_session_updates(updates)
        self.assertEqual(result["tool_inventory"]["exec_verbs"], {"git": 1})

    def test_repetition_measurement(self):
        updates = [
            _tool_call(raw_input={"command": "ls /work"}, tool_id="c1"),
            _tool_call(raw_input={"command": "ls /work"}, tool_id="c2"),
            _tool_call(raw_input={"command": "ls /work"}, tool_id="c3"),
            _tool_call(raw_input={"command": "pwd"}, tool_id="c4"),
        ]
        result = distill_session_updates(updates)
        self.assertEqual(result["iteration"]["repeated_tool_signature_max_run"], 3)
        self.assertEqual(result["iteration"]["distinct_tool_signatures"], 2)
        self.assertEqual(result["iteration"]["repeated_tool_signature_occurrences"], 2)

    def test_verification_signals(self):
        updates = [
            _tool_call(kind="read", raw_input={"path": "/work/diff.patch"}),
            _tool_call(raw_input={"command": "cd /work/repo && ./validate.sh"}, tool_id="c2"),
        ]
        result = distill_session_updates(updates)
        self.assertTrue(result["verification"]["diff_read_observed"])
        self.assertTrue(result["verification"]["validation_exec_observed"])

    def test_no_false_positive_validation_on_latest(self):
        updates = [_tool_call(raw_input={"command": "echo show the latest log entries"})]
        result = distill_session_updates(updates)
        self.assertFalse(result["verification"]["validation_exec_observed"])

    def test_secret_shaped_title_redacted(self):
        updates = [_tool_call(title="token=ghp_abcdefghijklmnopqrstuvwxyz123456", raw_input={})]
        result = distill_session_updates(updates)
        import json

        self.assertNotIn("ghp_abcdefgh", json.dumps(result))


class DistillJobTest(unittest.TestCase):
    def _record(self, updates):
        return {
            "job_id": "job-1",
            "actor_identity": "urn:ai-factory:actor:builder.devin",
            "attempt": 1,
            "triggering_event_id": "evt-1",
            "outcome": "exited",
            "exit_code": 0,
            "duration_seconds": 10.0,
            "session_updates": updates,
            "permission_requests": [
                {"option_id": "allow_once", "session_id": "s"},
                {"option_id": "deny_once", "session_id": "s"},
            ],
        }

    def test_job_facts_shape(self):
        record = self._record([_tool_call(raw_input={"command": "ls"})])
        fact = distill_job(record, source_sha256="abc")
        self.assertEqual(fact["harness"], "devin")
        self.assertEqual(fact["permissions"]["request_count"], 2)
        self.assertEqual(fact["permissions"]["denied_count"], 1)
        self.assertEqual(fact["source_sha256"], "abc")
        self.assertTrue(fact["coverage"]["session_updates_present"])

    def test_deterministic(self):
        record = self._record(
            [
                _update("agent_thought_chunk", content={"text": "xyz"}),
                _tool_call(raw_input={"command": "make test"}),
            ]
        )
        import json

        first = json.dumps(distill_job(record), sort_keys=True)
        second = json.dumps(distill_job(record), sort_keys=True)
        self.assertEqual(first, second)

    def test_empty_updates_safe(self):
        fact = distill_job(self._record([]))
        self.assertEqual(fact["iteration"]["tool_call_count"], 0)
        self.assertIsNone(fact["errors"]["error_rate"])

    def test_decision_questions_traceable(self):
        # Schema-to-decision-question traceability is part of the pitch contract.
        self.assertGreaterEqual(len(DECISION_QUESTIONS), 4)
        for key, value in DECISION_QUESTIONS.items():
            self.assertIn("question", value)
            self.assertIn("fields", value)
            self.assertTrue(value["fields"])


if __name__ == "__main__":
    unittest.main()
