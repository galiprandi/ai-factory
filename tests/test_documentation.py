#!/usr/bin/env python3
"""Offline mechanical documentation checks.

These tests make documentation drift fail automatically inside the offline
validation suite. They enforce, for present-tense documentation only:

1. Local relative Markdown links resolve to existing files or directories.
2. ``ai_factory.<domain>.<fact>.v<major>`` event type tokens referenced in
   present-tense docs exist in the machine-readable event-type registry.
3. Every ``operational: true`` registry event type is referenced at least
   once in ``contracts/events/README.md`` or ``docs/architecture.md``.
4. ``README.md`` stays at or below 150 lines.

Append-only historical directories (``.factory/journal/``,
``.factory/evidence/``, ``.factory/pitches/``, ``docs/milestones.md``) are
intentionally not checked: historical records legitimately reference
superseded files or past experiments.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent

README_LINE_BUDGET = 150

# Documents whose links and event-type tokens must be truthful right now.
LINK_CHECKED_FILES = [
    "README.md",
    "AGENTS.md",
    "ADR.md",
    "docs/architecture.md",
    "docs/operations.md",
    "contracts/events/README.md",
]

EVENT_TYPE_CHECKED_FILES = [
    "README.md",
    "docs/architecture.md",
    "docs/operations.md",
    "contracts/events/README.md",
]

OPERATIONAL_COVERAGE_FILES = [
    "contracts/events/README.md",
    "docs/architecture.md",
]

INLINE_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
EVENT_TYPE_RE = re.compile(
    r"ai_factory\.[a-z][a-z0-9_-]*\.[a-z][a-z0-9_-]*\.v[1-9][0-9]*"
)
EXTERNAL_OR_ANCHOR_PREFIXES = (
    "http://",
    "https://",
    "mailto:",
    "file://",
    "#",
)

def extract_local_link_targets(text: str) -> list[str]:
    """Extract local relative Markdown inline-link targets from text.

    Excludes external URLs (``http://``, ``https://``, ``mailto:``,
    ``file://``) and pure ``#anchor`` links. Strips any ``#anchor`` suffix
    from local targets.
    """
    targets: list[str] = []
    for raw in INLINE_LINK_RE.findall(text):
        if raw.startswith(EXTERNAL_OR_ANCHOR_PREFIXES):
            continue
        target = raw.split("#", 1)[0]
        if not target:
            continue
        targets.append(target)
    return targets


def extract_event_type_tokens(text: str) -> set[str]:
    """Extract ``ai_factory.<domain>.<fact>.v<major>`` tokens from text.

    Placeholder tokens containing ``<`` or ``...`` never match the strict
    token regex in the first place, so no special handling is needed.
    """
    return set(EVENT_TYPE_RE.findall(text))


def find_broken_links(
    root: Path, relative_files: list[str]
) -> list[tuple[str, str]]:
    """Return (file, target) pairs whose local target does not exist."""
    broken: list[tuple[str, str]] = []
    for rel in relative_files:
        path = root / rel
        if not path.is_file():
            continue
        for target in extract_local_link_targets(path.read_text(encoding="utf-8")):
            if not (path.parent / target).resolve().exists():
                broken.append((rel, target))
    return broken


def load_registry(root: Path) -> dict:
    registry_path = root / "contracts/events/registry/event-types.v1.json"
    return json.loads(registry_path.read_text(encoding="utf-8"))


def registry_event_types(registry: dict) -> set[str]:
    return {entry["type"] for entry in registry["entries"]}


def operational_event_types(registry: dict) -> set[str]:
    return {
        entry["type"]
        for entry in registry["entries"]
        if entry.get("operational") is True
    }


def find_unregistered_event_tokens(
    root: Path, relative_files: list[str], registered: set[str]
) -> list[tuple[str, str]]:
    """Return (file, token) pairs for tokens absent from the registry."""
    unknown: list[tuple[str, str]] = []
    for rel in relative_files:
        path = root / rel
        if not path.is_file():
            continue
        for token in sorted(extract_event_type_tokens(path.read_text(encoding="utf-8"))):
            if token not in registered:
                unknown.append((rel, token))
    return unknown


def find_undocumented_operational_types(
    root: Path, coverage_files: list[str], operational: set[str]
) -> set[str]:
    """Return operational types never referenced in the coverage files."""
    documented: set[str] = set()
    for rel in coverage_files:
        path = root / rel
        if not path.is_file():
            continue
        documented |= extract_event_type_tokens(path.read_text(encoding="utf-8"))
    return {t for t in operational if t not in documented}


def count_lines(path: Path) -> int:
    """Return the number of lines in the file at ``path``."""
    return len(path.read_text(encoding="utf-8").splitlines())


def is_within_line_budget(path: Path, budget: int) -> bool:
    """Return True iff the file at ``path`` has at most ``budget`` lines."""
    return count_lines(path) <= budget


def shaper_markdown_files(root: Path) -> list[str]:
    shaper_dir = root / ".agents/agents/shaper"
    if not shaper_dir.is_dir():
        return []
    return [
        str(p.relative_to(root))
        for p in sorted(shaper_dir.rglob("*.md"))
    ]


class HelperLogicNegativeFixtureTests(unittest.TestCase):
    """Negative fixtures: helper logic must detect each class of drift."""

    def test_extract_local_links_skips_external_and_anchors(self) -> None:
        text = (
            "[ext](https://example.com/x) [mail](mailto:a@b.c) "
            "[file](file:///tmp/x) [anchor](#section) [local](docs/architecture.md) "
            "[anchored-local](README.md#top)"
        )
        self.assertEqual(
            extract_local_link_targets(text),
            ["docs/architecture.md", "README.md"],
        )

    def test_placeholder_tokens_do_not_match_event_type_regex(self) -> None:
        text = "ai_factory.<domain>.<fact>.v<major> ai_factory.real.fact.v1"
        self.assertEqual(extract_event_type_tokens(text), {"ai_factory.real.fact.v1"})

    def test_broken_relative_link_detected(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "doc.md").write_text("[broken](missing/file.md)", encoding="utf-8")
            broken = find_broken_links(root, ["doc.md"])
            self.assertEqual(broken, [("doc.md", "missing/file.md")])

    def test_unregistered_event_type_detected(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "doc.md").write_text(
                "ai_factory.intake.submitted.v1 and ai_factory.bogus.invented.v1",
                encoding="utf-8",
            )
            unknown = find_unregistered_event_tokens(
                root, ["doc.md"], {"ai_factory.intake.submitted.v1"}
            )
            self.assertEqual(unknown, [("doc.md", "ai_factory.bogus.invented.v1")])

    def test_undocumented_operational_type_detected(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir()
            (docs / "architecture.md").write_text(
                "ai_factory.intake.submitted.v1", encoding="utf-8"
            )
            missing = find_undocumented_operational_types(
                root,
                ["docs/architecture.md"],
                {"ai_factory.intake.submitted.v1", "ai_factory.liveness.heartbeat.v1"},
            )
            self.assertEqual(missing, {"ai_factory.liveness.heartbeat.v1"})

    def test_over_budget_readme_detected(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            over_budget = root / "over.md"
            over_budget.write_text("line\n" * 151, encoding="utf-8")
            self.assertFalse(is_within_line_budget(over_budget, README_LINE_BUDGET))
            self.assertEqual(count_lines(over_budget), 151)

            within_budget = root / "within.md"
            within_budget.write_text("line\n" * 150, encoding="utf-8")
            self.assertTrue(is_within_line_budget(within_budget, README_LINE_BUDGET))

    def test_event_token_regex_shape(self) -> None:
        text = (
            "ai_factory.intake.submitted.v1 ai_factory.x_y.z-2.v12 "
            "ai_factory.Bad.Token.v1 ai_factory.lower.upper2.v0 not_an_event"
        )
        self.assertEqual(
            extract_event_type_tokens(text),
            {"ai_factory.intake.submitted.v1", "ai_factory.x_y.z-2.v12"},
        )


class DocumentationDriftTests(unittest.TestCase):
    """Mechanical checks over the real present-tense documentation."""

    def test_readme_within_line_budget(self) -> None:
        readme = REPOSITORY_ROOT / "README.md"
        self.assertTrue(
            is_within_line_budget(readme, README_LINE_BUDGET),
            f"README.md has {count_lines(readme)} lines, budget is {README_LINE_BUDGET}",
        )

    def test_present_tense_doc_links_resolve(self) -> None:
        files = LINK_CHECKED_FILES + shaper_markdown_files(REPOSITORY_ROOT)
        broken = find_broken_links(REPOSITORY_ROOT, files)
        self.assertEqual(
            broken,
            [],
            "broken local relative links: "
            + ", ".join(f"{f} -> {t}" for f, t in broken),
        )

    def test_event_type_tokens_are_registered(self) -> None:
        registry = load_registry(REPOSITORY_ROOT)
        registered = registry_event_types(registry)
        unknown = find_unregistered_event_tokens(
            REPOSITORY_ROOT, EVENT_TYPE_CHECKED_FILES, registered
        )
        self.assertEqual(
            unknown,
            [],
            "unregistered event type tokens: "
            + ", ".join(f"{f}: {t}" for f, t in unknown),
        )

    def test_operational_event_types_are_documented(self) -> None:
        registry = load_registry(REPOSITORY_ROOT)
        missing = find_undocumented_operational_types(
            REPOSITORY_ROOT, OPERATIONAL_COVERAGE_FILES, operational_event_types(registry)
        )
        self.assertEqual(
            missing,
            set(),
            "operational event types undocumented in "
            + " or ".join(OPERATIONAL_COVERAGE_FILES)
            + ": "
            + ", ".join(sorted(missing)),
        )


if __name__ == "__main__":
    unittest.main()
