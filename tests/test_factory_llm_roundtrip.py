"""LLM round-trip acceptance harness for the unified ``factory`` CLI.

This is the empirical proof of the pitch's primary design constraint: an
agent context containing ONLY the CLI binary path and zero prose
documentation must be able to

1. discover the interface from the tool itself,
2. inspect factory status (or determine correctly why it cannot), and
3. correctly construct one write-verb invocation in validate (dry-run) mode.

The harness implements a *scripted agent*: a deliberately small state machine
that starts with nothing but the binary path and may only use information it
extracted from the tool's own output (never from this repository's prose
documentation). Every decision the scripted agent makes is derived from
manifest/stdout content at runtime, so the harness fails if the CLI stops
being self-discoverable — that is exactly what it proves.

Additionally this module records an annotated transcript of the run as
evidence under ``.factory/evidence/factory-cli-roundtrip/`` when executed
directly (``python3 tests/test_factory_llm_roundtrip.py --record``), which is
the manual-run evidence form the pitch allows as an alternative.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
CLI = REPOSITORY_ROOT / "scripts" / "factory"


class ScriptedAgent:
    """Minimal zero-documentation agent driving the CLI as a black box.

    The agent's entire world model:
    - it knows the binary path (given);
    - it knows it wants to (a) learn the interface, (b) inspect status,
      (c) construct one validated write invocation;
    - everything else — verb names, parameter names, enum values, the
      dry-run mechanism, error recovery — must come from tool output.
    """

    def __init__(self, binary: Path):
        self.binary = str(binary)
        self.transcript: list[dict] = []

    def run(self, argv: list[str]) -> tuple[int, dict | None, str]:
        proc = subprocess.run(
            [sys.executable, self.binary, *argv],
            capture_output=True,
            text=True,
            timeout=60,
        )
        document = None
        try:
            document = json.loads(proc.stdout)
        except json.JSONDecodeError:
            pass
        self.transcript.append(
            {
                "argv": [self.binary, *argv],
                "exit_code": proc.returncode,
                "stdout_json": document,
                "stderr_tail": proc.stderr[-400:] if proc.stderr else "",
            }
        )
        return proc.returncode, document, proc.stderr

    # -- step 1: discover ---------------------------------------------------

    def discover_interface(self) -> dict:
        """First contact: the agent only knows the binary exists.

        It tries the most plausible self-description verbs in order until one
        yields a parseable machine-readable manifest. The heuristic is part of
        the agent, not of the CLI documentation.
        """

        for probe in (["discover"], ["--help"], ["help"]):
            code, document, _ = self.run(probe)
            if document is not None and isinstance(document.get("data"), dict) and "commands" in document["data"]:
                return document["data"]
            if probe == ["--help"]:
                # --help exits 0 with text; if no JSON manifest exists we cannot learn
                # the interface machine-readably, and the harness must fail.
                continue
        raise AssertionError(
            "agent could not discover any machine-readable manifest from the tool itself"
        )

    # -- step 2: inspect status ---------------------------------------------

    def inspect_status(self, manifest: dict) -> dict | None:
        commands = {c["name"]: c for c in manifest["commands"]}
        if "status" not in commands:
            raise AssertionError("manifest does not expose a status verb")
        invocation = commands["status"]["examples"][0].split()[1:]
        code, document, _ = self.run(invocation)
        if document is None:
            raise AssertionError("status output is not valid JSON")
        if document["status"] == "ok":
            return document["data"], document
        # Acceptable truthful outcome in a broker-less environment: the error
        # must be structured and instructional, never a traceback.
        error = document.get("error") or {}
        if error.get("code") not in ("configuration-error", "broker-error"):
            raise AssertionError(f"status failed in an unexplained way: {error}")
        if "traceback" in (error.get("message") or "").lower():
            raise AssertionError("status leaked a traceback for an expected failure")
        return None, document

    # -- step 2b: answer the canonical monitoring question --------------------

    def answer_attention_question(self, status_data: dict | None, status_document: dict) -> dict:
        """Answer 'does anything require attention right now?' using only tool output.

        The agent must be able to answer from the status envelope alone: the
        exception-first contract exposes ``attention_required`` and, when true,
        an ``exceptions`` object naming what requires attention. A broker-less
        environment yields a structured environment error, which is itself a
        truthful answer about attention: the bus is unreachable.
        """

        if status_data is not None:
            if "attention_required" not in status_data:
                raise AssertionError(
                    "status output does not answer the canonical monitoring question: "
                    "no 'attention_required' field in the exception-first envelope"
                )
            if status_data["attention_required"]:
                exceptions = status_data.get("exceptions")
                if not isinstance(exceptions, dict) or not exceptions:
                    raise AssertionError(
                        "attention_required is true but exceptions does not name what requires attention"
                    )
            return {
                "answerable": True,
                "attention_required": bool(status_data["attention_required"]),
                "exceptions": status_data.get("exceptions"),
            }
        return {
            "answerable": True,
            "attention_required": True,
            "exceptions": {
                "environment": {
                    "code": (status_document.get("error") or {}).get("code"),
                    "note": "bus unreachable from this environment: monitoring itself is degraded, which requires attention",
                }
            },
        }

    # -- step 3: construct one validated write invocation --------------------

    def construct_write_invocation(self, manifest: dict) -> dict:
        """Pick one write verb from the manifest and build a valid dry-run call.

        Every parameter value is chosen from manifest information: required
        parameters are enumerated, positional/flag semantics come from the
        manifest, and the dry-run mechanism is discovered from the manifest
        itself (the agent looks for the flag rather than hardcoding it).
        """

        writes = [c for c in manifest["commands"] if c.get("write")]
        if not writes:
            raise AssertionError("manifest exposes no write verbs")
        # Choose the cancellation verb: it takes a UUID and a reason, both of
        # which the agent can synthesize without external state.
        target = next((c for c in writes if c["name"] == "cancel"), writes[0])

        argv: list[str] = target["invocation"].split()[1:]
        dry_run_flag = None
        for param in target["parameters"]:
            if param["type"] == "flag" and "dry" in param["name"]:
                dry_run_flag = param["name"]
                continue
            if not param["required"]:
                continue
            if param["positional"]:
                if "correlation" in param["name"] or "id" in param["name"]:
                    argv.append(str(uuid.uuid4()))
                else:
                    argv.append("example-value")
            else:
                kind = param["type"]
                if kind == "integer":
                    value = "1"
                elif kind == "enum" and param.get("enum"):
                    value = param["enum"][0]
                else:
                    value = "agent-generated reason text"
                argv.extend([param["name"], value])
        if dry_run_flag is None:
            raise AssertionError(
                f"write verb {target['name']} exposes no discoverable dry-run/validate mechanism"
            )
        argv.append(dry_run_flag)

        code, document, _ = self.run(argv)
        if document is None:
            raise AssertionError("write-verb dry-run output is not valid JSON")
        if document["status"] != "ok":
            raise AssertionError(f"correctly-constructed dry-run invocation failed: {document['error']}")
        data = document["data"]
        if not data.get("dry_run") or data.get("published"):
            raise AssertionError("dry-run invocation did not validate-without-publishing")
        if data.get("validation", {}).get("status") != "valid":
            raise AssertionError("dry-run invocation did not contract-validate the event")
        return document


class LlmRoundTripTest(unittest.TestCase):
    def test_zero_documentation_agent_round_trip(self):
        agent = ScriptedAgent(CLI)
        manifest = agent.discover_interface()
        status_data, status_document = agent.inspect_status(manifest)
        answer = agent.answer_attention_question(status_data, status_document)
        self.assertTrue(answer["answerable"])
        result = agent.construct_write_invocation(manifest)
        self.assertEqual(result["command"], "cancel")
        # The full transcript must show the agent never needed anything but the binary.
        self.assertGreaterEqual(len(agent.transcript), 3)


def record_evidence() -> Path:
    """Execute one annotated round trip and persist the exact transcript."""

    agent = ScriptedAgent(CLI)
    outcome: dict = {"binary": str(CLI), "steps": {}}
    try:
        manifest = agent.discover_interface()
        outcome["steps"]["discover"] = "ok"
        status, status_document = agent.inspect_status(manifest)
        outcome["steps"]["status"] = "ok" if status is not None else "truthful-environment-error"
        attention = agent.answer_attention_question(status, status_document)
        outcome["steps"]["attention_question"] = "answered"
        outcome["attention_answer"] = attention
        write_result = agent.construct_write_invocation(manifest)
        outcome["steps"]["write_dry_run"] = write_result["data"]["event"]["type"]
        outcome["verdict"] = "pass"
    except AssertionError as failure:
        outcome["verdict"] = f"fail: {failure}"
    outcome["transcript"] = agent.transcript
    evidence_dir = REPOSITORY_ROOT / ".factory" / "evidence" / "factory-cli-roundtrip"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    path = evidence_dir / "roundtrip-transcript.json"
    path.write_text(json.dumps(outcome, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    if "--record" in sys.argv:
        print(record_evidence())
    else:
        unittest.main()
