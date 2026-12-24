"""Tests for MP-24 raw ACP protocol metadata capture boundaries."""

from __future__ import annotations

import copy
import unittest

from ai_factory_runtime.acp_metadata import RawAcpSessionMetadataCapture


class RawAcpMetadataCaptureTest(unittest.TestCase):
    def test_protocol_result_metadata_is_verbatim_deep_copy(self):
        capture = RawAcpSessionMetadataCapture()
        initialize_result = {
            "protocolVersion": 1,
            "agentCapabilities": {"loadSession": False, "nested": {"x": [1, 2]}},
            "futureExtension": {"unknown": True},
        }
        new_result = {"sessionId": "session-1", "modes": {"available": [{"id": "default"}]}}
        prompt_result = {
            "stopReason": "end_turn",
            "usage": {"inputTokens": 10, "outputTokens": 4, "rawDialectSpecific": {"cost": 0.1}},
        }
        capture.observe("outgoing", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        capture.observe("incoming", {"jsonrpc": "2.0", "id": 1, "result": initialize_result})
        capture.observe("outgoing", {"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {}})
        capture.observe("incoming", {"jsonrpc": "2.0", "id": 2, "result": new_result})
        capture.observe("outgoing", {"jsonrpc": "2.0", "id": 3, "method": "session/prompt", "params": {}})
        capture.observe("incoming", {"jsonrpc": "2.0", "id": 3, "result": prompt_result})

        metadata = capture.metadata()
        self.assertEqual(metadata["initialize"], initialize_result)
        self.assertEqual(metadata["session/new"], new_result)
        self.assertEqual(metadata["session/prompt"], prompt_result)
        self.assertIsNot(metadata["session/prompt"], prompt_result)

        # Mutation of the original wire object cannot mutate captured metadata.
        prompt_result["usage"]["inputTokens"] = 999
        self.assertEqual(metadata["session/prompt"]["usage"]["inputTokens"], 10)

    def test_unknown_metadata_update_passes_while_content_stream_is_excluded(self):
        capture = RawAcpSessionMetadataCapture()
        metadata_update = {
            "sessionId": "s",
            "update": {"sessionUpdate": "future_protocol_metadata", "anything": {"verbatim": [1]}},
        }
        content_update = {
            "sessionId": "s",
            "update": {"sessionUpdate": "agent_message_chunk", "content": {"text": "secret transcript"}},
        }
        capture.observe("incoming", {"jsonrpc": "2.0", "method": "session/update", "params": metadata_update})
        capture.observe("incoming", {"jsonrpc": "2.0", "method": "session/update", "params": content_update})
        metadata = capture.metadata()
        self.assertEqual(metadata, {"session/update": [metadata_update]})
        encoded = repr(metadata)
        self.assertNotIn("secret transcript", encoded)
        self.assertIn("future_protocol_metadata", encoded)

    def test_absent_metadata_stays_absent(self):
        self.assertIsNone(RawAcpSessionMetadataCapture().metadata())


if __name__ == "__main__":
    unittest.main()
