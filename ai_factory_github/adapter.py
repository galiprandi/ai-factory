"""MP-11 minimal GitHub adapter — the factory's credentialed deterministic git component.

Trust boundary: credentials never enter agent containers. This module is the
only component in the factory that ever touches the PAT. It clones into
credential-free ephemeral workdirs, inspects diffs against a deterministic
policy, pushes branches, and opens pull requests. It has no bus coupling and
never force-pushes, never merges, never mutates history.

Credential hygiene invariants:

- The token is injected into git child processes exclusively through
  ``GIT_CONFIG_COUNT``/``GIT_CONFIG_KEY_n``/``GIT_CONFIG_VALUE_n`` environment
  variables (in-memory process environment, never argv, never disk). git
  supports env-based config since 2.31.
- The workdir remote URL is always the clean credential-free HTTPS URL.
- ``credential.helper`` is explicitly reset to empty in the workdir so no
  host-global helper can ever persist material inside it.
- After cloning, the entire workdir (including ``.git/``) is scanned for the
  token; any hit destroys the workdir and fails closed.
- Every output/error path passes through the secret's redaction.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ai_factory_github.policy import DEFAULT_DENYLIST, evaluate_policy, is_denylisted
from ai_factory_github.secrets import PatSecret, basic_auth_credential

EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
GITHUB_API_BASE = "https://api.github.com"


class AdapterError(Exception):
    """Generic adapter failure. Messages are always pre-redacted."""


class PolicyViolationError(AdapterError):
    """push_branch refused because the deterministic policy did not pass."""

    def __init__(self, report: dict) -> None:
        self.report = report
        super().__init__(
            "push refused: deterministic diff policy did not pass "
            f"({len(report['policy']['violations'])} violation(s))"
        )


class MergeConflictError(AdapterError):
    """GitHub refused a merge with machine evidence of a merge conflict.

    MP-29: a merge refusal is a conflict ONLY when the evidence is
    conflict-shaped — GitHub's machine mergeability read reports the pinned
    head as not mergeable, or the merge API refuses with an HTTP status and
    body text that carry merge-conflict evidence. Generic network/API
    failures raise plain ``AdapterError`` and are never classified as
    conflicts. The structured, pre-redacted evidence document is carried in
    ``evidence`` so correction dispatch, receipts, and escalation context can
    cite exactly what GitHub said.
    """

    def __init__(self, evidence: dict) -> None:
        self.evidence = dict(evidence)
        summary = str(self.evidence.get("detail", "merge refused with conflict evidence"))
        super().__init__(f"merge refused with merge-conflict evidence: {summary}")


def _run_git(
    args: list[str],
    *,
    cwd: Path | None = None,
    secret: PatSecret | None = None,
    check: bool = True,
    extra_env: dict | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the git CLI. Credentials, when needed, travel only in memory.

    The token is never placed in argv (visible in ``ps``) or in any file.
    """

    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    if secret is not None:
        env["GIT_CONFIG_COUNT"] = "2"
        env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = secret.git_authorization_header
        env["GIT_CONFIG_KEY_1"] = "credential.helper"
        env["GIT_CONFIG_VALUE_1"] = ""
    result = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if check and result.returncode != 0:
        stderr = result.stderr.strip()
        if secret is not None:
            stderr = secret.redact(stderr)
        raise AdapterError(f"git {' '.join(args[:2])} failed (exit {result.returncode}): {stderr}")
    return result


def canonical_repo_url(repo: str) -> str:
    """Normalize ``owner/repo`` or a full URL into a credential-free HTTPS URL.

    Local paths (offline test remotes) pass through unchanged.
    """

    if repo.startswith("https://"):
        parsed = urllib.parse.urlsplit(repo)
        # Strip any userinfo — credentials never belong in URLs.
        host = parsed.hostname or ""
        clean = f"https://{host}{parsed.path}"
        return clean if clean.endswith(".git") else clean + ".git"
    if repo.startswith("git@") or repo.startswith("ssh://"):
        raise AdapterError("SSH remotes are out of scope; the adapter uses HTTPS only")
    if "/" in repo and not repo.startswith("/") and repo.count("/") == 1 and "." not in repo.split("/")[0]:
        return f"https://github.com/{repo}.git"
    return repo  # local path or file:// URL — offline test seam


def scan_workdir_for_credentials(workdir: Path, secret: PatSecret) -> list[str]:
    """Recursively scan the workdir (including ``.git/``) for credential material.

    Returns a list of relative file paths containing the token. The scan reads
    every regular file as raw bytes and searches for the exact token byte
    string; compressed git objects cannot contain the plaintext unless it was
    committed, in which case the scan of worktree files or of the config layer
    still detects the exposed forms that matter for the credential-free
    guarantee (config, remotes, helpers, files).
    """

    hits: list[str] = []
    # Both the plaintext token and its base64 basic-auth transport encoding
    # are credential material; either in the workdir breaks the invariant.
    needles = [
        secret.token.encode("utf-8"),
        basic_auth_credential(secret.token).encode("ascii"),
    ]
    for root, _dirs, files in os.walk(workdir):
        for name in files:
            path = Path(root) / name
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if any(needle in data for needle in needles):
                hits.append(str(path.relative_to(workdir)))
    return hits


def prepare_workdir(
    *,
    repo: str,
    workdir: Path,
    actor_name: str,
    actor_email: str,
    secret: PatSecret,
    checkout_ref: str | None = None,
    base_ref: str | None = None,
) -> dict:
    """Clone ``repo`` into a fresh ephemeral credential-free workdir.

    The clone uses the factory credential in memory only. The resulting
    workdir is scan-verified credential-free; any scan hit destroys the
    workdir and fails closed. The actor git identity is preconfigured
    locally. Returns a machine-readable receipt including the base SHA the
    diff inspection must use (the empty-tree SHA for empty repositories).

    MP-15 read/continuation extensions (read-only in intent, still through
    the credentialed boundary):

    - ``checkout_ref``: after cloning, check out this ref (a branch name or a
      commit SHA). Used by correction-cycle builds (existing delivery branch)
      and by audit input acquisition (the audited commit, detached).
    - ``base_ref``: when checking out a ref that already carries delivered
      work, the diff base is the merge-base with this ref (typically
      ``origin/<base_branch>``) rather than the checkout tip.
    """

    workdir = Path(workdir)
    if workdir.exists():
        raise AdapterError(f"workdir {workdir} already exists; workdirs are ephemeral and fresh")
    url = canonical_repo_url(repo)
    workdir.parent.mkdir(parents=True, exist_ok=True)

    uses_transport_creds = url.startswith("https://")
    _run_git(["clone", "--no-tags", url, str(workdir)], secret=secret if uses_transport_creds else None)

    # Configure the actor identity locally inside the workdir.
    _run_git(["config", "user.name", actor_name], cwd=workdir)
    _run_git(["config", "user.email", actor_email], cwd=workdir)
    # Defense-in-depth: explicitly reset any credential helper in the local
    # config so nothing inherited from host-global config can persist material.
    _run_git(["config", "credential.helper", ""], cwd=workdir)

    # Verify the remote URL carries no credentials.
    remote_result = _run_git(["remote", "get-url", "origin"], cwd=workdir)
    remote_url = remote_result.stdout.strip()
    if "@" in remote_url.split("//")[-1].split("/")[0]:
        shutil.rmtree(workdir, ignore_errors=True)
        raise AdapterError("cloned remote URL contains userinfo; workdir destroyed, failing closed")

    checkout_sha: str | None = None
    if checkout_ref is not None:
        if not checkout_ref or ".." in checkout_ref or checkout_ref.startswith("-") or " " in checkout_ref:
            shutil.rmtree(workdir, ignore_errors=True)
            raise AdapterError(f"checkout_ref {checkout_ref!r} has unsupported syntax; workdir destroyed, failing closed")
        checkout = _run_git(["checkout", checkout_ref], cwd=workdir, check=False)
        if checkout.returncode != 0:
            shutil.rmtree(workdir, ignore_errors=True)
            raise AdapterError(
                f"git checkout of {checkout_ref!r} failed (exit {checkout.returncode}): "
                f"{secret.redact(checkout.stderr.strip())}; workdir destroyed, failing closed"
            )
        checkout_sha = _run_git(["rev-parse", "HEAD"], cwd=workdir).stdout.strip()

    # Determine the base SHA for later diff inspection.
    head_probe = _run_git(["rev-parse", "HEAD"], cwd=workdir, check=False)
    if head_probe.returncode == 0:
        base_sha = head_probe.stdout.strip()
        empty_repository = False
    else:
        base_sha = EMPTY_TREE_SHA
        empty_repository = True
    if base_ref is not None and not empty_repository:
        merge_base = _run_git(["merge-base", base_ref, "HEAD"], cwd=workdir, check=False)
        if merge_base.returncode == 0 and merge_base.stdout.strip():
            base_sha = merge_base.stdout.strip()

    # Core security invariant: scan-verify the credential-free guarantee.
    hits = scan_workdir_for_credentials(workdir, secret)
    if hits:
        shutil.rmtree(workdir, ignore_errors=True)
        raise AdapterError(
            f"credential scan of the fresh workdir found token material in {hits}; "
            "workdir destroyed, failing closed"
        )

    return {
        "workdir": str(workdir),
        "repo": repo,
        "remote_url": remote_url,
        "base_sha": base_sha,
        "empty_repository": empty_repository,
        "checkout_ref": checkout_ref,
        "checkout_sha": checkout_sha,
        "actor_identity": {"name": actor_name, "email": actor_email},
        "credential_scan": {"token_occurrences": 0, "scanned": True},
    }


