#!/usr/bin/env python3
"""AI factory GitHub adapter CLI — manual operation of every MP-11 operation.

Every operation is individually operable. Machine-readable JSON goes to
stdout; diagnostics go to stderr. Exit codes:

- 0: success;
- 1: operational error (git failure, API failure, bad input);
- 2: deterministic policy violation (push refused);
- 3: secret unavailable / undecryptable (fail closed).

The adapter never uses the host gh OAuth token. The only credential source is
the sops-encrypted PAT at ``~/secrets/ai-factory-github-pat`` (override with
``AI_FACTORY_GITHUB_PAT_FILE`` for testing).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_github import (  # noqa: E402
    AdapterError,
    GitHubApi,
    PolicyViolationError,
    SecretUnavailableError,
    inspect_diff,
    load_pat_secret,
    open_pr,
    prepare_workdir,
    push_branch,
    scan_workdir_for_credentials,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_POLICY_VIOLATION = 2
EXIT_SECRET_UNAVAILABLE = 3


def emit(payload: dict) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def diagnostic(message: str, secret=None) -> None:
    if secret is not None:
        message = secret.redact(message)
    print(message, file=sys.stderr)


def add_common_identity_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--actor-name", required=True, help="expected actor git user.name")
    parser.add_argument("--actor-email", required=True, help="expected actor git user.email")


def add_denylist_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--denylist",
        action="append",
        default=None,
        help="extra denylist path entry (repeatable); '.github/workflows/' is "
        "the unconditional minimum and always applies",
    )
    parser.add_argument(
        "--secret-path",
        default=None,
        help="override the sops-encrypted PAT file path (default ~/secrets/ai-factory-github-pat)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="github-cli",
        description="MP-11 minimal GitHub adapter — credentialed deterministic git operations",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_prepare = sub.add_parser("prepare", help="clone into a credential-free ephemeral workdir")
    p_prepare.add_argument("--repo", required=True, help="owner/repo or HTTPS URL")
    p_prepare.add_argument("--workdir", required=True, help="fresh non-existent target directory")
    add_common_identity_args(p_prepare)
    p_prepare.add_argument("--secret-path", default=None)

    p_inspect = sub.add_parser("inspect", help="diff report + deterministic policy verdict")
    p_inspect.add_argument("--workdir", required=True)
    p_inspect.add_argument("--base-sha", required=True, help="base commit or the empty-tree SHA")
    add_common_identity_args(p_inspect)
    add_denylist_arg(p_inspect)

    p_scan = sub.add_parser("scan", help="scan a workdir for credential material")
    p_scan.add_argument("--workdir", required=True)
    p_scan.add_argument("--secret-path", default=None)

    p_push = sub.add_parser("push", help="push branch only if the policy passes; never force")
    p_push.add_argument("--workdir", required=True)
    p_push.add_argument("--branch", required=True)
    p_push.add_argument("--base-sha", required=True)
    add_common_identity_args(p_push)
    add_denylist_arg(p_push)

    p_pr = sub.add_parser("open-pr", help="open a pull request, detecting existing ones")
    p_pr.add_argument("--repo", required=True)
    p_pr.add_argument("--branch", required=True)
    p_pr.add_argument("--base", default="main")
    p_pr.add_argument("--title", required=True)
    p_pr.add_argument("--body", default="")
    p_pr.add_argument("--secret-path", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    secret = None
    try:
        if args.command == "prepare":
            secret = load_pat_secret(args.secret_path)
            receipt = prepare_workdir(
                repo=args.repo,
                workdir=Path(args.workdir),
                actor_name=args.actor_name,
                actor_email=args.actor_email,
                secret=secret,
            )
            emit(receipt)
            return EXIT_OK

        if args.command == "inspect":
            report = inspect_diff(
                workdir=Path(args.workdir),
                base_sha=args.base_sha,
                actor_name=args.actor_name,
                actor_email=args.actor_email,
                denylist=args.denylist,
            )
            emit(report)
            return EXIT_OK if report["policy"]["passed"] else EXIT_POLICY_VIOLATION

        if args.command == "scan":
            secret = load_pat_secret(args.secret_path)
            hits = scan_workdir_for_credentials(Path(args.workdir), secret)
            emit({"workdir": args.workdir, "token_occurrences": len(hits), "hits": hits})
            return EXIT_OK if not hits else EXIT_ERROR

        if args.command == "push":
            secret = load_pat_secret(args.secret_path)
            result = push_branch(
                workdir=Path(args.workdir),
                branch=args.branch,
                base_sha=args.base_sha,
                actor_name=args.actor_name,
                actor_email=args.actor_email,
                secret=secret,
                denylist=args.denylist,
            )
            emit(result)
            return EXIT_OK

        if args.command == "open-pr":
            secret = load_pat_secret(args.secret_path)
            result = open_pr(
                repo=args.repo,
                branch=args.branch,
                base=args.base,
                title=args.title,
                body=args.body,
                secret=secret,
                api=GitHubApi(secret),
            )
            emit(result)
            return EXIT_OK

        diagnostic(f"unknown command {args.command}")
        return EXIT_ERROR

    except SecretUnavailableError as exc:
        diagnostic(f"SECRET UNAVAILABLE (fail closed): {exc}")
        return EXIT_SECRET_UNAVAILABLE
    except PolicyViolationError as exc:
        diagnostic(str(exc), secret)
        emit({"pushed": False, "policy": exc.report["policy"], "report": exc.report})
        return EXIT_POLICY_VIOLATION
    except AdapterError as exc:
        diagnostic(f"ADAPTER ERROR: {exc}", secret)
        return EXIT_ERROR
    except Exception as exc:  # last-resort redaction barrier
        diagnostic(f"UNEXPECTED ERROR: {exc}", secret)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
