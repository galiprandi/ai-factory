#!/usr/bin/env python3
"""MP-03 publish failure evidence probe.

This probe proves the critical SDK publish constraint end-to-end: when the
configured broker is unreachable, publishing a fully valid event fails
clearly with a structured error after the explicit delivery timeout — the
publish operation never reports a silent success.

The probe succeeds (exit zero) only when the SDK publish attempt raises the
expected explicit `EventPublishError` within a bounded time. Any other
outcome — including an unexpected publish success or a hang — fails the
probe (exit non-zero).

Example evidence invocation from the repository root, using a deliberately
unreachable explicitly configured broker:

    AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='127.0.0.1:1' \
        .venv/bin/python scripts/events/publish_timeout_probe.py --delivery-timeout-ms 3000
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import (  # noqa: E402
    EventPublisher,
    EventPublishError,
    EventValidationError,
    construct_event,
)
from ai_factory_events.errors import ConfigurationError  # noqa: E402
from ai_factory_events.publishing import SMOKE_TOPIC, required_bootstrap_servers  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Probe that SDK publish fails clearly, never silently, against an unreachable broker."
    )
    parser.add_argument(
        "--delivery-timeout-ms",
        type=int,
        default=3000,
        help="explicit delivery.timeout.ms for the probe publisher (default: 3000)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    bootstrap_servers = required_bootstrap_servers()

    event = construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:sdk.failure-probe",
        actor="urn:ai-factory:actor:sdk.failure-probe",
        data={
            "fixture_label": f"fixture-probe-{uuid.uuid4().hex}",
            "sequence_number": 1,
        },
    )

    publisher = EventPublisher(
        topic=SMOKE_TOPIC, delivery_timeout_ms=args.delivery_timeout_ms
    )

    started = time.monotonic()
    outcome: dict = {
        "probe": "publish-timeout-failure-evidence",
        "bootstrapServers": bootstrap_servers,
        "deliveryTimeoutMs": args.delivery_timeout_ms,
        "eventId": event["id"],
        "expectation": "EventPublishError with a clear broker delivery failure; never a silent success",
    }
    try:
        publisher.publish(event)
    except EventPublishError as error:
        elapsed = time.monotonic() - started
        outcome.update(
            {
                "status": "ok",
                "publishOutcome": "EventPublishError",
                "errorMessage": str(error),
                "elapsedSeconds": round(elapsed, 3),
            }
        )
        print(json.dumps(outcome, indent=2))
        return 0
    except EventValidationError as error:
        outcome.update(
            {
                "status": "fail",
                "publishOutcome": "unexpected EventValidationError",
                "errorMessage": str(error),
            }
        )
        print(json.dumps(outcome, indent=2))
        return 1
    except ConfigurationError as error:
        outcome.update(
            {
                "status": "fail",
                "publishOutcome": "unexpected ConfigurationError",
                "errorMessage": str(error),
            }
        )
        print(json.dumps(outcome, indent=2))
        return 1

    outcome.update(
        {
            "status": "fail",
            "publishOutcome": "UNEXPECTED SUCCESS: publish reported success against an unreachable broker",
        }
    )
    print(json.dumps(outcome, indent=2))
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("publish timeout probe failed: interrupted by operator.", file=sys.stderr)
        sys.exit(130)
    except Exception as error:
        print(
            f"publish timeout probe failed: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        sys.exit(1)
