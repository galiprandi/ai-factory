"""Operator pacer: re-enqueue stress-round features one at a time.

Watches sudoku merged PRs; when the factory is idle (no open AI-factory PRs
and no active goose containers), submits the next pending pitch. Ordering
encodes dependencies. Operator tooling outside the factory — does not
modify factory machinery.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ai_factory_events import EventPublisher, construct_event  # noqa: E402

INTAKE_TYPE = "ai_factory.intake.submitted.v1"
SOURCE = "urn:ai-factory:producer:stress-pacer"
PITCH_DIR = Path(__file__).resolve().parents[2] / ".factory" / "pitches" / "stress-mobile"
STATE = Path("/tmp/stress-pacer-state.json")

ORDER = [
    "02-difficulty-selection.md",
    "05-smart-highlighting.md",
    "06-undo-redo.md",
    "07-auto-notes.md",
    "08-hints.md",
    "04-persistence.md",
    "09-statistics.md",
    "10-dark-mode.md",
]

POLL = 60


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip()


def factory_idle():
    # Ancient experiment PRs stay open forever, so total open-PR count is
    # useless as an idle signal. Idle = no active actor containers plus
    # dispatcher log silent for 4 minutes (covers inter-job gaps).
    containers = sh("docker ps --format '{{.Names}}' | grep -c 'ai-factory-job' || true")
    log_idle = sh("find .factory/dispatcher-state/stress-mobile/dispatcher.log -mmin +4 | wc -l")
    return containers in ("0", "") and log_idle.strip() == "1"


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"enqueued": [], "terminal": False}


def save_state(s):
    STATE.write_text(json.dumps(s, indent=1))


def main():
    state = load_state()
    with EventPublisher(topic="ai-factory.events.v1", client_id="stress-pacer") as publisher:
        while True:
            remaining = [p for p in ORDER if p not in state["enqueued"]]
            if not remaining:
                print("pacer: all features enqueued; exiting", flush=True)
                return 0
            if factory_idle():
                nxt = remaining[0]
                work_text = (PITCH_DIR / nxt).read_text(encoding="utf-8")
                title = work_text.splitlines()[0].lstrip("# ").strip()
                event = construct_event(
                    type=INTAKE_TYPE,
                    source=SOURCE,
                    actor="urn:ai-factory:actor:human.operator-pacer",
                    subject=f"stress-mobile-reentry/{nxt[:-3]}",
                    data={
                        "title": title + " (re-entry)",
                        "work_text": work_text,
                        "target_repository": "galiprandi/sudoku",
                        "base_branch": "main",
                    },
                )
                publisher.publish(event)
                state["enqueued"].append(nxt)
                save_state(state)
                print(f"pacer: enqueued {nxt} ({event['id'][:8]})", flush=True)
            time.sleep(POLL)


if __name__ == "__main__":
    sys.exit(main())
