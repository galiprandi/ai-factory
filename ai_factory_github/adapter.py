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
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ai_factory_github.policy import DEFAULT_DENYLIST, evaluate_policy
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


def _run_git(
    args: list[str],
    *,
    cwd: Path | None = None,
    secret: PatSecret | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run the git CLI. Credentials, when needed, travel only in memory.

    The token is never placed in argv (visible in ``ps``) or in any file.
    """

    env = dict(os.environ)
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
    if push.returncode != 0:
        raise AdapterError(
            "git push failed (exit "
            f"{push.returncode}): {secret.redact(push.stderr.strip())}"
        )
    return {
        "pushed": True,
        "branch": branch,
        "ref": f"refs/heads/{branch}",
        "head_sha": report["head_sha"],
        "remote_url": remote_url,
        "force": False,
        "policy_passed": True,
    }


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
