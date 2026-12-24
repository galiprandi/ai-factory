#!/usr/bin/env python3
"""Materialize the host agy OAuth token into a transient runtime-injection file.

The agy harness stores its OAuth material in the host Secret Service keyring.
The factory runtime deliberately knows nothing about keyrings or harness auth
formats: it only bind-mounts a catalog-declared file read-only. This operator
helper is the explicit host-side adaptation seam for validation deployments.
It writes the complete token JSON with mode 0600 and prints only non-secret
metadata. Use a system Python with the dbus bindings installed.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import dbus

SERVICE = "org.freedesktop.secrets"
SERVICE_PATH = "/org/freedesktop/secrets"
ATTRIBUTES = {"service": "gemini", "username": "antigravity"}
DEFAULT_OUTPUT = "~/.config/antigravity/antigravity-oauth-token"


def extract_secret() -> bytes:
    bus = dbus.SessionBus()
    obj = bus.get_object(SERVICE, SERVICE_PATH)
    service = dbus.Interface(obj, "org.freedesktop.Secret.Service")
    _output, session = service.OpenSession("plain", dbus.String("", variant_level=1))
    unlocked, locked = service.SearchItems(ATTRIBUTES)
    items = list(unlocked)
    if locked:
        newly_unlocked, prompt = service.Unlock(locked)
        if str(prompt) not in ("", "/"):
            raise RuntimeError(f"secret-service unlock requires interactive prompt: {prompt}")
        items.extend(newly_unlocked)
    if len(items) != 1:
        raise RuntimeError(f"expected exactly one agy secret-service item, found {len(items)}")
    secrets = service.GetSecrets(dbus.Array(items, signature="o"), session)
    values = list(secrets.values())
    if len(values) != 1:
        raise RuntimeError(f"expected exactly one agy secret payload, found {len(values)}")
    _session_path, _iv, secret, content_type = values[0]
    if str(content_type) != "text/plain":
        raise RuntimeError(f"unexpected agy secret content type: {content_type}")
    return bytes(secret)


def validate_token_document(raw: bytes) -> dict[str, Any]:
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("agy secret payload is not valid UTF-8 JSON") from exc
    token = document.get("token")
    if not isinstance(document, dict) or not isinstance(token, dict):
        raise RuntimeError("agy secret payload does not have the expected object shape")
    for key in ("access_token", "refresh_token", "expiry"):
        if not isinstance(token.get(key), str) or not token[key]:
            raise RuntimeError(f"agy token payload missing non-empty token.{key}")
    return document


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    raw = extract_secret()
    document = validate_token_document(raw)
    output = Path(args.output).expanduser()
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            if not raw.endswith(b"\n"):
                handle.write(b"\n")
    except Exception:
        os.close(fd)
        raise
    print(json.dumps({
        "status": "materialized",
        "output": str(output),
        "bytes": len(raw),
        "mode": "0600",
        "token_expiry": document["token"].get("expiry"),
        "auth_method": document.get("auth_method"),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
