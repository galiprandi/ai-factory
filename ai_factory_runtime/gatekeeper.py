"""MP-25 intake-gatekeeper lifecycle support.

Everything in this module is deterministic machinery: acquisition of the
repository state, cheap mechanical intake checks, verdict-artifact validation,
and construction of the mechanically transposed ``pitch.approved`` text used
by the existing build chain. Semantic buildability judgment exists only inside
the gatekeeper agent container. The module never rewrites or improves the
submitted work text: the positive-path pitch payload is exactly the routing
frontmatter required by the pre-existing builder contract followed by the
submission text byte-for-byte.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_factory_github import PatSecret, prepare_workdir, scan_workdir_for_credentials
from ai_factory_runtime.routing import RoutingBlockError, parse_routing_block

CONTAINER_INTAKE_DIR = "/work"
VERDICT_FILENAME = "verdict.json"
SUBMISSION_FILENAME = "submission.txt"
MECHANICAL_REPORT_FILENAME = "mechanical-report.json"
REPO_SUBDIR = "repo"

INTAKE_SUBMITTED = "ai_factory.intake.submitted.v1"
INTAKE_VERDICT_RECORDED = "ai_factory.intake.verdict_recorded.v1"
PITCH_APPROVED = "ai_factory.pitch.approved.v1"


class GatekeeperError(RuntimeError):
    """A mechanical gatekeeper-lifecycle failure. Always pre-redacted, never semantic."""


@dataclass
class GatekeeperContext:
    """Per-job intake state shared between dispatcher and runtime."""

    workdir: Path
    repository: str
    base_branch: str
    base_commit: str
    submission_event: dict[str, Any]
    mechanical_report: dict[str, Any]
    prepare_receipt: dict[str, Any]
    prompt: str = ""


_PATH_REFERENCE_RE = re.compile(
    r"(?<![\w./-])([A-Za-z0-9_][A-Za-z0-9_.-]*/[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})(?![\w/-])"
)
_EXISTING_HINT_RE = re.compile(r"\b(existing|modify|update|edit|change|refactor|inspect|in|inside|from)\b", re.IGNORECASE)
_CREATION_HINT_RE = re.compile(r"\b(create|add|introduce|new|write|generate)\b", re.IGNORECASE)
_POSITIVE_FILE_CHANGE_REQUIREMENT_RE = re.compile(
    r"\b(?:exactly|at least)\s+(?:one|two|three|four|five|six|seven|eight|nine|ten)\s+files?\s+must\s+change\b",
    re.IGNORECASE,
)
_ZERO_FILE_CHANGE_PERMISSION_RE = re.compile(r"\b(?:zero files may change|no files? may change)\b", re.IGNORECASE)

# These phrases are intention/value/priority judgments, not buildability
# judgments. The deterministic validator rejects verdict artifacts containing
# them so a semantic agent cannot smuggle product-merit custody into intake.
_INTENTION_JUDGMENT_PATTERNS = (
    re.compile(r"\bnot worth (building|doing|implementing)\b", re.IGNORECASE),
    re.compile(r"\bworthless\b", re.IGNORECASE),
    re.compile(r"\blow[- ]value\b", re.IGNORECASE),
    re.compile(r"\bhigh[- ]value\b", re.IGNORECASE),
    re.compile(r"\blow priority\b", re.IGNORECASE),
    re.compile(r"\bhigh priority\b", re.IGNORECASE),
    re.compile(r"\bshould not be built\b", re.IGNORECASE),
    re.compile(r"\bmust not be built\b", re.IGNORECASE),
    re.compile(r"\bbad product\b", re.IGNORECASE),
    re.compile(r"\bproduct merit\b", re.IGNORECASE),
)


def extract_explicit_path_references(work_text: str) -> list[dict[str, Any]]:
    """Extract high-precision repo-relative file references and existence assumptions.

    The extractor is deliberately conservative: only slash-containing tokens
    with a file extension count. Creation language downgrades the assumption
    to ``unknown`` so requests to create new files are never rejected merely
    because the file is absent. Explicit existing/modify/update language marks
    an ``existing`` assumption; only those references can become hard mechanical
    failures when absent.
    """

    references: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in _PATH_REFERENCE_RE.finditer(work_text):
        path = match.group(1).strip("`'\".,:;()[]{}")
        if not path or path.startswith("/") or ".." in path.split("/") or path in seen:
            continue
        seen.add(path)
        window = work_text[max(0, match.start() - 90) : min(len(work_text), match.end() + 30)].lower()
        assumption = "existing" if _EXISTING_HINT_RE.search(window) else "unknown"
        if _CREATION_HINT_RE.search(window):
            assumption = "unknown"
        references.append({"path": path, "exists": False, "assumption": assumption})
    return references


def mechanical_intake_report(*, work_text: str, repo_root: Path, routing_error: str | None = None) -> dict[str, Any]:
    """Run cheap deterministic intake checks against a checked-out repository."""

    references = extract_explicit_path_references(work_text)
    hard_failures: list[str] = []
    for reference in references:
        relative = Path(reference["path"])
        exists = (repo_root / relative).is_file() or (repo_root / relative).is_dir()
        reference["exists"] = bool(exists)
        if reference["assumption"] == "existing" and not exists:
            hard_failures.append(f"existing-reference-missing:{reference['path']}")
    # High-precision internal contradiction checks only. Natural-language
    # contradiction generally needs semantic judgment; deterministic rejection
    # is reserved for mutually impossible explicit cardinality constraints.
    if _POSITIVE_FILE_CHANGE_REQUIREMENT_RE.search(work_text) and _ZERO_FILE_CHANGE_PERMISSION_RE.search(work_text):
        hard_failures.append("internal-contradiction:positive-file-change-requirement-conflicts-with-zero-file-change-permission")
    if routing_error is not None:
        hard_failures.append(f"routing-invalid:{routing_error}")
    return {
        "input_characters": len(work_text),
        "explicit_references": references,
        "hard_failures": hard_failures,
    }


def validate_verdict_artifact(
    document: Any,
    *,
    expected_submission_id: str,
    expected_base_commit: str,
) -> tuple[bool, str]:
    """Mechanically validate the gatekeeper agent's verdict artifact.

    The artifact must be schema-shaped, non-empty, causally bound to both the
    submission id and inspected base commit, and must not contain intention,
    value, priority, or product-merit judgment language. Semantic quality of
    feedback is not judged here; shape and jurisdiction are.
    """

    if not isinstance(document, dict):
        return False, "verdict artifact is not a JSON object"
    allowed = {"verdict", "summary", "feedback", "reviewed_submission_id", "base_commit"}
    unknown = sorted(set(document) - allowed)
    if unknown:
        return False, f"verdict artifact carries unknown fields: {', '.join(unknown)}"
    missing = sorted(allowed - set(document))
    if missing:
        return False, f"verdict artifact misses required fields: {', '.join(missing)}"
    if document["verdict"] not in ("buildable", "not-buildable", "uncertain"):
        return False, f"verdict must be buildable, not-buildable, or uncertain; got {document['verdict']!r}"
    if not isinstance(document["summary"], str) or not document["summary"].strip():
        return False, "summary must be a non-empty string"
    if document["reviewed_submission_id"] != expected_submission_id:
        return False, "verdict is not causally bound to the reviewed submission id"
    if document["base_commit"] != expected_base_commit:
        return False, "verdict is not causally bound to the inspected base commit"
    feedback = document["feedback"]
    if not isinstance(feedback, list):
        return False, "feedback must be an array"
    if document["verdict"] in ("not-buildable", "uncertain") and not feedback:
        return False, "negative and uncertain verdicts require at least one structured feedback item"
    allowed_kinds = {
        "missing-requirement",
        "repo-mismatch",
        "contradiction",
        "ambiguity",
        "mechanical-mismatch",
        "uncertainty",
        "positive-evidence",
    }
    for index, item in enumerate(feedback):
        if not isinstance(item, dict):
            return False, f"feedback item {index} is not an object"
        unknown_item = sorted(set(item) - {"kind", "message", "action", "target"})
        if unknown_item:
            return False, f"feedback item {index} carries unknown fields: {', '.join(unknown_item)}"
        for key in ("kind", "message", "action"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                return False, f"feedback item {index} field {key!r} must be a non-empty string"
        if item["kind"] not in allowed_kinds:
            return False, f"feedback item {index} kind is not machine-actionable: {item['kind']!r}"
        if "target" in item and (not isinstance(item["target"], str) or not item["target"].strip()):
            return False, f"feedback item {index} target must be a non-empty string when present"
    combined = "\n".join(
        [str(document["summary"])]
        + [str(item.get("message", "")) + "\n" + str(item.get("action", "")) for item in feedback if isinstance(item, dict)]
    )
    for pattern in _INTENTION_JUDGMENT_PATTERNS:
        if pattern.search(combined):
            return False, f"verdict contains prohibited intention/value/priority judgment language matching {pattern.pattern!r}"
    return True, ""


def read_verdict_artifact(workdir: Path) -> tuple[Any | None, str]:
    """Read the agent-written verdict artifact. Returns ``(document, error)``."""

    path = Path(workdir) / VERDICT_FILENAME
    if not path.is_file():
        return None, f"verdict artifact {VERDICT_FILENAME} absent from the intake output location"
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as error:
        return None, f"verdict artifact unreadable: {error}"
    try:
        return json.loads(raw), ""
    except json.JSONDecodeError as error:
        return None, f"verdict artifact is not valid JSON: {error}"


def build_pitch_text_from_submission(data: dict[str, Any]) -> str:
    """Mechanically transpose intake metadata plus verbatim text for the existing builder.

    This is packaging, not semantic rewriting: the routing frontmatter is built
    only from structured submission metadata already present in the intake
    event, then exactly one blank line and the original ``work_text`` bytes are
    appended unchanged.
    """

    return (
        "---\n"
        f"target_repository: {data['target_repository']}\n"
        f"base_branch: {data['base_branch']}\n"
        "---\n\n"
        + str(data["work_text"])
    )


def _git_text(args: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=30, check=False)


def prepare_gatekeeper_input(
    *,
    triggering_event: dict[str, Any],
    job_id: str,
    workdir_root: Path,
    secret: PatSecret,
) -> GatekeeperContext:
    """Acquire repository state and package deterministic intake evidence.

    The target repository is cloned through the credentialed adapter, checked
    out at the declared base branch when it exists, scanned credential-free,
    and packaged with the verbatim submission text plus the deterministic
    mechanical report. Base-branch absence and invalid routing are objective
    hard failures represented in the mechanical report rather than semantic
    judgment.
    """

    data = triggering_event.get("data", {})
    required = ("title", "work_text", "target_repository", "base_branch")
    missing = [key for key in required if not isinstance(data.get(key), str) or not data.get(key)]
    if missing:
        raise GatekeeperError(f"intake submission lacks required payload fields: {', '.join(missing)}")
    repository = str(data["target_repository"])
    base_branch = str(data["base_branch"])
    work_text = str(data["work_text"])

    intake_dir = Path(workdir_root) / job_id
    clone_dir = intake_dir / REPO_SUBDIR
    receipt = prepare_workdir(
        repo=repository,
        workdir=clone_dir,
        actor_name="ai-factory-gatekeeper",
        actor_email="ai-factory-gatekeeper@ai-factory.local",
        secret=secret,
    )

    branch_ref = f"origin/{base_branch}"
    verify = _git_text(["git", "rev-parse", "--verify", f"{branch_ref}^{{commit}}"], cwd=clone_dir)
    branch_exists = verify.returncode == 0 and bool(verify.stdout.strip())
    routing_error = None
    try:
        parse_routing_block(build_pitch_text_from_submission(data))
    except RoutingBlockError as error:
        routing_error = str(error)
    if not branch_exists:
        routing_error = (routing_error + "; " if routing_error else "") + f"base branch {base_branch!r} does not exist as {branch_ref}"
    if branch_exists:
        checkout = _git_text(["git", "checkout", "--detach", branch_ref], cwd=clone_dir)
        if checkout.returncode != 0:
            shutil.rmtree(intake_dir, ignore_errors=True)
            raise GatekeeperError(f"cannot checkout declared base branch {base_branch!r}: {checkout.stderr.strip()}")
    base_commit = _git_text(["git", "rev-parse", "HEAD"], cwd=clone_dir).stdout.strip()

    mechanical_report = mechanical_intake_report(work_text=work_text, repo_root=clone_dir, routing_error=routing_error)
    (intake_dir / SUBMISSION_FILENAME).write_text(work_text, encoding="utf-8")
    (intake_dir / MECHANICAL_REPORT_FILENAME).write_text(
        json.dumps(mechanical_report, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    chmod = subprocess.run(
        ["chmod", "-R", "a+rwX", str(intake_dir)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if chmod.returncode != 0:
        shutil.rmtree(intake_dir, ignore_errors=True)
        raise GatekeeperError(f"cannot widen intake workdir permissions for container access: {chmod.stderr.strip()}")
    hits = scan_workdir_for_credentials(intake_dir, secret)
    if hits:
        shutil.rmtree(intake_dir, ignore_errors=True)
        raise GatekeeperError(
            f"credential scan of the packaged intake workdir found token material in {hits}; workdir destroyed, failing closed"
        )

    context = GatekeeperContext(
        workdir=intake_dir,
        repository=repository,
        base_branch=base_branch,
        base_commit=base_commit,
        submission_event=triggering_event,
        mechanical_report=mechanical_report,
        prepare_receipt={**receipt, "base_branch_exists": branch_exists},
    )
    context.prompt = build_gatekeeper_prompt(context)
    return context


def gatekeeper_context_checkpoint(context: GatekeeperContext) -> dict[str, Any]:
    return {
        "workdir": str(context.workdir),
        "repository": context.repository,
        "base_branch": context.base_branch,
        "base_commit": context.base_commit,
        "submission_event": context.submission_event,
        "mechanical_report": context.mechanical_report,
        "prepare_receipt": context.prepare_receipt,
        "prompt": context.prompt,
    }


def gatekeeper_context_from_checkpoint(document: dict[str, Any]) -> GatekeeperContext:
    required = ("workdir", "repository", "base_branch", "base_commit", "submission_event", "mechanical_report", "prepare_receipt")
    missing = [key for key in required if key not in document]
    if missing:
        raise GatekeeperError(f"gatekeeper checkpoint lacks required fields {missing}; cannot recover")
    return GatekeeperContext(
        workdir=Path(str(document["workdir"])),
        repository=str(document["repository"]),
        base_branch=str(document["base_branch"]),
        base_commit=str(document["base_commit"]),
        submission_event=dict(document["submission_event"]),
        mechanical_report=dict(document["mechanical_report"]),
        prepare_receipt=dict(document["prepare_receipt"]),
        prompt=str(document.get("prompt", "")),
    )


def cleanup_gatekeeper_input(context: GatekeeperContext) -> None:
    shutil.rmtree(context.workdir, ignore_errors=True)


GATEKEEPER_PROMPT_TEMPLATE = """You are the AI factory intake gatekeeper agent. You judge ONLY whether submitted work is buildable against the real repository state available in this container.

