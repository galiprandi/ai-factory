"""One-shot enqueue of the 10 stress-round mobile pitches as intake submissions.

Publishes ai_factory.intake.submitted.v1 events in filename order to the
operational topic. Idempotence note: running twice double-enqueues — the
script is a one-shot operator action, not a service.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ai_factory_events import EventPublisher, construct_event  # noqa: E402

INTAKE_TYPE = "ai_factory.intake.submitted.v1"
SOURCE = "urn:ai-factory:producer:stress-mobile-round"
PITCH_DIR = Path(__file__).resolve().parents[2] / ".factory" / "pitches" / "stress-mobile"


def main() -> int:
    topic = sys.argv[1] if len(sys.argv) > 1 else "ai-factory.events.v1"
    pitches = sorted(PITCH_DIR.glob("*.md"))
    if len(pitches) != 10:
        print(f"expected 10 pitches, found {len(pitches)}", file=sys.stderr)
        return 1
    published = []
    with EventPublisher(topic=topic, client_id="stress-round-enqueue") as publisher:
        for path in pitches:
            work_text = path.read_text(encoding="utf-8")
            title = work_text.splitlines()[0].lstrip("# ").strip()
            event = construct_event(
                type=INTAKE_TYPE,
                source=SOURCE,
                actor="urn:ai-factory:actor:human.stress-round-operator",
                subject=f"stress-mobile/{path.stem}",
                data={
                    "title": title,
                    "work_text": work_text,
                    "target_repository": "galiprandi/sudoku",
                    "base_branch": "main",
                },
            )
            delivery = publisher.publish(event)
            published.append({"pitch": path.name, "event_id": event["id"], "delivered": bool(delivery)})
            print(f"enqueued {path.name}: {event['id'][:8]} delivered={bool(delivery)}")
    print(json.dumps({"total": len(published), "all_delivered": all(p["delivered"] for p in published)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