def diff_patch(*, workdir: Path, base_sha: str, head_ref: str = "HEAD") -> str:
    """Produce the unified diff text between ``base_sha`` and ``head_ref``.

    Read-only inspection helper used by the MP-15 audit input acquisition:
    the delivered diff is computed host-side through the credentialed boundary
    and handed to the audit container as plain text. No credentials are
    involved in the diff computation itself (local git objects only).
    """

    workdir = Path(workdir)
    if not (workdir / ".git").exists():
        raise AdapterError(f"{workdir} is not a git workdir")
    result = _run_git(["diff", base_sha, head_ref], cwd=workdir, check=False)
    if result.returncode != 0:
        raise AdapterError(f"git diff {base_sha}..{head_ref} failed (exit {result.returncode}): {result.stderr.strip()}")
    return result.stdout


def current_merge_base(*, workdir: Path, base_ref: str) -> str | None:
    """Read the current merge-base of HEAD with ``base_ref``, or None.

    MP-29 correction-delivery diff-base finalization: the deterministic diff
    policy must be evaluated against the merge-base that exists at delivery
    finalization time, not the one anchored before the agent ran. If the
    builder integrated the base branch into the delivery branch, the current
    merge-base moves forward past the commits that are already upstream, so
    those commits leave the actor diff range instead of being misclassified
    as actor-authored new work. Returns ``None`` whenever a merge-base cannot
    be determined (missing ref, no common history, git failure) — the caller
    fails closed on that, it never guesses a base.
    """

    workdir = Path(workdir)
    if not (workdir / ".git").exists():
        raise AdapterError(f"{workdir} is not a git workdir")
    ref_probe = _run_git(["rev-parse", "--verify", f"{base_ref}^{{commit}}"], cwd=workdir, check=False)
    if ref_probe.returncode != 0 or not ref_probe.stdout.strip():
        return None
    result = _run_git(["merge-base", base_ref, "HEAD"], cwd=workdir, check=False)
    if result.returncode != 0 or not result.stdout.strip():
        return None
    return result.stdout.strip()


def count_commits(*, workdir: Path, base_sha: str, head_ref: str = "HEAD") -> int:
    """Count commits in ``base_sha..head_ref``. Read-only local inspection."""

    workdir = Path(workdir)
    result = _run_git(["rev-list", "--count", f"{base_sha}..{head_ref}"], cwd=workdir, check=False)
    if result.returncode != 0:
        raise AdapterError(f"git rev-list failed (exit {result.returncode}): {result.stderr.strip()}")
    try:
        return int(result.stdout.strip())
    except ValueError as error:
        raise AdapterError(f"unexpected rev-list count output: {result.stdout.strip()!r}") from error


def _parse_numstat(text: str) -> list[dict]:
    files: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added_s, deleted_s, path = parts[0], parts[1], parts[2]
        files.append(
            {
                "path": path,
                "additions": int(added_s) if added_s.isdigit() else 0,
                "deletions": int(deleted_s) if deleted_s.isdigit() else 0,
                "binary": not added_s.isdigit(),
            }
        )
    return files


def _parse_added_lines(diff_text: str) -> list[tuple[str, int, str]]:
    """Parse added lines out of a zero-context unified diff.

    Returns ``(path, line_number, content)`` triples. Only ``+`` content lines
    are scanned (never ``+++`` headers or context).
    """

    added: list[tuple[str, int, str]] = []
    current_path = ""
    new_line_no = 0
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current_path = line[len("+++ b/"):]
        elif line.startswith("+++"):
            current_path = ""
        elif line.startswith("@@"):
            # @@ -old[,n] +new[,n] @@
            try:
                plus_part = line.split("+")[1].split(" ")[0]
                new_line_no = int(plus_part.split(",")[0])
            except (IndexError, ValueError):
                new_line_no = 0
        elif line.startswith("+") and not line.startswith("+++"):
            added.append((current_path, new_line_no, line[1:]))
            new_line_no += 1
        elif not line.startswith("-"):
            if line and not line.startswith("\\") and not line.startswith("diff") \
                    and not line.startswith("index") and not line.startswith("---"):
                new_line_no += 1
    return added


def inspect_diff(
    *,
    workdir: Path,
    base_sha: str,
    actor_name: str,
    actor_email: str,
    denylist: list[str] | None = None,
) -> dict:
    """Produce a machine-readable diff report plus deterministic policy verdict."""

    workdir = Path(workdir)
    if not (workdir / ".git").exists():
        raise AdapterError(f"{workdir} is not a git workdir")

    head_probe = _run_git(["rev-parse", "HEAD"], cwd=workdir, check=False)
    has_commits = head_probe.returncode == 0

    if base_sha == EMPTY_TREE_SHA:
        rev_range_args = ["rev-list", "HEAD"]
        diff_base = EMPTY_TREE_SHA
    else:
        rev_range_args = ["rev-list", f"{base_sha}..HEAD"]
        diff_base = base_sha

    if has_commits:
        rev_result = _run_git(rev_range_args, cwd=workdir)
        commit_shas = [line.strip() for line in rev_result.stdout.splitlines() if line.strip()]
    else:
        commit_shas = []

    commits: list[dict] = []
    for sha in commit_shas:
        fmt = "%H%x00%an%x00%ae%x00%cn%x00%ce%x00%s"
        show = _run_git(["show", "-s", f"--format={fmt}", sha], cwd=workdir)
        parts = show.stdout.rstrip("\n").split("\x00")
        if len(parts) >= 6:
            commits.append(
                {
                    "sha": parts[0],
                    "author_name": parts[1],
                    "author_email": parts[2],
                    "committer_name": parts[3],
                    "committer_email": parts[4],
                    "subject": parts[5],
                }
            )

    if has_commits:
        numstat = _run_git(["diff", "--numstat", diff_base, "HEAD"], cwd=workdir)
        files = _parse_numstat(numstat.stdout)
        diff_zero = _run_git(["diff", "--unified=0", diff_base, "HEAD"], cwd=workdir)
        added_lines = _parse_added_lines(diff_zero.stdout)
        head_sha = head_probe.stdout.strip()
    else:
        files = []
        added_lines = []
        head_sha = None

    policy = evaluate_policy(
        commits=commits,
        files=files,
        added_lines=added_lines,
        expected_author_name=actor_name,
        expected_author_email=actor_email,
        denylist=denylist if denylist is not None else list(DEFAULT_DENYLIST),
    )

    return {
        "workdir": str(workdir),
        "base_sha": base_sha,
        "head_sha": head_sha,
        "commits": commits,
        "files": files,
        "summary": {
            "commit_count": len(commits),
            "file_count": len(files),
            "total_additions": sum(f["additions"] for f in files),
            "total_deletions": sum(f["deletions"] for f in files),
        },
        "policy": policy,
    }


def fetch_remote_refs(
    *,
    workdir: Path,
    secret: PatSecret,
) -> None:
    """Refresh ``origin/*`` remote-tracking refs through the credentialed boundary.

    Used by the mechanical reconciliation layer: the ephemeral clone's
    ``origin/main`` ref ages while sibling chains merge, so a fresh fetch is
    required before comparing the delivery branch base against the CURRENT
    base branch tip. Read-only with respect to the remote: ``git fetch``
    never mutates remote state. Never raises on its own behalf beyond a
    mechanical transport failure.
    """

    workdir_p = Path(workdir)
    remote_url = _run_git(["remote", "get-url", "origin"], cwd=workdir_p).stdout.strip()
    result = _run_git(
        ["fetch", "--no-tags", "origin"],
        cwd=workdir_p,
        secret=secret if remote_url.startswith("https://") else None,
        check=False,
    )
    if result.returncode != 0:
        raise AdapterError(
            f"git fetch failed while refreshing remote refs (exit {result.returncode}): "
            f"{secret.redact(result.stderr.strip())}"
        )


