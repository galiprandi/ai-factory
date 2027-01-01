#!/usr/bin/env python3
"""Operator CLI for the MP-28 deterministic Reactor.

Commands:

- ``run``: run the persistent singleton Reactor service against the selected
  approved topic;
- ``register``: publish one contract-valid ``reactor.work_registered`` fact;
- ``status``: replay the topic read-only and print the bus-derived projection
  of registered, held, released, and rejected work.

Exactly one active Reactor instance may run against a topic. Scan-then-publish
is not atomic across independent processes; running two instances can duplicate
release publication. The service itself remains deterministic and contains no
LLM or stochastic judgment.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import Contract, EventPublisher, construct_event, validate_event  # noqa: E402
from ai_factory_events.consumption import replay_events  # noqa: E402
from ai_factory_events.errors import ConfigurationError, EventPublishError, EventValidationError  # noqa: E402
from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV, FACTORY_EVENTS_TOPIC, SMOKE_TOPIC  # noqa: E402
from ai_factory_runtime.concurrency_policy import load_concurrency_policy  # noqa: E402
from ai_factory_runtime.reactor import (  # noqa: E402
    REACTOR_WORK_REGISTERED,
    Reactor,
    ReactorConfig,
    ReactorError,
    operator_projection_rows,
)

CLI_SOURCE = "urn:ai-factory:producer:reactor-cli"
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_ERROR = 70
EXIT_INTERRUPTED = 130

#: MP-30 container-packaging addition: the Reactor asset contract
#: (contracts/assets/assets.v1.json) injects the bus topic through this
#: environment variable. The ``--topic`` argument keeps precedence; when the
#: variable is absent the pre-existing default is unchanged, so host-venv
#: operation is unaffected.
REACTOR_TOPIC_ENV = "AI_FACTORY_REACTOR_TOPIC"

#: Active-chain concurrency policy location injection. The policy file itself
#: is operator-specific deployment data living outside the repository; this
#: variable (or the CLI argument) carries only its path.
REACTOR_CONCURRENCY_POLICY_FILE_ENV = "AI_FACTORY_REACTOR_CONCURRENCY_POLICY_FILE"


def bootstrap_servers(value: str | None) -> tuple[str, ...]:
    raw = value if value is not None else os.environ.get(BOOTSTRAP_SERVERS_ENV, "")
    servers = tuple(part.strip() for part in raw.split(",") if part.strip())
    if not servers:
        raise ReactorError(
            f"missing broker bootstrap configuration; use --bootstrap-servers or {BOOTSTRAP_SERVERS_ENV}"
        )
    # The SDK publisher intentionally reads bootstrap configuration from the
    # process environment. Keep consumer and publisher pinned to one broker.
    os.environ[BOOTSTRAP_SERVERS_ENV] = ",".join(servers)
    return servers


def write_json(value: Any) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=True, sort_keys=True, indent=2) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reactor-cli")
    subcommands = parser.add_subparsers(dest="command", required=True)

    run = subcommands.add_parser("run", help="run the singleton deterministic Reactor service")
    run.add_argument(
        "--topic",
        default=os.environ.get(REACTOR_TOPIC_ENV, FACTORY_EVENTS_TOPIC),
        choices=sorted({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC}),
    )
    run.add_argument("--bootstrap-servers")
    run.add_argument("--group-id", default="ai-factory-reactor")
    run.add_argument("--poll-seconds", type=float, default=0.5)
    run.add_argument("--start-at-end", action="store_true")
    run.add_argument(
        "--concurrency-policy-file",
        default=os.environ.get(REACTOR_CONCURRENCY_POLICY_FILE_ENV),
        help=(
            "path to the operator-specific per-target-repository active-chain "
            "concurrency policy JSON (outside the repository); unconfigured "
            "repositories default to limit 1"
        ),
    )

    register = subcommands.add_parser("register", help="publish one work registration")
    register.add_argument("--topic", default=FACTORY_EVENTS_TOPIC, choices=sorted({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC}))
    register.add_argument("--bootstrap-servers")
    register.add_argument("--actor", required=True, help="operator actor suffix after urn:ai-factory:actor:")
    register.add_argument("--title", required=True)
    register.add_argument("--work-text-file", required=True)
    register.add_argument("--target-repository", required=True)
    register.add_argument("--base-branch", required=True)
    register.add_argument("--dependency", action="append", default=[], help="dependency registration event UUID; repeatable")

    status = subcommands.add_parser("status", help="show bus-derived Reactor state")
    status.add_argument("--topic", default=FACTORY_EVENTS_TOPIC, choices=sorted({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC}))
    status.add_argument("--bootstrap-servers")
    status.add_argument("--registration-id")
    status.add_argument("--timeout-seconds", type=float, default=10.0)
    status.add_argument(
        "--concurrency-policy-file",
        default=os.environ.get(REACTOR_CONCURRENCY_POLICY_FILE_ENV),
        help="concurrency policy file used to derive deferral observability rows",
    )
    return parser


def command_run(args: argparse.Namespace) -> int:
    config = ReactorConfig(
        topic=args.topic,
        bootstrap_servers=bootstrap_servers(args.bootstrap_servers),
        group_id=args.group_id,
        poll_seconds=args.poll_seconds,
        start_at_end=args.start_at_end,
        concurrency_policy=load_concurrency_policy(args.concurrency_policy_file),
    )
    reactor = Reactor(config)
    try:
        reactor.run_forever()
    finally:
        reactor.close()
    return EXIT_OK


def command_register(args: argparse.Namespace) -> int:
    bootstrap_servers(args.bootstrap_servers)
    try:
        work_text = Path(args.work_text_file).read_text(encoding="utf-8")
    except OSError as error:
        raise ReactorError(f"cannot read work text file {args.work_text_file!r}: {error}") from error
    data = {
        "title": args.title,
        "work_text": work_text,
        "target_repository": args.target_repository,
        "base_branch": args.base_branch,
        "dependencies": list(args.dependency or []),
    }
    event = construct_event(
        type=REACTOR_WORK_REGISTERED,
        source=CLI_SOURCE,
        actor="urn:ai-factory:actor:" + args.actor,
        data=data,
    )
    issues = validate_event(event, contract=Contract.load())
    if issues:
        raise EventValidationError(issues)
    try:
        with EventPublisher(topic=args.topic) as publisher:
            delivery = publisher.publish(event)
    except (ConfigurationError, EventValidationError, EventPublishError):
        raise
    write_json(
        {
            "command": "register",
            "status": "published",
            "event": event,
            "delivery": {
                "topic": delivery.topic,
                "partition": delivery.partition,
                "offset": delivery.offset,
            },
            "note": "The Reactor service evaluates this registration asynchronously and publishes acceptance/rejection as bus facts.",
        }
    )
    return EXIT_OK


def command_status(args: argparse.Namespace) -> int:
    servers = bootstrap_servers(args.bootstrap_servers)
    documents: list[dict[str, Any]] = []
    for message in replay_events(
        args.topic,
        bootstrap_servers=servers,
        timeout_seconds=args.timeout_seconds,
        contract=Contract.load(),
    ):
        document = getattr(message, "document", None)
        if isinstance(document, dict):
            documents.append(document)
    policy = load_concurrency_policy(args.concurrency_policy_file)
    rows = operator_projection_rows(documents, policy)
    if args.registration_id:
        rows = [row for row in rows if row["registration_id"] == args.registration_id]
    write_json(
        {
            "command": "status",
            "topic": args.topic,
            "visibility": "bus-derived; local Reactor memory is disposable and never truth",
            "registered_count": len(rows),
            "held_count": sum(1 for row in rows if row["status"] == "held"),
            "released_count": sum(1 for row in rows if row["status"] == "released"),
            "rejected_count": sum(1 for row in rows if row["status"] == "rejected"),
            "deferred_count": sum(1 for row in rows if row.get("deferred")),
            "registrations": rows,
        }
    )
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "run":
            return command_run(args)
        if args.command == "register":
            return command_register(args)
        return command_status(args)
    except KeyboardInterrupt:
        print("reactor-cli: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    except EventValidationError as error:
        codes = ", ".join(issue.code for issue in error.args[0]) if error.args else str(error)
        print(f"reactor-cli: validation error: {codes}", file=sys.stderr)
        return EXIT_USAGE
    except (ReactorError, ConfigurationError, EventPublishError) as error:
        print(f"reactor-cli: error: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