# Buildability definition (binding)

Buildable means: a competent builder with repository access can execute the work using only engineering judgment, without inventing product decisions.

You must never judge whether the work is worth doing, valuable, high/low priority, desirable, or product-wise correct. Wrong-headed but executable work is buildable. You must never rewrite, improve, or reshape the input. Your only output is a verdict plus feedback.

# Inputs (already mounted for you)

- The verbatim submitted work text: {workdir}/{submission_file}
- Deterministic mechanical intake evidence: {workdir}/{mechanical_file}
- The full target repository state at base commit {base_commit}: {workdir}/{repo_dir}/

# Required judgment procedure

1. Read the submitted work text exactly as written. Do not assume it has a pitch structure; it may be a shaped pitch, a thin story, or arbitrary prose.
2. Inspect the real repository state for referenced modules, files, APIs, tests, and assumptions. The mechanical report is only a starting point; perform semantic verification yourself.
3. Decide exactly one verdict:
   - `buildable`: the stated what/acceptance boundary is concrete enough that a competent builder can execute without inventing product decisions. Missing implementation detail is builder freedom, not rejection.
   - `not-buildable`: the input is hollow, self-contradictory, or contradicts repository reality in a way that makes faithful execution impossible without inventing product decisions.
   - `uncertain`: a genuine judgment call remains after repository inspection. Never coin-flip uncertainty into buildable or not-buildable.