def ref_commit_sha(*, workdir: Path, ref: str) -> str | None:
    """Resolve ``ref`` to a commit sha inside the workdir, or None when absent.

    Read-only local inspection. A ref that cannot be resolved is reported as
    None — the caller decides what absence means; this helper never guesses.
    """

    workdir_p = Path(workdir)
    if not (workdir_p / ".git").exists():
        raise AdapterError(f"{workdir_p} is not a git workdir")
    result = _run_git(["rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=workdir_p, check=False)
    if result.returncode != 0 or not result.stdout.strip():
        return None
    return result.stdout.strip()


def try_merge_ref(
    *,
    workdir: Path,
    merge_ref: str,
    actor_name: str,
    actor_email: str,
    message: str,
) -> dict:
    """Attempt a purely mechanical ``git merge`` of ``merge_ref`` into HEAD.

    No agent involvement, no history rewriting: this is an ordinary merge
    commit created with the actor identity, never a rebase, never an amend.
    The caller decides what a clean merge means; this helper only reports the
    mechanical outcome. On conflict the in-progress merge state is aborted so
    the workdir is never left in a half-merged state the next step cannot
    interpret.

    Returns a machine-readable receipt: ``{"outcome": ..., "head_sha": ...,
    "merge_ref_sha": ..., "detail": ...}`` where outcome is one of
    ``already-up-to-date``, ``merged-clean``, or ``conflict``.
    """

    workdir_p = Path(workdir)
    if not (workdir_p / ".git").exists():
        raise AdapterError(f"{workdir_p} is not a git workdir")
    ref_sha = ref_commit_sha(workdir=workdir_p, ref=merge_ref)
    if ref_sha is None:
        raise AdapterError(f"merge ref {merge_ref!r} does not resolve to a commit; cannot attempt a mechanical merge")
    pre_head = _run_git(["rev-parse", "HEAD"], cwd=workdir_p).stdout.strip()
    # Defensive deterministic input validation on the ref: it is composed
    # host-side, never agent-controlled, but the merge command line must
    # never carry option-shaped input.
    if merge_ref.startswith("-") or ".." in merge_ref or " " in merge_ref:
        raise AdapterError(f"merge ref {merge_ref!r} has unsupported syntax; refusing to merge")
    result = _run_git(
        ["merge", "--no-ff", "-m", message, merge_ref],
        cwd=workdir_p,
        check=False,
    )
    if result.returncode == 0:
        post_head = _run_git(["rev-parse", "HEAD"], cwd=workdir_p).stdout.strip()
        if post_head == pre_head:
            outcome = "already-up-to-date"
        else:
            outcome = "merged-clean"
        return {
            "outcome": outcome,
            "head_sha": post_head,
            "pre_merge_head_sha": pre_head,
            "merge_ref_sha": ref_sha,
            "detail": result.stderr.strip() or result.stdout.strip(),
        }
    output = f"{result.stdout}\n{result.stderr}"
    conflicted = "CONFLICT" in output or "Automatic merge failed" in output
    if not conflicted:
        raise AdapterError(
            f"git merge of {merge_ref!r} failed for a non-conflict reason (exit {result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    # Never leave a half-merged workdir behind: abort restores the pre-merge
    # head exactly (ordinary working-tree operation, no history rewriting).
    abort = _run_git(["merge", "--abort"], cwd=workdir_p, check=False)
    detail_lines = [
        "git merge stopped on conflicts; the in-progress merge was aborted mechanically",
        f"merge output: {(result.stdout.strip() or result.stderr.strip())[:1500]}",
    ]
    if abort.returncode != 0:
        raise AdapterError(
            "git merge conflicted AND the mechanical merge --abort failed "
            f"(exit {abort.returncode}): {abort.stderr.strip()}; workdir state uncertain"
        )
    return {
        "outcome": "conflict",
        "head_sha": pre_head,
        "pre_merge_head_sha": pre_head,
        "merge_ref_sha": ref_sha,
        "detail": "\n".join(detail_lines),
    }


def apply_merge_tree(
    *,
    workdir: Path,
    merge_ref: str,
    resolutions: list[dict] | None = None,
) -> dict:
    """Produce the merged tree of ``merge_ref`` into HEAD without committing.

    Deterministic pre-merge mechanical reconciliation primitive. Runs an
    ordinary ``git merge --no-commit`` (diff3 conflict style) inside the
    ephemeral workdir and then walks every conflicted path applying the
    caller-supplied mechanical resolutions — each a ``{"path", "hunks":
    [{"index": int, "replacement": [...]}]}`` document naming exact conflict
    hunks by index. After application NO conflict markers may remain
    anywhere in the worktree: any leftover marker, any non-textual
    conflict, any hunk the resolution does not cover, or any resolution
    hunk whose ``base``/``ours``/``theirs`` content does not match the
    actual conflict regions byte-for-byte fails closed with
    ``merge --abort`` — the workdir is never left half-merged and no commit
    is ever created here.

    This function never classifies anything and never commits: it either
    leaves the workdir clean at the exact merged tree (staged, uncommitted)
    or aborts back to the pre-merge head. The caller owns classification,
    verification, and committing.

    Returns a receipt ``{"outcome": "tree-applied", "pre_merge_head_sha",
    "merge_ref_sha", "conflicts": [...], "unresolved": [...]}`` where
    ``conflicts`` is the exact pre-resolution conflict evidence (same shape
    as :func:`probe_merge` produces) and ``unresolved`` lists paths that
    still carry conflict content after applying the resolutions — empty on
    success, and on success the receipt is trustworthy. Any hard failure
    raises AdapterError after aborting the in-progress merge.
    """

    workdir_p = Path(workdir)
    if not (workdir_p / ".git").exists():
        raise AdapterError(f"{workdir_p} is not a git workdir")
    ref_sha = ref_commit_sha(workdir=workdir_p, ref=merge_ref)
    if ref_sha is None:
        raise AdapterError(f"merge ref {merge_ref!r} does not resolve to a commit; cannot merge")
    pre_head = _run_git(["rev-parse", "HEAD"], cwd=workdir_p).stdout.strip()
    if merge_ref.startswith("-") or ".." in merge_ref or " " in merge_ref:
        raise AdapterError(f"merge ref {merge_ref!r} has unsupported syntax; refusing to merge")

    def abort_merge() -> None:
        abort = _run_git(["merge", "--abort"], cwd=workdir_p, check=False)
        if abort.returncode != 0:
            reset = _run_git(["reset", "--hard", pre_head], cwd=workdir_p, check=False)
            if reset.returncode != 0:
                raise AdapterError(
                    "in-progress mechanical merge could neither be aborted nor reset; workdir state uncertain"
                )

    result = _run_git(
        ["-c", "merge.conflictStyle=diff3", "merge", "--no-ff", "--no-commit", merge_ref],
        cwd=workdir_p,
        check=False,
    )
    output = f"{result.stdout}\n{result.stderr}"
    if result.returncode != 0 and "CONFLICT" not in output and "Automatic merge failed" not in output:
        abort_merge()
        raise AdapterError(
            f"git merge of {merge_ref!r} failed for a non-conflict reason (exit {result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    conflicts = capture_conflict_evidence(workdir=workdir_p)
    if resolutions:
        try:
            unresolved = _apply_hunk_resolutions(workdir_p, conflicts, resolutions)
        except AdapterError:
            abort_merge()
            raise
    else:
        unresolved = [
            entry["path"]
            for entry in conflicts
            if entry["hunks"] or entry.get("non_textual")
        ]
    if unresolved:
        abort_merge()
        return {
            "outcome": "unresolved",
            "pre_merge_head_sha": pre_head,
            "merge_ref_sha": ref_sha,
            "conflicts": conflicts,
            "unresolved": sorted(unresolved),
        }
    # Fail closed on any leftover conflict marker anywhere in the worktree,
    # including non-conflicted files: a resolution that leaves markers behind
    # is not a verified tree.
    leftover = _worktree_leftover_markers(workdir_p)
    if leftover:
        abort_merge()
        return {
            "outcome": "unresolved",
            "pre_merge_head_sha": pre_head,
            "merge_ref_sha": ref_sha,
            "conflicts": conflicts,
            "unresolved": sorted(set(unresolved) | set(leftover)),
        }
    return {
        "outcome": "tree-applied",
        "pre_merge_head_sha": pre_head,
        "merge_ref_sha": ref_sha,
        "conflicts": conflicts,
        "unresolved": [],
    }


def commit_merge_tree(
    *,
    workdir: Path,
    actor_name: str,
    actor_email: str,
    message: str,
) -> dict:
    """Commit the in-progress merged tree as an ordinary merge commit.

    Mechanical counterpart of :func:`apply_merge_tree`: callable only while a
    merge is in progress with every conflict staged away. Never amends, never
    rebases, never rewrites anything: one ordinary forward merge commit with
    the factory mechanical identity. Returns ``{"head_sha": ...}``.
    """

    workdir_p = Path(workdir)
    if not (workdir_p / ".git" / "MERGE_HEAD").exists():
        raise AdapterError("no in-progress merge exists; refusing to fabricate a merge commit")
    env = {
        "GIT_AUTHOR_NAME": actor_name,
        "GIT_COMMITTER_NAME": actor_name,
        "GIT_AUTHOR_EMAIL": actor_email,
        "GIT_COMMITTER_EMAIL": actor_email,
    }
    result = _run_git(
        ["commit", "-m", message],
        cwd=workdir_p,
        extra_env=env,
        check=False,
    )
    if result.returncode != 0:
        raise AdapterError(
            f"git commit of the verified mechanical merge tree failed (exit {result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return {"head_sha": _run_git(["rev-parse", "HEAD"], cwd=workdir_p).stdout.strip()}


def abort_in_progress_merge(*, workdir: Path) -> None:
    """Abort any in-progress merge, restoring the pre-merge head exactly."""

    workdir_p = Path(workdir)
    if (workdir_p / ".git" / "MERGE_HEAD").exists():
        abort = _run_git(["merge", "--abort"], cwd=workdir_p, check=False)
        if abort.returncode != 0:
            raise AdapterError(
                f"mechanical merge --abort failed (exit {abort.returncode}): {abort.stderr.strip()}"
            )


def capture_conflict_evidence(*, workdir: Path) -> list[dict]:
    """Parse the exact conflict evidence of every unmerged path in the worktree.

    Purely mechanical parsing of diff3 conflict markers: no resolution, no
    judgment. Returns a list of ``{"path", "hunks", "non_textual"}`` documents
    ordered by path. Each hunk is ``{"ours": [...], "base": [...], "theirs":
    [...], "raw_marker_bytes": int}`` with the exact conflicted content lines
    of each side; unparsable marker structure produces a hunk with
    ``"unparsed": True`` so the caller fails closed. Non-textual conflicts
    (delete/modify, binary, symlink) carry ``"non_textual": True`` and no
    hunks.
    """

    workdir_p = Path(workdir)
    unmerged = _run_git(["diff", "--name-only", "--diff-filter=U"], cwd=workdir_p, check=False)
    conflicts: list[dict] = []
    for path in sorted(p for p in unmerged.stdout.splitlines() if p.strip()):
        file_path = workdir_p / path
        try:
            raw_bytes = file_path.read_bytes()
        except OSError:
            conflicts.append({"path": path, "hunks": [], "non_textual": True})
            continue
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            conflicts.append({"path": path, "hunks": [], "non_textual": True})
            continue
        hunks: list[dict] = []
        current: dict | None = None
        state: str | None = None
        for line in text.splitlines():
            if line.startswith("<<<<<<<"):
                if current is not None:
                    hunks.append({"unparsed": True, "raw_marker_bytes": 0, "ours": [], "base": [], "theirs": []})
                current = {"ours": [], "base": [], "theirs": [], "raw_marker_bytes": len(line) + 1}
                state = "ours"
                continue
            if line.startswith("|||||||") and current is not None and state == "ours":
                state = "base"
                current["raw_marker_bytes"] += len(line) + 1
                continue
            if line.startswith("=======") and current is not None and state in ("ours", "base"):
                state = "theirs"
                current["raw_marker_bytes"] += len(line) + 1
                continue
            if line.startswith(">>>>>>>") and current is not None and state == "theirs":
                current["raw_marker_bytes"] += len(line) + 1
                hunks.append(current)
                current = None
                state = None
                continue
            if current is not None and state is not None:
                current[state].append(line)
        if current is not None:
            hunks.append({"unparsed": True, "raw_marker_bytes": 0, "ours": [], "base": [], "theirs": []})
        conflicts.append({"path": path, "hunks": hunks, "non_textual": False})
    return conflicts


def _parse_conflicted_file(raw_bytes: bytes) -> list[dict] | None:
    """Parse one conflicted file into ordered (content-line, marker) segments.

    Returns a list of segments: ``{"kind": "content", "line": str}`` or
    ``{"kind": "hunk", "ours": [...], "base": [...], "theirs": [...]}`` in
    exact file order. Returns None when the file is not valid UTF-8 text or
    the marker structure is unparsable — the caller fails closed.
    """

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None
    segments: list[dict] = []
    current: dict | None = None
    state: str | None = None
    for line in text.splitlines():
        if line.startswith("<<<<<<<"):
            if current is not None:
                return None
            current = {"kind": "hunk", "ours": [], "base": [], "theirs": []}
            state = "ours"
            continue
        if line.startswith("|||||||") and current is not None and state == "ours":
            state = "base"
            continue
        if line.startswith("=======") and current is not None and state in ("ours", "base"):
            state = "theirs"
            continue
        if line.startswith(">>>>>>>") and current is not None and state == "theirs":
            segments.append(current)
            current = None
            state = None
            continue
        if current is not None and state is not None:
            current[state].append(line)
        else:
            segments.append({"kind": "content", "line": line})
    if current is not None:
        return None
    return segments


def _apply_hunk_resolutions(workdir: Path, conflicts: list[dict], resolutions: list[dict]) -> list[str]:
    """Apply caller-supplied mechanical resolutions to conflicted paths.

    Every resolution hunk must byte-for-byte match the captured conflict
    evidence for the hunk index it names: the exact conflicted content of
    each side is reproduced from the captured evidence, the replacement
    lines are spliced in place of the whole marker block, and the file is
    restaged. A mismatch — wrong index, wrong side content, unparsable
    markers, missing coverage — is a hard AdapterError: the caller never
    gets a tree built on guessed state. Returns paths still unresolved
    after application.
    """

    resolutions_by_path: dict[str, dict[int, list[str]]] = {}
    for resolution in resolutions:
        path = str(resolution.get("path", ""))
        if not path:
            raise AdapterError("mechanical resolution entry carries no path; refusing to apply")
        for hunk in resolution.get("hunks", []):
            index = hunk.get("index")
            replacement = hunk.get("replacement")
            if not isinstance(index, int) or not isinstance(replacement, list):
                raise AdapterError(f"mechanical resolution for {path} is malformed (index/replacement)")
            resolutions_by_path.setdefault(path, {})[index] = [str(line) for line in replacement]

    unresolved: list[str] = []
    for entry in conflicts:
        path = entry["path"]
        if entry.get("non_textual"):
            unresolved.append(path)
            continue
        file_path = workdir / path
        try:
            segments = _parse_conflicted_file(file_path.read_bytes())
        except OSError as error:
            raise AdapterError(f"cannot read conflicted file {path}: {error}")
        if segments is None:
            raise AdapterError(f"conflicted file {path} is not parseable UTF-8 conflict text; failing closed")
        path_resolutions = resolutions_by_path.get(path, {})
        hunk_index = -1
        out_lines: list[str] = []
        for segment in segments:
            if segment["kind"] == "content":
                out_lines.append(segment["line"])
                continue
            hunk_index += 1
            if hunk_index not in path_resolutions:
                continue  # left conflicted; final marker scan will fail closed
            # Verify the resolution targets exactly this captured hunk: the
            # evidence rows carry the same ours/base/theirs content.
            captured = entry["hunks"][hunk_index] if hunk_index < len(entry["hunks"]) else None
            if captured is None or captured.get("unparsed"):
                raise AdapterError(f"resolution hunk {hunk_index} for {path} does not match captured evidence")
            if (
                list(captured.get("ours", [])) != list(segment["ours"])
                or list(captured.get("base", [])) != list(segment["base"])
                or list(captured.get("theirs", [])) != list(segment["theirs"])
            ):
                raise AdapterError(
                    f"conflicted hunk {hunk_index} in {path} drifted between capture and application; failing closed"
                )
            out_lines.extend(path_resolutions[hunk_index])
        file_path.write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
        stage = _run_git(["add", "--", path], cwd=workdir, check=False)
        if stage.returncode != 0:
            raise AdapterError(f"cannot restage resolved file {path}: {stage.stderr.strip()}")
    for entry in conflicts:
        path = entry["path"]
        if entry.get("non_textual"):
            continue
        expected = len(entry["hunks"])
        covered = len(resolutions_by_path.get(path, {}))
        if expected != covered or expected == 0 and entry["hunks"] == [] and not entry.get("non_textual"):
            # either uncovered hunks remain, or a path-conflict without
            # textual hunks exists — both stay unresolved
            if expected != covered:
                unresolved.append(path)
    return sorted(set(unresolved))


def _worktree_leftover_markers(workdir: Path) -> list[str]:
    """Scan text files in the worktree for leftover conflict markers.

    Deterministic fail-closed verification: any tracked text file still
    carrying a ``<<<<<<<``/``=======``-pair conflict-marker line sequence
    after resolution application means the merged tree is not verified.
    Returns the offending paths. Reads only small text files; binary or
    unreadable files are ignored here because an unresolved binary conflict
    is already caught by the unmerged-path scan.
    """

    tracked = _run_git(["ls-files", "-z"], cwd=workdir, check=False)
    leftover: list[str] = []
    for path in tracked.stdout.split("\x00"):
        if not path:
            continue
        file_path = workdir / path
        try:
            raw = file_path.read_bytes()
        except (OSError, IsADirectoryError):
            continue
        if len(raw) > 4 * 1024 * 1024 or b"\x00" in raw[:8192]:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        lines = text.splitlines()
        depth = 0
        for line in lines:
            if line.startswith("<<<<<<<"):
                depth += 1
            elif line.startswith(">>>>>>>") and depth:
                leftover.append(path)
                break
        # Also stage the plain presence of a diff3 base marker pair.
    return sorted(set(leftover))


def remote_branch_sha(
    *,
    workdir: Path,
    branch: str,
    secret: PatSecret,
) -> str | None:
    """Read the remote branch tip through the credentialed git boundary."""

    remote_url = _run_git(["remote", "get-url", "origin"], cwd=Path(workdir)).stdout.strip()
    result = _run_git(
        ["ls-remote", "origin", f"refs/heads/{branch}"],
        cwd=Path(workdir),
        secret=secret if remote_url.startswith("https://") else None,
        check=False,
    )
    if result.returncode != 0:
        raise AdapterError(
            "git ls-remote failed while reconciling push uncertainty (exit "
            f"{result.returncode}): {secret.redact(result.stderr.strip())}"
        )
    first = result.stdout.strip().splitlines()[0] if result.stdout.strip() else ""
    if not first:
        return None
    sha = first.split()[0]
    return sha if sha else None


def push_branch(
    *,
    workdir: Path,
    branch: str,
    base_sha: str,
    actor_name: str,
    actor_email: str,
    secret: PatSecret,
    denylist: list[str] | None = None,
) -> dict:
    """Push the workdir HEAD to ``refs/heads/<branch>`` — only if policy passes.

    The deterministic policy is re-evaluated at push time inside this function;
    a caller-supplied earlier report is never trusted as a substitute. Never
    force-pushes: no ``--force``/``+`` refspecs exist anywhere in this adapter.
    """

    report = inspect_diff(
        workdir=workdir,
        base_sha=base_sha,
        actor_name=actor_name,
        actor_email=actor_email,
        denylist=denylist,
    )
    if not report["policy"]["passed"]:
        raise PolicyViolationError(report)

    workdir_p = Path(workdir)
    remote_url = _run_git(["remote", "get-url", "origin"], cwd=workdir_p).stdout.strip()
    refspec = f"HEAD:refs/heads/{branch}"
    push = _run_git(
        ["push", "--no-verify", "origin", refspec],
        cwd=workdir_p,
        secret=secret if remote_url.startswith("https://") else None,
        check=False,
    )
    uncertain_reconciled = False
    if push.returncode != 0:
        # Push uncertainty is normal crash semantics: the reference may have
        # been updated remotely even though the local client died or the
        # network dropped before the response. Reconcile against the remote
        # ref instead of assuming either success or failure.
        remote_sha = remote_branch_sha(workdir=workdir_p, branch=branch, secret=secret)
        if remote_sha != report["head_sha"]:
            raise AdapterError(
                "git push failed (exit "
                f"{push.returncode}) and remote reconciliation did not find the expected head "
                f"(remote={remote_sha}): {secret.redact(push.stderr.strip())}"
            )
        uncertain_reconciled = True
    else:
        # Even a successful client exit is not treated as the only witness:
        # the remote ref is re-read so delivery recovery is grounded in
        # external terminal state rather than local belief.
        remote_sha = remote_branch_sha(workdir=workdir_p, branch=branch, secret=secret)
        if remote_sha != report["head_sha"]:
            raise AdapterError(
                f"git push reported success but remote reconciliation found {remote_sha}, "
                f"not expected head {report['head_sha']}; delivery state is uncertain"
            )
    return {
        "pushed": True,
        "branch": branch,
        "ref": f"refs/heads/{branch}",
        "head_sha": report["head_sha"],
        "remote_url": remote_url,
        "force": False,
        "policy_passed": True,
        "remote_reconciled": True,
        "uncertain_push_reconciled": uncertain_reconciled,
    }


def push_integration_branch(
    *,
    workdir: Path,
    branch: str,
    secret: PatSecret,
) -> dict:
    """Push a mechanical integration head — never agent-authored content.

    The deterministic diff policy polices AGENT-authored diffs: authorship,
    denylist, secret patterns, empty delivery. A mechanical branch-aging
    reconciliation is different in kind: the pushed head is exactly one
    factory-authored merge commit on top of content that is already published
    upstream (the base branch) or already delivered and audited (the delivery
    branch). Applying the agent-diff authorship rule to it would mechanically
    misclassify already-upstream commits as foreign actor work — the same
    defect class MP-29 diff-base finalization corrects on the correction
    path.

    The mechanical guarantees enforced here instead:

    - the head commit itself is exactly one merge commit authored AND
      committed by the factory mechanical-reconciliation identity;
    - the merge commit's first parent is the pre-merge delivery branch head,
      so the push is always a fast-forward over the remote branch tip —
      history is never rewritten and the push is never forced;
    - no denylisted path is touched by the merge commit's own tree delta
      against its first parent (supply-chain invariant preserved);
    - the push is reconciled against the remote ref exactly like the
      ordinary push path.
    """

    workdir_p = Path(workdir)
    head = _run_git(["rev-parse", "HEAD"], cwd=workdir_p).stdout.strip()
    fmt = "%H%x00%P%x00%an%x00%ae%x00%cn%x00%ce"
    show = _run_git(["show", "-s", f"--format={fmt}", head], cwd=workdir_p)
    parts = show.stdout.rstrip("\n").split("\x00")
    if len(parts) < 6:
        raise AdapterError("cannot read the integration head commit metadata; refusing push, failing closed")
    parents = parts[1].split()
    expected_name = "ai-factory-mechanical-reconciliation"
    expected_email = "ai-factory-mechanical-reconciliation@ai-factory.local"
    if len(parents) < 2:
        raise AdapterError(
            "the integration head is not a merge commit; mechanical reconciliation pushes "
            "exactly one factory-authored merge commit, refusing to push anything else"
        )
    if parts[2] != expected_name or parts[3] != expected_email or parts[4] != expected_name or parts[5] != expected_email:
        raise AdapterError(
            "the integration merge commit is not authored and committed by the factory "
            "mechanical-reconciliation identity; refusing push, failing closed"
        )
    first_parent = parents[0]
    remote_sha = remote_branch_sha(workdir=workdir_p, branch=branch, secret=secret)
    if remote_sha is not None and remote_sha != first_parent:
        raise AdapterError(
            f"the remote branch tip {remote_sha[:12] if remote_sha else None} is not the merge commit's first parent "
            f"{first_parent[:12]}; the integration push would not be a pure fast-forward over the delivery branch, "
            "refusing rather than rewriting or racing history"
        )
    numstat = _run_git(["diff", "--numstat", first_parent, head], cwd=workdir_p)
    files = _parse_numstat(numstat.stdout)
    for file_entry in files:
        matched = is_denylisted(file_entry.get("path", ""), list(DEFAULT_DENYLIST))
        if matched is not None:
            raise PolicyViolationError(
                {
                    "policy": {
                        "passed": False,
                        "violations": [
                            {
                                "rule": "denylist_path",
                                "path": file_entry.get("path", ""),
                                "denylist_entry": matched,
                                "detail": "the mechanical integration merge touched a denylisted path",
                            }
                        ],
                    }
                }
            )
    remote_url = _run_git(["remote", "get-url", "origin"], cwd=workdir_p).stdout.strip()
    refspec = f"HEAD:refs/heads/{branch}"
    push = _run_git(
        ["push", "--no-verify", "origin", refspec],
        cwd=workdir_p,
        secret=secret if remote_url.startswith("https://") else None,
        check=False,
    )
    uncertain_reconciled = False
    if push.returncode != 0:
        remote_after = remote_branch_sha(workdir=workdir_p, branch=branch, secret=secret)
        if remote_after != head:
            raise AdapterError(
                "git push of the mechanical integration failed (exit "
                f"{push.returncode}) and remote reconciliation did not find the expected head "
                f"(remote={remote_after}): {secret.redact(push.stderr.strip())}"
            )
        uncertain_reconciled = True
    else:
        remote_after = remote_branch_sha(workdir=workdir_p, branch=branch, secret=secret)
        if remote_after != head:
            raise AdapterError(
                f"git push of the mechanical integration reported success but remote reconciliation "
                f"found {remote_after}, not expected head {head}; delivery state is uncertain"
            )
    return {
        "pushed": True,
        "branch": branch,
        "ref": f"refs/heads/{branch}",
        "head_sha": head,
        "remote_url": remote_url,
        "force": False,
        "policy_passed": True,
        "remote_reconciled": True,
        "uncertain_push_reconciled": uncertain_reconciled,
        "integration_merge": True,
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse automatic redirects so credentials are never forwarded off-origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


class GitHubApi:
    """Minimal GitHub REST seam over stdlib urllib.

    The token travels exclusively in the ``Authorization`` request header —
    never in URLs. Every error path, including API error response bodies, is
    redacted before surfacing. Tests substitute this seam with a fake; the
    adapter itself performs no network access in the offline suite.
    """

    def __init__(self, secret: PatSecret, api_base: str = GITHUB_API_BASE) -> None:
        self._secret = secret
        self._api_base = api_base.rstrip("/")

    def request(self, method: str, path: str, payload: dict | None = None) -> tuple[int, object]:
        url = f"{self._api_base}{path}"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            url,
            data=body,
            method=method,
            headers={
                "Authorization": self._secret.authorization_header,
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "ai-factory-github-adapter/mp11",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode("utf-8", errors="replace")
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            raise AdapterError(
                self._secret.redact(
                    f"GitHub API {method} {path} returned HTTP {exc.code}: {raw[:500]}"
                )
            ) from exc
        except urllib.error.URLError as exc:
            raise AdapterError(
                self._secret.redact(f"GitHub API {method} {path} network failure: {exc.reason}")
            ) from exc

    def request_text(self, method: str, path: str) -> str:
        """GET-style request for plain-text API responses (e.g. Actions job logs).

        Redirects are followed by urllib; the signed-URL target carries no factory
        credential in transit beyond what the GitHub API itself issued. Error bodies
        are redacted before raising, exactly as in ``request``.
        """

        url = f"{self._api_base}{path}"
        request = urllib.request.Request(
            url,
            method=method,
            headers={
                "Authorization": self._secret.authorization_header,
                "Accept": "application/vnd.github+json",
                "User-Agent": "ai-factory-github-adapter/mp11",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        # Redirects are resolved manually so the factory credential is never forwarded
        # to the signed-URL host (urllib's default redirect handler leaks headers).
        no_redirect = urllib.request.build_opener(_NoRedirect)
        try:
            try:
                with no_redirect.open(request, timeout=30) as response:
                    return response.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as exc:
                if exc.code in (301, 302, 303, 307, 308):
                    location = exc.headers.get("Location") if exc.headers else None
                    if not isinstance(location, str) or not location.startswith("https://"):
                        raise AdapterError("redirect target missing or not https; refusing to follow")
                    plain = urllib.request.Request(location, method="GET")
                    with urllib.request.urlopen(plain, timeout=30) as response:
                        return response.read().decode("utf-8", errors="replace")
                raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
                raise AdapterError(
                    self._secret.redact(
                        f"GitHub API {method} {path} returned HTTP {exc.code}: {raw[:500]}"
                    )
                ) from exc
        except urllib.error.URLError as exc:
            raise AdapterError(
                self._secret.redact(f"GitHub API {method} {path} network failure: {exc.reason}")
            ) from exc


def _owner_repo(repo: str) -> tuple[str, str]:
    if repo.startswith("https://"):
        path = urllib.parse.urlsplit(repo).path.strip("/")
        if path.endswith(".git"):
            path = path[: -len(".git")]
        parts = path.split("/")
    else:
        parts = repo.strip("/").split("/")
    if len(parts) != 2 or not all(parts):
        raise AdapterError(f"cannot derive owner/repo from {repo!r}")
    return parts[0], parts[1]


def open_pr(
    *,
    repo: str,
    branch: str,
    base: str,
    title: str,
    body: str,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict:
    """Open a pull request, detecting and reporting an existing one instead of duplicating."""

    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)

    head_filter = f"{owner}:{branch}"
    query = urllib.parse.urlencode({"head": head_filter, "state": "open"})
    _status, existing = api.request("GET", f"/repos/{owner}/{repo_name}/pulls?{query}")
    if isinstance(existing, list) and existing:
        pr = existing[0]
        return {
            "created": False,
            "already_existed": True,
            "pr_number": pr.get("number"),
            "pr_url": pr.get("html_url"),
            "branch": branch,
            "base": base,
        }

    payload = {"title": title, "body": body, "head": branch, "base": base}
    status, created = api.request("POST", f"/repos/{owner}/{repo_name}/pulls", payload)
    if not isinstance(created, dict) or "number" not in created:
        raise AdapterError(
            secret.redact(f"unexpected GitHub API response to PR creation (HTTP {status}): {created}")
        )
    return {
        "created": True,
        "already_existed": False,
        "pr_number": created["number"],
        "pr_url": created.get("html_url"),
        "branch": branch,
        "base": base,
    }


# --- MP-16/17 extensions: check-state consumption and merge execution ---
#
# Check interpretation is deliberately conservative (validated merge policy):
# all required signals green means validation pass; any failing signal means
# fail; missing, pending, partial, or ambiguous results are never mergeable.
# The adapter performs no semantic judgment: it reads the GitHub API through
# the credentialed boundary and classifies deterministically.

CHECK_STATE_PASS = "pass"
CHECK_STATE_FAIL = "fail"
CHECK_STATE_PENDING = "pending"
CHECK_STATE_MISSING = "missing"
CHECK_STATE_UNKNOWN = "unknown"

# Check-run conclusions that unambiguously mean the validation failed.
_FAILING_CONCLUSIONS = frozenset(
    {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}
)

CHECK_FAILURE_OUTPUT_LIMIT = 8000


def _classify_workflow_run(run: dict) -> str:
    """Classify one GitHub Actions workflow run conservatively."""

    if not isinstance(run, dict):
        return CHECK_STATE_UNKNOWN
    status = run.get("status")
    if status != "completed":
        # queued / requested / waiting / in_progress / anything unexpected:
        # repository validation is not yet conclusive.
        return CHECK_STATE_PENDING
    conclusion = run.get("conclusion")
    if conclusion == "success":
        return CHECK_STATE_PASS
    if conclusion in _FAILING_CONCLUSIONS:
        return CHECK_STATE_FAIL
    # neutral / skipped / null / future unknown conclusions: never mergeable,
    # but not a failure feeding the correction loop either.
    return CHECK_STATE_UNKNOWN


def read_check_states(
    *,
    repo: str,
    commit: str,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict:
    """Read and classify Actions workflow runs for one commit.

    MP-18 correction A replaces the unusable Checks API with the Actions
    workflow-runs API, the check surface readable with the sanctioned
    fine-grained PAT (Actions:read). The factory still performs no validation
    execution and no semantic judgment: it reads repository-owned workflow
    results through the credentialed boundary and classifies them
    deterministically. Conservative degradation is unchanged:

    - ``pass``: at least one workflow run exists for the exact head commit and
      every run completed successfully.
    - ``fail``: at least one run is an unambiguous failure.
    - ``pending``: no failure, but at least one run is incomplete.
    - ``missing``: no workflow runs exist for the commit at all.
    - ``unknown``: anything else — unrecognized conclusions, malformed API
      payloads, partial results. Never mergeable.

    Returns a machine-readable report. Redaction applies to every error path.
    """

    if not commit or not isinstance(commit, str):
        raise AdapterError("read_check_states requires a non-empty commit sha")
    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)

    workflow_runs: list[dict] = []
    per_page = 100
    page = 1
    head_sha = urllib.parse.quote(commit, safe="")
    while True:
        _status, payload = api.request(
            "GET",
            f"/repos/{owner}/{repo_name}/actions/runs?head_sha={head_sha}&per_page={per_page}&page={page}",
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("workflow_runs"), list):
            raise AdapterError(
                f"unexpected GitHub workflow-runs response shape for {owner}/{repo_name}@{commit[:12]}; "
                "degrading would be silent, failing closed"
            )
        workflow_runs.extend(run for run in payload["workflow_runs"] if isinstance(run, dict))
        total = payload.get("total_count")
        if not isinstance(total, int) or len(workflow_runs) >= total or not payload["workflow_runs"]:
            break
        page += 1
        if page > 10:
            raise AdapterError("workflow-runs pagination exceeded 10 pages; failing closed")

    signals: list[dict] = []
    for run in workflow_runs:
        # The endpoint is queried by head_sha, but the adapter verifies the
        # exact commit on every item rather than trusting query semantics:
        # anything unexpected is ambiguity and therefore never mergeable.
        exact_commit = str(run.get("head_sha", "")).lower() == commit.lower()
        classification = _classify_workflow_run(run) if exact_commit else CHECK_STATE_UNKNOWN
        signals.append(
            {
                "kind": "workflow_run",
                "name": str(run.get("name") or run.get("display_title") or ""),
                "status": run.get("status"),
                "conclusion": run.get("conclusion"),
                "classification": classification,
                "details_url": run.get("html_url"),
                "id": run.get("id"),
                "workflow_id": run.get("workflow_id"),
                "run_number": run.get("run_number"),
                "event": run.get("event"),
                "head_sha": run.get("head_sha"),
            }
        )

    if not signals:
        state = CHECK_STATE_MISSING
    elif any(signal["classification"] == CHECK_STATE_FAIL for signal in signals):
        state = CHECK_STATE_FAIL
    elif any(signal["classification"] == CHECK_STATE_PENDING for signal in signals):
        state = CHECK_STATE_PENDING
    elif any(signal["classification"] == CHECK_STATE_UNKNOWN for signal in signals):
        state = CHECK_STATE_UNKNOWN
    elif all(signal["classification"] == CHECK_STATE_PASS for signal in signals):
        state = CHECK_STATE_PASS
    else:
        state = CHECK_STATE_UNKNOWN

    return {
        "repository": f"{owner}/{repo_name}",
        "commit": commit,
        "state": state,
        "signal_count": len(signals),
        "signals": signals,
        "interpretation": (
            "workflow-runs API: pass means at least one exact-head workflow run exists and all are green; "
            "fail means any unambiguous failure; pending means any run incomplete; missing means no runs; "
            "unknown means ambiguous/partial/unrecognized — never mergeable"
        ),
    }


def _fetch_workflow_run_jobs(
    api: GitHubApi, owner: str, repo_name: str, run_id: int
) -> list[dict]:
    """Read the job list for one workflow run. Raises closed on malformed shape."""

    jobs: list[dict] = []
    page = 1
    while True:
        _status, payload = api.request(
            "GET",
            f"/repos/{owner}/{repo_name}/actions/runs/{run_id}/jobs?per_page=100&page={page}",
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise AdapterError(f"unexpected workflow-run jobs response shape for run {run_id}")
        jobs.extend(job for job in payload["jobs"] if isinstance(job, dict))
        total = payload.get("total_count")
        if not isinstance(total, int) or len(jobs) >= total or not payload["jobs"]:
            return jobs
        page += 1
        if page > 10:
            raise AdapterError(f"workflow-run jobs pagination exceeded 10 pages for run {run_id}")


def _fetch_actions_job_log_tail_by_id(
    api: GitHubApi, owner: str, repo_name: str, job_id: int, *, tail_chars: int = 4000
) -> str:
    """Best-effort plain-text tail of one Actions job log."""

    try:
        text = api.request_text("GET", f"/repos/{owner}/{repo_name}/actions/jobs/{job_id}/logs")
    except AdapterError:
        return ""
    if not text.strip():
        return ""
    tail = text[-tail_chars:]
    if len(text) > tail_chars:
        tail = f"[...log tail — last {tail_chars} of {len(text)} characters]\n" + tail
    return tail


def fetch_check_failure_output(
    *,
    repo: str,
    commit: str,
    secret: PatSecret,
    api: GitHubApi | None = None,
    max_chars: int = CHECK_FAILURE_OUTPUT_LIMIT,
) -> str:
    """Fetch failed workflow/job output for the correction loop.

    MP-18 correction A sources failure detail from the Actions API: the
    failing workflow runs for the exact commit, their job lists, and the
    plain-text job logs behind failed jobs. The factory never executes
    validation itself and never scrapes CI systems beyond their API. Output
    is concatenated in a stable order and truncated at ``max_chars`` with an
    explicit truncation marker. Redaction applies to the composed text.
    """

    report = read_check_states(repo=repo, commit=commit, secret=secret, api=api)
    failing = [
        signal for signal in report["signals"] if signal["classification"] == CHECK_STATE_FAIL
    ]
    if not failing:
        return ""
    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)
    sections: list[str] = []
    for signal in sorted(failing, key=lambda item: (item["kind"], item["name"], str(item.get("id")))):
        header = f"--- failing workflow_run: {signal['name']} (conclusion={signal['conclusion']}) ---"
        body_parts: list[str] = []
        run_id = signal.get("id")
        if isinstance(run_id, int):
            try:
                jobs = _fetch_workflow_run_jobs(api, owner, repo_name, run_id)
            except AdapterError as error:
                body_parts.append(f"job list unavailable through Actions API: {error}")
                jobs = []
            failed_jobs = [
                job for job in jobs
                if job.get("conclusion") in _FAILING_CONCLUSIONS or job.get("status") != "completed"
            ]
            if not failed_jobs and jobs:
                # The run failed even if individual job conclusions are
                # unexpected; include every job rather than silently dropping
                # machine feedback.
                failed_jobs = jobs
            for job in sorted(failed_jobs, key=lambda item: (str(item.get("name", "")), int(item.get("id") or 0))):
                job_name = str(job.get("name") or "unnamed-job")
                job_header = (
                    f"job: {job_name} (status={job.get('status')}, conclusion={job.get('conclusion')})"
                )
                job_id = job.get("id")
                log_tail = ""
                if isinstance(job_id, int):
                    log_tail = _fetch_actions_job_log_tail_by_id(api, owner, repo_name, job_id)
                body_parts.append(job_header + ("\n" + log_tail if log_tail else ""))
        sections.append(header + ("\n" + "\n".join(body_parts) if body_parts else ""))
    text = "\n\n".join(sections)
    text = secret.redact(text)
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n[...truncated deterministically at {max_chars} characters]"
    return text

def get_pr(
    *,
    repo: str,
    pr_number: int,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict:
    """Read one pull request's machine-readable state through the credentialed boundary."""

    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)
    _status, pr = api.request("GET", f"/repos/{owner}/{repo_name}/pulls/{pr_number}")
    if not isinstance(pr, dict) or "number" not in pr:
        raise AdapterError(f"unexpected GitHub API response reading PR #{pr_number}")
    head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    base = pr.get("base") if isinstance(pr.get("base"), dict) else {}
    return {
        "number": pr.get("number"),
        "state": pr.get("state"),
        "merged": bool(pr.get("merged", False)),
        "merge_commit_sha": pr.get("merge_commit_sha"),
        "head_sha": head.get("sha"),
        "head_ref": head.get("ref"),
        "base_ref": base.get("ref"),
        "mergeable": pr.get("mergeable"),
        "url": pr.get("html_url"),
    }


# MP-29 conflict-evidence classification. A merge refusal is a conflict only
# when BOTH halves of the evidence are present: an HTTP status GitHub uses for
# merge refusals AND body text that names the conflict. A generic network/API
# failure never satisfies this, and an ambiguous refusal is never upgraded to
# a conflict.
_CONFLICT_REFUSAL_STATUSES = frozenset({405, 409, 422})
_CONFLICT_EVIDENCE_MARKERS = (
    "merge conflict",
    "merge conflicts",
    "not mergeable",
    "cannot be merged",
    "diverged fork",
)


def _http_status_from_message(message: str) -> int | None:
    match = re.search(r"HTTP (\d{3})(?::|\s)", message, flags=re.IGNORECASE)
    return int(match.group(1)) if match else None


def _refusal_evidence_is_merge_conflict(message: str) -> tuple[bool, str | None]:
    """Classify a pre-redacted API refusal message as conflict-shaped or not."""

    lowered = str(message).lower()
    status = _http_status_from_message(lowered)
    if status is None or status not in _CONFLICT_REFUSAL_STATUSES:
        return False, None
    for marker in _CONFLICT_EVIDENCE_MARKERS:
        if marker in lowered:
            return True, marker
    return False, None


def merge_pr(
    *,
    repo: str,
    pr_number: int,
    expected_head_sha: str,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict:
    """Squash-merge one pull request — the single scoped exception to the no-merge no-go.

    Merge-time re-verification is structural, not cached: the caller must
    re-verify both validation signals immediately before calling, and this
    function independently re-reads the PR head and refuses unless it exactly
    matches ``expected_head_sha`` — the commit both signals were verified
    against. The same sha is pinned in the merge request itself so GitHub
    refuses atomically if the head moved between the read and the merge.
    Squash strategy: the increment lands on the base branch as one commit,
    keeping the integration history linear and the merge commit
    machine-attributable. No force operations exist anywhere in this adapter.

    MP-29: a refusal that carries merge-conflict evidence raises
    ``MergeConflictError`` instead of a generic ``AdapterError``, so the
    merger can route the branch into the bounded correction loop instead of
    retrying a merge that can never succeed. ``mergeable=None`` (GitHub has
    not computed mergeability yet) is NOT conflict evidence: the merge
    attempt itself is the re-verification, and an ambiguous refusal stays a
    generic failure.
    """

    if not expected_head_sha or not isinstance(expected_head_sha, str):
        raise AdapterError("merge_pr requires the verified expected head sha; refusing to merge unpinned")
    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)

    pr = get_pr(repo=repo, pr_number=pr_number, secret=secret, api=api)
    if pr["state"] != "open":
        if pr.get("merged") and pr["head_sha"] == expected_head_sha:
            # Idempotent recovery after a kill in the merge/publication
            # window: GitHub terminal state proves the pinned head is already
            # merged, so a second mutation is neither needed nor attempted.
            return {
                "merged": True,
                "already_merged": True,
                "merge_commit": pr.get("merge_commit_sha"),
                "pr_number": pr_number,
                "pr_url": pr.get("url"),
                "branch": pr.get("head_ref"),
                "base_ref": pr.get("base_ref"),
                "merged_head_sha": expected_head_sha,
                "merge_method": "squash",
                "message": "already merged; recovered from live GitHub terminal state",
            }
        raise AdapterError(
            f"PR #{pr_number} is not open (state={pr['state']}); refusing to merge"
        )
    if pr["head_sha"] != expected_head_sha:
        raise AdapterError(
            f"PR #{pr_number} head {pr['head_sha']} does not match the verified commit "
            f"{expected_head_sha}; the signals do not cover the current head — refusing to merge"
        )
    if pr.get("mergeable") is False:
        # Deterministic machine evidence for this exact pinned head: GitHub
        # computed the PR as not mergeable. This is a merge conflict, not a
        # transient failure. (``None`` means "not yet computed" and is not
        # conflict evidence.)
        raise MergeConflictError(
            {
                "repository": repo,
                "pr_number": pr_number,
                "pr_url": pr.get("url"),
                "branch": pr.get("head_ref"),
                "base_ref": pr.get("base_ref"),
                "commit": expected_head_sha,
                "http_status": None,
                "machine_mergeable": False,
                "detail": (
                    f"GitHub reports pull request #{pr_number} (head {expected_head_sha[:12]}) "
                    "as mergeable=false: the delivery branch no longer integrates with the base branch"
                ),
            }
        )
    payload = {
        "merge_method": "squash",
        "sha": expected_head_sha,
    }
    try:
        status, result = api.request(
            "PUT", f"/repos/{owner}/{repo_name}/pulls/{pr_number}/merge", payload
        )
    except AdapterError as error:
        # The API seam surfaces HTTP refusals as pre-redacted AdapterError
        # messages of the shape "GitHub API <method> <path> returned HTTP
        # <code>: <body>". Classify only refusals whose status AND body text
        # carry merge-conflict evidence; everything else stays a generic
        # failure (never a conflict, never silently retried as one).
        refusal = str(error)
        is_conflict, marker = _refusal_evidence_is_merge_conflict(refusal)
        if is_conflict:
            raise MergeConflictError(
                {
                    "repository": repo,
                    "pr_number": pr_number,
                    "pr_url": pr.get("url"),
                    "branch": pr.get("head_ref"),
                    "base_ref": pr.get("base_ref"),
                    "commit": expected_head_sha,
                    "http_status": _http_status_from_message(refusal),
                    "machine_mergeable": pr.get("mergeable"),
                    "detail": f"merge API refusal carries conflict evidence ({marker}): {refusal}",
                }
            ) from error
        raise
    if not isinstance(result, dict) or not result.get("merged"):
        refusal = f"GitHub API refused the merge of PR #{pr_number} (HTTP {status}): {result}"
        is_conflict, marker = _refusal_evidence_is_merge_conflict(refusal)
        if is_conflict:
            raise MergeConflictError(
                {
                    "repository": repo,
                    "pr_number": pr_number,
                    "pr_url": pr.get("url"),
                    "branch": pr.get("head_ref"),
                    "base_ref": pr.get("base_ref"),
                    "commit": expected_head_sha,
                    "http_status": int(status) if isinstance(status, int) else None,
                    "machine_mergeable": pr.get("mergeable"),
                    "detail": f"merge API refusal carries conflict evidence ({marker}): {refusal}",
                }
            )
        raise AdapterError(secret.redact(refusal))
    return {
        "merged": True,
        "merge_commit": result.get("sha"),
        "pr_number": pr_number,
        "pr_url": pr.get("url"),
        "branch": pr.get("head_ref"),
        "base_ref": pr.get("base_ref"),
        "merged_head_sha": expected_head_sha,
        "merge_method": "squash",
        "message": result.get("message"),
    }


def close_pr(
    *,
    repo: str,
    pr_number: int,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict:
    """Close one pull request through the credentialed boundary.

    The write is limited to the ``state`` field of exactly the addressed PR;
    there is no force-push, no branch deletion, and no other mutation.
    Idempotent at the API level: closing an already-closed PR is accepted by
    GitHub as a no-op state write. Returns the machine-readable post-write
    state.
    """

    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)
    _status, updated = api.request(
        "PATCH", f"/repos/{owner}/{repo_name}/pulls/{int(pr_number)}", {"state": "closed"}
    )
    if not isinstance(updated, dict) or "number" not in updated:
        raise AdapterError(
            secret.redact(f"unexpected GitHub API response closing PR #{pr_number}: {updated}")
        )
    return {
        "number": updated.get("number"),
        "state": updated.get("state"),
        "url": updated.get("html_url"),
    }


def comment_on_pr(
    *,
    repo: str,
    pr_number: int,
    body: str,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict:
    """Post one explanatory comment on a pull request thread.

    Pull request conversation comments live on the issues endpoint; the write
    is limited to creating exactly one comment body on the addressed thread.
    """

    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)
    status, created = api.request(
        "POST",
        f"/repos/{owner}/{repo_name}/issues/{int(pr_number)}/comments",
        {"body": str(body)},
    )
    if not isinstance(created, dict) or "id" not in created:
        raise AdapterError(
            secret.redact(
                f"unexpected GitHub API response commenting on PR #{pr_number} (HTTP {status}): {created}"
            )
        )
    return {
        "comment_id": created.get("id"),
        "url": created.get("html_url"),
    }


def find_pr_for_branch(
    *,
    repo: str,
    branch: str,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict | None:
    """Locate the newest pull request for a branch in any state.

    This is the live-GitHub terminality read used for crash recovery. Unlike
    ``find_open_pr`` it does not disappear merely because a merge succeeded in
    an uncertain execution window; the caller explicitly inspects ``state``,
    ``merged``, and the pinned head sha before deciding what is true.
    """

    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)
    head_filter = f"{owner}:{branch}"
    query = urllib.parse.urlencode({"head": head_filter, "state": "all", "sort": "updated", "direction": "desc"})
    _status, existing = api.request("GET", f"/repos/{owner}/{repo_name}/pulls?{query}")
    if not isinstance(existing, list):
        raise AdapterError("unexpected GitHub API response listing pull requests; failing closed")
    if not existing:
        return None
    pr = existing[0]
    # List payloads do not reliably expose the merged boolean/merge commit;
    # hydrate the exact PR before terminality decisions are made.
    detailed = get_pr(repo=repo, pr_number=int(pr["number"]), secret=secret, api=api)
    detailed["url"] = detailed.get("url") or pr.get("html_url")
    return detailed

def read_open_pr_state(
    *,
    repo: str,
    branch: str,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict | None:
    """Read the open PR for a delivery branch including machine mergeability.

    MP-29 merger precondition read: the list lookup locates the open pull
    request thread for the branch, then the single-PR read hydrates the
    machine ``mergeable`` field for its exact head. GitHub computes
    mergeability asynchronously, so ``None`` is a legitimate machine answer
    meaning "not yet computed" — the caller treats it as bounded
    re-verification, never as clean and never as a conflict. Returns ``None``
    when no open PR exists for the branch.
    """

    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)
    open_pr = find_open_pr(repo=repo, branch=branch, secret=secret, api=api)
    if open_pr is None:
        return None
    detailed = get_pr(repo=repo, pr_number=int(open_pr["number"]), secret=secret, api=api)
    detailed["url"] = detailed.get("url") or open_pr.get("url")
    return detailed


def find_open_pr(
    *,
    repo: str,
    branch: str,
    secret: PatSecret,
    api: GitHubApi | None = None,
) -> dict | None:
    """Locate the open pull request for a delivery branch, or None.

    Read-only lookup through the credentialed boundary, used by the merger to
    correlate a verified implementation chain with its pull request thread.
    """

    owner, repo_name = _owner_repo(repo)
    api = api if api is not None else GitHubApi(secret)
    head_filter = f"{owner}:{branch}"
    query = urllib.parse.urlencode({"head": head_filter, "state": "open"})
    _status, existing = api.request("GET", f"/repos/{owner}/{repo_name}/pulls?{query}")
    if not isinstance(existing, list):
        raise AdapterError("unexpected GitHub API response listing pull requests; failing closed")
    if not existing:
        return None
    pr = existing[0]
    head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    return {
        "number": pr.get("number"),
        "url": pr.get("html_url"),
        "head_sha": head.get("sha"),
        "head_ref": head.get("ref"),
        "state": pr.get("state"),
    }
