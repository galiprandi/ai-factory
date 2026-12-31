#!/usr/bin/env python3
"""Operator CLI for the MP-30 deterministic desired-state Provisioner.

Commands:

- ``run``: run the persistent singleton Provisioner service against the
  selected approved topic;
- ``declare``: publish one contract-valid ``provisioner.actor_declared`` fact
  declaring a desired permanent actor;
- ``retract``: publish one contract-valid ``provisioner.actor_retracted`` fact;
- ``inventory``: replay the topic read-only and print the rich inventory of
  desired actors, live managed instances, unmatched desired state, unmanaged
  factory-relevant Docker containers and images (ephemeral job containers,
  the dispatcher's infrastructure footprint, superseded actor images), and
  recent reconciliation history.

Exactly one active Provisioner instance may run against a topic. Scan-then-act
is not atomic across independent processes; running two instances can duplicate
corrective mutations. The service itself remains deterministic and contains no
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
from ai_factory_runtime.provisioner import (  # noqa: E402
    PROVISIONER_ACTOR_DECLARED,
    PROVISIONER_ACTOR_RETRACTED,
    AssetRegistry,
    Provisioner,
    ProvisionerConfig,
    ProvisionerError,
    SubprocessDockerClient,
    operator_inventory,
)

CLI_SOURCE = "urn:ai-factory:producer:provisioner-cli"
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_ERROR = 70
EXIT_INTERRUPTED = 130


def bootstrap_servers(value: str | None) -> tuple[str, ...]:
    raw = value if value is not None else os.environ.get(BOOTSTRAP_SERVERS_ENV, "")
    servers = tuple(part.strip() for part in raw.split(",") if part.strip())
    if not servers:
        raise ProvisionerError(
            f"missing broker bootstrap configuration; use --bootstrap-servers or {BOOTSTRAP_SERVERS_ENV}"
        )
    os.environ[BOOTSTRAP_SERVERS_ENV] = ",".join(servers)
    return servers


def write_json(value: Any) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=True, sort_keys=True, indent=2) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="provisioner-cli")
    subcommands = parser.add_subparsers(dest="command", required=True)

    run = subcommands.add_parser("run", help="run the singleton deterministic Provisioner service")
    run.add_argument("--topic", default=FACTORY_EVENTS_TOPIC, choices=sorted({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC}))
    run.add_argument("--bootstrap-servers")
    run.add_argument("--group-id", default="ai-factory-provisioner")
    run.add_argument("--poll-seconds", type=float, default=0.5)
    run.add_argument("--reconcile-seconds", type=float, default=10.0)
    run.add_argument("--max-restart-attempts", type=int, default=5)
    run.add_argument("--backoff-base-seconds", type=float, default=2.0)

    declare = subcommands.add_parser("declare", help="publish one desired-actor declaration")
    declare.add_argument("--topic", default=FACTORY_EVENTS_TOPIC, choices=sorted({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC}))
    declare.add_argument("--bootstrap-servers")
    declare.add_argument("--actor", required=True, help="operator actor suffix after urn:ai-factory:actor:")
    declare.add_argument("--actor-type", required=True, help="repository-registered asset identity (e.g. reactor)")
    declare.add_argument("--image-ref", required=True, help="pinned image reference (never a floating tag)")
    declare.add_argument("--config", action="append", default=[], help="KEY=VALUE operational config; repeatable")
    declare.add_argument(
        "--extra-host",
        action="append",
        default=[],
        help="hostname:gateway-or-ip host mapping passed to docker create as --add-host; repeatable",
    )

    retract = subcommands.add_parser("retract", help="publish one desired-actor retraction")
    retract.add_argument("--topic", default=FACTORY_EVENTS_TOPIC, choices=sorted({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC}))
    retract.add_argument("--bootstrap-servers")
    retract.add_argument("--actor", required=True, help="operator actor suffix after urn:ai-factory:actor:")
    retract.add_argument("--actor-type", required=True)

    inventory = subcommands.add_parser("inventory", help="show read-only factory inventory")
    inventory.add_argument("--topic", default=FACTORY_EVENTS_TOPIC, choices=sorted({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC}))
    inventory.add_argument("--bootstrap-servers")
    inventory.add_argument("--timeout-seconds", type=float, default=10.0)
    return parser


def parse_config(pairs: list[str]) -> dict[str, str]:
    config: dict[str, str] = {}
    for pair in pairs:
        if "=" not in pair:
            raise ProvisionerError(f"config entry {pair!r} must be KEY=VALUE")
        key, _, value = pair.partition("=")
        key = key.strip()
        value = value.strip()
        if not key or not value:
            raise ProvisionerError(f"config entry {pair!r} must have non-empty KEY and VALUE")
        if key in config:
            raise ProvisionerError(f"duplicate config key {key!r}")
        config[key] = value
    return config


def command_run(args: argparse.Namespace) -> int:
    config = ProvisionerConfig(
        topic=args.topic,
        bootstrap_servers=bootstrap_servers(args.bootstrap_servers),
        group_id=args.group_id,
        poll_seconds=args.poll_seconds,
        reconcile_seconds=args.reconcile_seconds,
        max_restart_attempts=args.max_restart_attempts,
        backoff_base_seconds=args.backoff_base_seconds,
    )
    provisioner = Provisioner(config)
    try:
        provisioner.run_forever()
    finally:
        provisioner.close()
    return EXIT_OK


def command_declare(args: argparse.Namespace) -> int:
    bootstrap_servers(args.bootstrap_servers)
    registry = AssetRegistry.load()
    asset = registry.get(args.actor_type)
    if asset is None:
        raise ProvisionerError(
            f"actor_type {args.actor_type!r} is not registered in the repository asset registry; "
            f"registered assets: {', '.join(registry.identities())}"
        )
    config = parse_config(list(args.config))
    missing = [key for key in asset.required_config if key not in config]
    if missing:
        raise ProvisionerError(
            f"declaration config misses required keys for {args.actor_type!r}: {', '.join(missing)} "
            f"(required: {', '.join(asset.required_config)})"
        )
    data = {
        "actor_type": args.actor_type,
        "image_ref": args.image_ref,
        "config": config,
    }
    if args.extra_host:
        data["extra_hosts"] = list(args.extra_host)
    event = construct_event(
        type=PROVISIONER_ACTOR_DECLARED,
        source=CLI_SOURCE,
        actor="urn:ai-factory:actor:" + args.actor,
        data=data,
    )
    issues = validate_event(event, contract=Contract.load())
    if issues:
        raise EventValidationError(issues)
    with EventPublisher(topic=args.topic) as publisher:
        delivery = publisher.publish(event)
    write_json(
        {
            "command": "declare",
            "status": "published",
            "event": event,
            "delivery": {
                "topic": delivery.topic,
                "partition": delivery.partition,
                "offset": delivery.offset,
            },
            "note": (
                "The Provisioner service evaluates this declaration asynchronously, publishes "
                "acceptance or loud rejection as bus facts, and reconciles Docker reality toward it."
            ),
        }
    )
    return EXIT_OK


def command_retract(args: argparse.Namespace) -> int:
    bootstrap_servers(args.bootstrap_servers)
    data = {"actor_type": args.actor_type}
    event = construct_event(
        type=PROVISIONER_ACTOR_RETRACTED,
        source=CLI_SOURCE,
        actor="urn:ai-factory:actor:" + args.actor,
        data=data,
    )
    issues = validate_event(event, contract=Contract.load())
    if issues:
        raise EventValidationError(issues)
    with EventPublisher(topic=args.topic) as publisher:
        delivery = publisher.publish(event)
    write_json(
        {
            "command": "retract",
            "status": "published",
            "event": event,
            "delivery": {
                "topic": delivery.topic,
                "partition": delivery.partition,
                "offset": delivery.offset,
            },
            "note": (
                "The Provisioner service applies this retraction asynchronously: the managed "
                "container is stopped and removed with lifecycle facts published to the bus."
            ),
        }
    )
    return EXIT_OK


def command_inventory(args: argparse.Namespace) -> int:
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
    inventory = operator_inventory(
        documents,
        SubprocessDockerClient(),
        AssetRegistry.load(),
        topic=args.topic,
    )
    write_json({"command": "inventory", **inventory})
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "run":
            return command_run(args)
        if args.command == "declare":
            return command_declare(args)
        if args.command == "retract":
            return command_retract(args)
        return command_inventory(args)
    except KeyboardInterrupt:
        print("provisioner-cli: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    except EventValidationError as error:
        codes = ", ".join(issue.code for issue in error.args[0]) if error.args else str(error)
        print(f"provisioner-cli: validation error: {codes}", file=sys.stderr)
        return EXIT_USAGE
    except (ProvisionerError, ConfigurationError, EventPublishError) as error:
        print(f"provisioner-cli: error: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
