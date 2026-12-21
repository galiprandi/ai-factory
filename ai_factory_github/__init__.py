"""MP-11 minimal GitHub adapter — the factory's credentialed deterministic git component."""

from ai_factory_github.adapter import (
    EMPTY_TREE_SHA,
    AdapterError,
    GitHubApi,
    PolicyViolationError,
    count_commits,
    diff_patch,
    inspect_diff,
    open_pr,
    prepare_workdir,
    push_branch,
    scan_workdir_for_credentials,
)
from ai_factory_github.policy import DEFAULT_DENYLIST, SECRET_PATTERNS, evaluate_policy
from ai_factory_github.secrets import (
    DEFAULT_SECRET_PATH,
    SECRET_PATH_ENV,
    PatSecret,
    SecretUnavailableError,
    load_pat_secret,
    redact_text,
)

__all__ = [
    "AdapterError",
    "DEFAULT_DENYLIST",
    "DEFAULT_SECRET_PATH",
    "EMPTY_TREE_SHA",
    "GitHubApi",
    "PatSecret",
    "PolicyViolationError",
    "SECRET_PATTERNS",
    "SECRET_PATH_ENV",
    "SecretUnavailableError",
    "count_commits",
    "diff_patch",
    "evaluate_policy",
    "inspect_diff",
    "load_pat_secret",
    "open_pr",
    "prepare_workdir",
    "push_branch",
    "redact_text",
    "scan_workdir_for_credentials",
]
