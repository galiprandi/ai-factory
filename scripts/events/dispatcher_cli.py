#!/usr/bin/env python3
"""Operator CLI for the MP-12/13 persistent actor dispatcher."""

from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV  # noqa: E402
from ai_factory_runtime import Dispatcher, DispatcherConfig, DispatcherError  # noqa: E402
from ai_factory_runtime.catalog import ActorCatalogError, load_actor_catalog  # noqa: E402
from ai_factory_runtime.runtime import DockerUnavailableError, check_docker_available  # noqa: E402
from ai_factory_runtime.store import DispatcherStoreError  # noqa: E402


def bootstrap_servers(value: str | None) -> tuple[str, ...]:
    raw = value if value is not None else os.environ.get(BOOTSTRAP_SERVERS_ENV, "")
    servers = tuple(part.strip() for part in raw.split(",") if part.strip())
    if not servers:
        raise DispatcherError(f"missing broker bootstrap configuration; use --bootstrap-servers or {BOOTSTRAP_SERVERS_ENV}")
    # The SDK publisher intentionally reads bootstrap configuration from the
    # process environment. Keep the dispatcher's consumer and escalation
    # publisher pinned to the same broker when --bootstrap-servers is used.
    os.environ[BOOTSTRAP_SERVERS_ENV] = ",".join(servers)
    return servers


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dispatcher-cli")
    subcommands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "check"):
        command = subcommands.add_parser(name)
        command.add_argument("--topic", default="ai-factory.events.v1")
        command.add_argument("--bootstrap-servers")
        command.add_argument("--group-id", default="ai-factory-actor-dispatcher")
        command.add_argument("--state-path", default=".factory/dispatcher-state/dedup-store.json")
        command.add_argument("--job-log-root", default=".factory/dispatcher-state/job-logs")
        command.add_argument("--workdir-root", default=".factory/dispatcher-state/workdirs")
        command.add_argument("--catalog-path", default="contracts/actors/actor-catalog.v1.json")
        command.add_argument("--backoff-seconds", nargs=2, type=float, default=[60.0, 300.0], metavar=("FIRST", "SECOND"))
        command.add_argument("--poll-seconds", type=float, default=0.2)
        command.add_argument("--start-at-end", action="store_true")
        command.add_argument("--fixture-mode", choices=["success", "crash", "hang", "no-fact"], default="success")
        command.add_argument("--heartbeat-interval-seconds", type=float, default=30.0)
        command.add_argument("--heartbeat-path", default=".factory/dispatcher-state/heartbeat.json")
    return parser


def make_dispatcher(args: argparse.Namespace) -> Dispatcher:
    config = DispatcherConfig(
        topic=args.topic,
        bootstrap_servers=bootstrap_servers(args.bootstrap_servers),
        group_id=args.group_id,
        backoff_seconds=(args.backoff_seconds[0], args.backoff_seconds[1]),
        poll_seconds=args.poll_seconds,
        start_at_end=args.start_at_end,
        state_path=Path(args.state_path),
        catalog_path=Path(args.catalog_path),
        fixture_mode=args.fixture_mode,
        job_log_root=Path(args.job_log_root),
        workdir_root=Path(args.workdir_root),
        heartbeat_interval_seconds=args.heartbeat_interval_seconds,
        heartbeat_path=Path(args.heartbeat_path),
    )
    return Dispatcher(config)


class _DrainController:
    """MP-XX SIGTERM graceful-drain state machine for the dispatcher CLI.

    First SIGTERM: enter draining — the poll loop stops scheduling new work
    while any job currently inside ``execute_record()`` finishes its natural
    boundary. Second SIGTERM while draining: operator emergency override —
    restore the default handler and re-raise so the process terminates
    immediately with a non-zero exit instead of hanging.
    """

    def __init__(self, dispatcher: Dispatcher) -> None:
        self._dispatcher = dispatcher
        self._draining = False
        self._forced = False

    @property
    def draining(self) -> bool:
        return self._draining

    def stop(self) -> bool:
        return self._draining

    def install(self) -> None:
        signal.signal(signal.SIGTERM, self._on_sigterm)

    def _on_sigterm(self, signum: int, frame: object) -> None:
        if self._draining:
            # Second SIGTERM: emergency-stop path. Re-raise through the
            # default disposition so the process dies immediately (non-zero).
            self._forced = True
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            os.kill(os.getpid(), signal.SIGTERM)
            return
        self._draining = True
        active_job = self._dispatcher.heartbeat.active_job_id
        self._dispatcher.log(
            "drain-started",
            signal="SIGTERM",
            job_active=active_job is not None,
            active_job_id=active_job,
        )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "check":
            catalog = load_actor_catalog(args.catalog_path)
            check_docker_available()
            print(f"catalog-ok actors={len(catalog.actors)} docker-ok")
            return 0
        dispatcher = make_dispatcher(args)
        drain = _DrainController(dispatcher)
        drain.install()
        try:
            dispatcher.run_forever(stop=drain.stop)
        finally:
            dispatcher.close()
        if drain.draining:
            dispatcher.log("drain-completed", exit_code=0)
        return 0
    except KeyboardInterrupt:
        print("dispatcher-cli: interrupted", file=sys.stderr)
        return 130
    except (DispatcherError, ActorCatalogError, DispatcherStoreError, DockerUnavailableError) as error:
        print(f"dispatcher-cli: error: {error}", file=sys.stderr)
        return 70


if __name__ == "__main__":
    raise SystemExit(main())
