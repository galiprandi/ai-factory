"""Offline packaging evidence for the MP-30 Reactor container image.

These tests never build an image and never touch Docker. They statically
verify the packaging invariant whose violation killed the reactor container
in the operator harness: every repository module reachable in the reactor
entrypoint's import closure must be copied into the image by
``actors/reactor/Dockerfile``.

The closure is computed by actually parsing the Python AST of the runtime
packages, so a future module addition to ``ai_factory_runtime``,
``ai_factory_github``, ``ai_factory_events``, or ``reactor_cli.py`` that is
not copied into the image fails this test loudly instead of failing the
operator harness days later.
"""

from __future__ import annotations

import ast
import os
import re
import sys
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = REPOSITORY_ROOT / "actors" / "reactor" / "Dockerfile"
ENTRYPOINT = REPOSITORY_ROOT / "scripts" / "events" / "reactor_cli.py"
REPOSITORY_PACKAGES = ("ai_factory_events", "ai_factory_runtime", "ai_factory_github")


def module_files() -> list[Path]:
    files: list[Path] = []
    for package in REPOSITORY_PACKAGES:
        package_dir = REPOSITORY_ROOT / package
        for dirpath, _dirnames, filenames in os.walk(package_dir):
            for filename in filenames:
                if filename.endswith(".py"):
                    files.append(Path(dirpath) / filename)
    files.append(ENTRYPOINT)
    return files


def imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def dockerfile_copy_sources(dockerfile_text: str) -> set[str]:
    copied: set[str] = set()
    for line in dockerfile_text.splitlines():
        line = line.strip()
        if not line.upper().startswith("COPY ") or line.startswith("#"):
            continue
        tokens = line.split()[1:]
        # Last token is the destination; everything before it is a source.
        for source in tokens[:-1]:
            copied.add(source.split("/")[0])
    return copied


class ReactorImagePackagingTest(unittest.TestCase):
    def test_every_repository_module_in_import_closure_is_copied(self) -> None:
        dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
        copied = dockerfile_copy_sources(dockerfile_text)

        missing_per_file: dict[str, set[str]] = {}
        for path in module_files():
            third_party_or_local = imported_roots(path) - set(sys.stdlib_module_names)
            repository_modules = third_party_or_local & set(REPOSITORY_PACKAGES)
            missing = {m for m in repository_modules if m not in copied}
            if missing:
                missing_per_file[str(path.relative_to(REPOSITORY_ROOT))] = missing

        self.assertEqual(
            missing_per_file,
            {},
            "reactor image Dockerfile does not COPY repository modules "
            "required by the reactor import closure",
        )

    def test_entrypoint_is_copied(self) -> None:
        dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
        self.assertRegex(
            dockerfile_text,
            re.compile(r"^COPY\s+scripts/events/reactor_cli\.py\s", re.MULTILINE),
            "reactor image Dockerfile must COPY the reactor_cli.py entrypoint",
        )

    def test_event_contracts_are_copied(self) -> None:
        dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
        self.assertRegex(
            dockerfile_text,
            re.compile(r"^COPY\s+contracts/events\s", re.MULTILINE),
            "reactor image Dockerfile must COPY contracts/events for event validation",
        )


if __name__ == "__main__":
    unittest.main()
