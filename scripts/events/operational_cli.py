#!/usr/bin/env python3
"""AI factory operational observability CLI.

Exactly two modes exist: ``live`` and ``range``.  Both modes are thin renderers
over ``ai_factory_events.operational``.  Before rendering they perform the
projection catch-up process (finite retained-bus replay with overlap
verification); all query semantics live in the SDK, not here.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events.errors import EventSdkError  # noqa: E402
from ai_factory_events.operational import (  # noqa: E402
    DEFAULT_DATABASE,
    get_chain,
    in_flight,
    query_range,
    update_projection,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2


def _compact(result: dict, *, drilldown: str | None = None) -> dict:
    if drilldown is None:
        # The default text surface remains high-level. Full event payloads,
        # including verbatim protocol metadata, are returned by drill-down.
        result = dict(result)
        result["chains"] = {
            key: {k: v for k, v in chain.items() if k != "events"}
            for key, chain in result.get("chains", {}).items()
        }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="operational-cli",
        description="Observe the AI factory through its persistent bus-derived projection.",
    )
    parser.add_argument("--database", default=DEFAULT_DATABASE, help="projection SQLite path")
    parser.add_argument("--timeout-seconds", type=float, default=30.0, help="finite replay timeout")
    sub = parser.add_subparsers(dest="mode", required=True)

    live = sub.add_parser("live", help="show work currently in flight according to bus facts")
    live.add_argument("--chain", help="drill down into one correlation chain")

    rng = sub.add_parser("range", help="show operational history in a UTC date/time range")
    rng.add_argument("--start", help="inclusive ISO-8601 UTC start")
    rng.add_argument("--end", help="inclusive ISO-8601 UTC end")
    rng.add_argument("--chain", help="drill down into one correlation chain")

    args = parser.parse_args(argv)
    try:
        update_projection(
            args.database,
            replay_kwargs={"timeout_seconds": args.timeout_seconds},
        )
        if args.mode == "live":
            result = in_flight(args.database)
        else:
            result = query_range(args.database, start=args.start, end=args.end)
        drilldown = getattr(args, "chain", None)
        if drilldown:
            chain = get_chain(args.database, drilldown)
            result = {
                "mode": args.mode,
                "chain": chain,
                "not_found": chain is None,
                "visibility_note": result.get("visibility_note"),
            }
        else:
            result = {"mode": args.mode, **_compact(result)}
        json.dump(result, sys.stdout, indent=2, sort_keys=True, ensure_ascii=False)
        sys.stdout.write("\n")
        return EXIT_OK
    except EventSdkError as error:
        print(f"operational-cli: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