4. For `not-buildable` or `uncertain`, provide specific actionable structured feedback. Say exactly what is missing, what contradicts repository reality, or what must be sharpened. Vague rejection is failure. For `buildable`, feedback may be empty or may contain positive evidence.
5. Every feedback item requires `kind`, `message`, and `action`; `target` is optional. Use kinds: missing-requirement, repo-mismatch, contradiction, ambiguity, mechanical-mismatch, uncertainty, positive-evidence.

# Strictly prohibited

- No intention, value, priority, product-merit, desirability, or worth judgment.
- No rewriting or improving the submitted text.
- No rejection merely because implementation details are unspecified; builders use engineering judgment.
- No network access or credential hunting. Work only inside {workdir}.

# Required output

Before finishing your turn you MUST write a JSON object to exactly this path:

  {workdir}/{verdict_file}

Strict format — no extra keys, no missing keys:

  {{"verdict":"buildable|not-buildable|uncertain","summary":"<specific evidence summary>","feedback":[{{"kind":"repo-mismatch","message":"...","action":"...","target":"optional"}}],"reviewed_submission_id":"{submission_id}","base_commit":"{base_commit}"}}

When the verdict file is written, finish your turn.
"""


def build_gatekeeper_prompt(context: GatekeeperContext) -> str:
    return GATEKEEPER_PROMPT_TEMPLATE.format(
        workdir=CONTAINER_INTAKE_DIR,
        submission_file=SUBMISSION_FILENAME,
        mechanical_file=MECHANICAL_REPORT_FILENAME,
        repo_dir=REPO_SUBDIR,
        verdict_file=VERDICT_FILENAME,
        submission_id=str(context.submission_event["id"]),
        base_commit=context.base_commit,
    )


def feedback_for_hard_failures(report: dict[str, Any]) -> list[dict[str, str]]:
    """Convert objective mechanical hard failures into structured actionable feedback."""

    feedback: list[dict[str, str]] = []
    for failure in report.get("hard_failures", []):
        if failure.startswith("existing-reference-missing:"):
            path = failure.removeprefix("existing-reference-missing:")
            feedback.append(
                {
                    "kind": "repo-mismatch",
                    "message": f"The submission treats {path} as an existing repository path, but it does not exist at the inspected base state.",
                    "action": "Correct the referenced path, or rewrite the submission so it explicitly requests creation of a new path instead of modification of an existing one.",
                    "target": path,
                }
            )
        elif failure.startswith("internal-contradiction:"):
            feedback.append(
                {
                    "kind": "contradiction",
                    "message": "The submission simultaneously requires at least one file to change and permits zero files to change, so no implementation can satisfy both constraints.",
                    "action": "Remove or reconcile the contradictory file-change constraints, then resubmit the sharpened work as a new causally linked intake submission.",
                }
            )
        elif failure.startswith("routing-invalid:"):
            detail = failure.removeprefix("routing-invalid:")
            feedback.append(
                {
                    "kind": "mechanical-mismatch",
                    "message": f"The submission routing metadata cannot be executed by the factory build chain: {detail}",
                    "action": "Correct target_repository and base_branch so they identify a real repository and branch in the syntax required by the factory.",
                }
            )
        else:
            feedback.append(
                {
                    "kind": "mechanical-mismatch",
                    "message": f"Deterministic intake verification failed: {failure}",
                    "action": "Correct the objectively inconsistent submission metadata or repository reference and resubmit.",
                }
            )
    return feedback
