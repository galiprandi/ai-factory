"""Deterministic diff policy for the GitHub adapter.

Four rule classes, all machine-readable, never silent:

1. ``denylist_path`` — denylisted paths are never touchable. The minimum
   denylist is ``.github/workflows/`` (supply-chain vector); additional
   entries are configurable. Matching is path-prefix based on normalized
   forward-slash paths.
2. ``secret_pattern`` — added content lines are scanned against a documented
   heuristic ruleset of secret-shaped patterns. This is defense-in-depth,
   not a guarantee.
3. ``authorship_mismatch`` — every commit in the diff range must be authored
   (name AND email, exact match) by the expected actor identity.
4. ``empty_diff`` — a diff with no commits or no file changes is a violation:
   there is nothing legitimate to deliver.
"""

from __future__ import annotations

import re

DEFAULT_DENYLIST = [".github/workflows/"]

# Documented secret-pattern ruleset. Each entry: (rule name, compiled regex).
# Heuristic defense-in-depth; false positives/negatives are possible by design.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("github-pat-fine-grained", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("github-token-classic", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("github-oauth-token", re.compile(r"gho_[A-Za-z0-9]{20,}")),
    ("github-user-to-server", re.compile(r"ghu_[A-Za-z0-9]{20,}")),
    ("github-server-to-server", re.compile(r"ghs_[A-Za-z0-9]{20,}")),
    ("github-refresh-token", re.compile(r"ghr_[A-Za-z0-9]{20,}")),
    ("aws-access-key-id", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "generic-secret-assignment",
        re.compile(
            r"(?i)(password|passwd|secret|api[_-]?key|access[_-]?token)"
            r"[\w\[\]'\"]*\s*[:=]\s*['\"][^'\"]{8,}['\"]"
        ),
    ),
]


def normalize_path(path: str) -> str:
    return path.replace("\\", "/").lstrip("/")


def is_denylisted(path: str, denylist: list[str]) -> str | None:
    """Return the matching denylist entry for ``path``, or None."""

    normalized = normalize_path(path)
    for entry in denylist:
        entry_norm = normalize_path(entry)
        if entry_norm.endswith("/"):
            if normalized.startswith(entry_norm) or normalized == entry_norm.rstrip("/"):
                return entry
        elif normalized == entry_norm or normalized.startswith(entry_norm + "/"):
            return entry
    return None


def scan_added_lines(added_lines: list[tuple[str, int, str]]) -> list[dict]:
    """Scan added diff lines for secret-shaped content.

    ``added_lines`` is a list of ``(path, line_number, content)`` triples.
    Returns a list of machine-readable findings.
    """

    findings: list[dict] = []
    for path, line_number, content in added_lines:
        for rule_name, pattern in SECRET_PATTERNS:
            if pattern.search(content):
                findings.append(
                    {
                        "rule": rule_name,
                        "path": path,
                        "line": line_number,
                        # Never echo the offending content itself: it may be a
                        # real secret. Report only a content-free fingerprint.
                        "content_sha256_prefix": _fingerprint(content),
                    }
                )
    return findings


def _fingerprint(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:12]


def evaluate_policy(
    *,
    commits: list[dict],
    files: list[dict],
    added_lines: list[tuple[str, int, str]],
    expected_author_name: str,
    expected_author_email: str,
    denylist: list[str] | None = None,
) -> dict:
    """Evaluate the deterministic policy over a computed diff.

    Returns the machine-readable policy section of the inspect report:
    ``{"passed": bool, "violations": [...]}``. Every violation carries its
    rule class and machine-readable detail; no violation is ever silent.
    """

    # ``.github/workflows/`` is the unconditional minimum denylist and can
    # never be configured away; extra entries extend it.
    effective_denylist = list(DEFAULT_DENYLIST)
    for entry in denylist or []:
        if entry not in effective_denylist:
            effective_denylist.append(entry)
    violations: list[dict] = []

    # Rule class 4: empty diff detection.
    if not commits or not files:
        violations.append(
            {
                "rule": "empty_diff",
                "detail": "the diff has no commits or no file changes; nothing to deliver",
                "commit_count": len(commits),
                "file_count": len(files),
            }
        )

    # Rule class 3: exact commit authorship.
    for commit in commits:
        if (
            commit.get("author_name") != expected_author_name
            or commit.get("author_email") != expected_author_email
        ):
            violations.append(
                {
                    "rule": "authorship_mismatch",
                    "commit": commit.get("sha"),
                    "expected_author": {
                        "name": expected_author_name,
                        "email": expected_author_email,
                    },
                    "actual_author": {
                        "name": commit.get("author_name"),
                        "email": commit.get("author_email"),
                    },
                }
            )

    # Rule class 1: denylist paths.
    for file_entry in files:
        path = file_entry.get("path", "")
        matched = is_denylisted(path, effective_denylist)
        if matched is not None:
            violations.append(
                {
                    "rule": "denylist_path",
                    "path": path,
                    "denylist_entry": matched,
                    "detail": "denylisted paths are never touchable by actor diffs",
                }
            )

    # Rule class 2: secret-pattern scan of added content.
    for finding in scan_added_lines(added_lines):
        violations.append(
            {
                "rule": "secret_pattern",
                "pattern": finding["rule"],
                "path": finding["path"],
                "line": finding["line"],
                "content_sha256_prefix": finding["content_sha256_prefix"],
            }
        )

    return {"passed": not violations, "violations": violations, "denylist": effective_denylist}
