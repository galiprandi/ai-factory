"""Offline tests for the MP-14 deterministic routing block parser."""

from __future__ import annotations

import unittest

from ai_factory_runtime.routing import RoutingBlockError, parse_routing_block

VALID = """---
target_repository: galiprandi/sudoku
base_branch: main
---

# Pitch body
"""


class RoutingBlockTest(unittest.TestCase):
    def test_valid_block_parses(self):
        config = parse_routing_block(VALID)
        self.assertEqual(config.target_repository, "galiprandi/sudoku")
        self.assertEqual(config.base_branch, "main")

    def test_missing_block_fails_closed(self):
        with self.assertRaises(RoutingBlockError):
            parse_routing_block("# just a pitch\nno block here\n")

    def test_empty_text_fails_closed(self):
        with self.assertRaises(RoutingBlockError):
            parse_routing_block("")

    def test_unclosed_fence_fails_closed(self):
        with self.assertRaisesRegex(RoutingBlockError, "never closed"):
            parse_routing_block("---\ntarget_repository: a/b\nbase_branch: main\n")

    def test_missing_required_key_fails_closed(self):
        with self.assertRaisesRegex(RoutingBlockError, "misses required"):
            parse_routing_block("---\ntarget_repository: a/b\n---\nbody\n")

    def test_unknown_key_fails_closed(self):
        with self.assertRaisesRegex(RoutingBlockError, "unknown keys"):
            parse_routing_block(
                "---\ntarget_repository: a/b\nbase_branch: main\nevil_key: x\n---\nbody\n"
            )

    def test_duplicate_key_fails_closed(self):
        with self.assertRaisesRegex(RoutingBlockError, "repeats key"):
            parse_routing_block(
                "---\ntarget_repository: a/b\ntarget_repository: c/d\nbase_branch: main\n---\n"
            )

    def test_malformed_line_fails_closed(self):
        with self.assertRaisesRegex(RoutingBlockError, "key: value"):
            parse_routing_block("---\nnot-a-key-value-line\n---\n")

    def test_invalid_repository_fails_closed(self):
        for bad in ("noslash", "a/b/c", "a//b", "a b/c", "https://github.com/a/b"):
            with self.assertRaises(RoutingBlockError, msg=bad):
                parse_routing_block(f"---\ntarget_repository: {bad}\nbase_branch: main\n---\n")

    def test_invalid_branch_fails_closed(self):
        for bad in ("", "with space", "a..b", "-weird\nline"):
            text = f"---\ntarget_repository: a/b\nbase_branch: {bad}\n---\n"
            with self.assertRaises(RoutingBlockError, msg=bad):
                parse_routing_block(text)

    def test_leading_whitespace_before_fence_fails_closed(self):
        # The block must be at the very start; never hunt for it in the body.
        with self.assertRaises(RoutingBlockError):
            parse_routing_block("\n---\ntarget_repository: a/b\nbase_branch: main\n---\n")

    def test_extra_body_content_is_ignored(self):
        config = parse_routing_block(VALID + "more text\nwith target_repository: evil/x inside\n")
        self.assertEqual(config.target_repository, "galiprandi/sudoku")


if __name__ == "__main__":
    unittest.main()
