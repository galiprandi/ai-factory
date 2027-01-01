"""Host-side model-capacity probe for actor job preflight.

Incident fix (job chain 1c613320, 2027-01-01): a builder chain burned its
bounded automated retries on runs destined to fail because the deployed
free-tier provider endpoint/model was not actually serving — both attempts
exited 0 clean after consuming 23 minutes and 1027 protocol exchanges while
delivering nothing. The image preflight validated container launchability,
but nothing validated that the provider endpoint and model were actually
serving. This module implements the missing validation: one lightweight
chat completion (one token requested) against the same OpenAI-compatible
endpoint, model, and credential material the actor job itself would use.

Deliberate constraints:

- The probe runs host-side. The credential is read from the same host-side
  materialized path the catalog mount already references; it is transmitted
  only as an Authorization bearer header and is never logged, embedded in
  evidence, or written to any job artifact.
- The probe is skipped entirely for actors whose catalog entry does not
  reference an OpenAI-compatible provider mount (for example the echo
  fixture): no mount means no provider dependency to validate.
- Only materialized host files are read. The provider document layout is
  the deployment contract of ``scripts/actors/materialize_goose_openai_compatible.py``;
  absent or malformed material is a probe failure (evidence of incapacity),
  never a silent pass.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from ai_factory_runtime.catalog import ActorEntry

#: Probe network budget. The probe validates cheap incapacity evidence; a
#: slow-or-wedged endpoint is itself evidence of incapacity, so the budget
#: is far below any job timeout and bounded in all cases.
MODEL_PROBE_TIMEOUT_SECONDS = 15.0

#: Distinct human-visible escalation reason for probe exhaustion. Operators
#: must distinguish evidence of provider/model incapacity from ordinary
#: actor retries-exhausted failures at a glance.
PROBE_ESCALATION_REASON = "model probe failed"

_CONFIG_MOUNT_SENTINEL = ".config/goose"
_CREDENTIAL_CONTAINER_PATH = "/run/auth/openai-compatible-credential"


def actor_probe_config(actor: ActorEntry) -> dict[str, str] | None:
    """Resolve the probe configuration for one catalog actor, or None to skip.

    Returns None when the actor's catalog entry does not reference an
    OpenAI-compatible provider mount — no config mount pointing at a goose
    configuration home and no credential mount at the canonical container
    auth path. A missing credential mount while the config mount exists is
    NOT a skip: the entry evidently intends provider use, so the missing
    credential is evidence of incapacity surfaced through ``credential_path``
    being absent, which the probe reports as a failure.
    """

    config_host: str | None = None
    credential_host: str | None = None
    for mount in actor.runtime.auth_mounts:
        if _CONFIG_MOUNT_SENTINEL in mount.container_path:
            config_host = mount.host_path
        if mount.container_path == _CREDENTIAL_CONTAINER_PATH:
            credential_host = mount.host_path
    if config_host is None:
        return None
    return {
        "config_host_dir": str(Path(config_host).expanduser()),
        "credential_host_path": str(Path(credential_host).expanduser()) if credential_host else "",
    }


def _parse_scalar(line: str) -> str | None:
    """Extract ``key: value`` scalar text from one simple YAML line.

    The materialized config is deployment-generated flat YAML. This is not a
    YAML parser; it reads exactly the two keys the materializer emits in
    ``key: value`` form and fails closed on anything ambiguous.
    """

    if ":" not in line:
        return None
    key, _, value = line.partition(":")
    return value.strip().strip("'\"") if key.strip() else None


def _read_provider_material(config_host_dir: str) -> tuple[dict[str, str] | None, str | None]:
    """Read non-secret provider/model configuration. Never reads credentials.

    Returns ``(material, error)``. On success material carries ``base_url``,
    ``model``, and ``provider_name``; on failure error is a bounded,
    credential-free description.
    """

    config_path = Path(config_host_dir) / "config.yaml"
    if not config_path.is_file():
        return None, f"provider config not materialized at {config_path}"
    try:
        lines = config_path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        return None, f"provider config unreadable: {type(error).__name__}"
    provider_name: str | None = None
    model: str | None = None
    in_providers = False
    provider_indent: int | None = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("active_provider:"):
            provider_name = _parse_scalar(stripped)
        elif stripped == "providers:":
            in_providers = True
        elif in_providers and line.startswith("  ") and not line.startswith("    ") and stripped.endswith(":"):
            provider_indent = len(line) - len(line.lstrip())
        elif in_providers and provider_indent is not None and stripped.startswith("model:"):
            indent = len(line) - len(line.lstrip())
            if indent > provider_indent and model is None:
                model = _parse_scalar(stripped)
    if not provider_name:
        return None, "provider config missing active_provider"
    provider_doc_path = Path(config_host_dir) / "custom_providers" / f"{provider_name}.json"
    if not provider_doc_path.is_file():
        return None, f"provider definition not materialized at {provider_doc_path}"
    try:
        document = json.loads(provider_doc_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return None, f"provider definition unreadable: {type(error).__name__}"
    if not isinstance(document, dict) or document.get("engine") != "openai":
        return None, "provider definition is not an OpenAI-compatible engine"
    base_url = document.get("base_url")
    if not isinstance(base_url, str) or not base_url.startswith(("http://", "https://")):
        return None, "provider definition missing a valid base_url"
    if not model:
        models = document.get("models")
        if isinstance(models, list) and models and isinstance(models[0], dict):
            candidate = models[0].get("name")
            model = candidate if isinstance(candidate, str) else None
    if not model:
        return None, "no model name materialized in provider config"
    return {"base_url": base_url, "model": model, "provider_name": provider_name}, None


def probe_model_capacity(actor: ActorEntry, *, timeout_seconds: float = MODEL_PROBE_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Run one bounded host-side model-capacity probe for the actor.

    Returns structured, credential-free evidence with a boolean ``ok``:

    - ``skipped`` probes (actors without a provider mount) report ok=True
      with ``skipped=True`` — there is no provider dependency to validate.
    - Transport failure, non-2xx provider responses, missing material, and
      obviously broken bodies (empty content or zero-usage responses) all
      report ok=False with a bounded ``error`` classification. The endpoint
      URL and any credential bytes are never included in the evidence.
    """

    config = actor_probe_config(actor)
    if config is None:
        return {"ok": True, "skipped": True, "reason": "actor has no OpenAI-compatible provider mount"}
    evidence: dict[str, Any] = {"ok": False, "skipped": False}
    material, error = _read_provider_material(config["config_host_dir"])
    if material is None:
        evidence["error"] = error
        return evidence
    evidence["model"] = material["model"]
    evidence["provider_name"] = material["provider_name"]
    credential_path = config["credential_host_path"]
    if not credential_path or not Path(credential_path).is_file():
        evidence["error"] = "credential material absent at the catalog-referenced host path"
        return evidence
    try:
        credential = Path(credential_path).read_bytes().strip()
    except OSError as read_error:
        evidence["error"] = f"credential material unreadable: {type(read_error).__name__}"
        return evidence
    if len(credential) < 8:
        evidence["error"] = "credential material absent or implausibly short"
        return evidence

    # The materialized base_url is operator deployment data: the documented
    # materialization examples pass the full chat-completions URL while some
    # deployments configure the API base. Accept both shapes rather than
    # doubling the suffix.
    base = material["base_url"].rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
    body = json.dumps(
        {
            "model": material["model"],
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 1,
            "stream": False,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            # The credential is transmitted exactly once, as the bearer
            # header, and exists only inside this request object. It is
            # never logged and never copied into evidence.
            "Authorization": "Bearer " + credential.decode("utf-8", errors="replace"),
        },
    )
    status: int | None = None
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            status = int(response.status)
            payload = response.read(65536)
    except urllib.error.HTTPError as http_error:
        evidence["error"] = f"provider returned HTTP {http_error.code}"
        evidence["http_status"] = http_error.code
        return evidence
    except (urllib.error.URLError, OSError, socket.timeout) as transport_error:
        evidence["error"] = f"probe transport failure: {type(transport_error).__name__}"
        return evidence
    evidence["http_status"] = status
    if status is None or not (200 <= status < 300):
        evidence["error"] = f"provider returned HTTP {status}"
        return evidence
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        evidence["error"] = "probe response body is not valid JSON"
        return evidence
    if not isinstance(document, dict):
        evidence["error"] = "probe response body is not an object"
        return evidence
    usage = document.get("usage")
    if not isinstance(usage, dict) or not any(
        isinstance(usage.get(key), (int, float)) and usage.get(key) > 0
        for key in ("total_tokens", "completion_tokens", "prompt_tokens")
    ):
        evidence["error"] = "probe response carries zero or absent usage; model is not measurably serving"
        return evidence
    choices = document.get("choices")
    empty = True
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message")
            if isinstance(message, dict) and message.get("content"):
                empty = False
    if empty and not any(
        isinstance(usage.get(key), (int, float)) and usage.get(key) > 0 for key in ("completion_tokens",)
    ):
        evidence["error"] = "probe response is an empty body with zero completion; model is not serving"
        return evidence
    evidence["ok"] = True
    evidence["usage"] = {
        key: usage[key]
        for key in ("total_tokens", "completion_tokens", "prompt_tokens")
        if isinstance(usage.get(key), (int, float))
    }
    return evidence
