#!/usr/bin/env python3
"""Materialize transient goose OpenAI-compatible provider configuration.

This operator helper is the host-side deployment seam for goose validation:
it decrypts one operator-selected credential with sops, writes that credential
to a mode-0600 transient auth file, and writes non-secret provider/model
configuration that references the credential only by container path. It never
prints or commits credential material. The factory runtime remains generic:
the catalog carries only mount locations.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

DEFAULT_ROOT = "~/.ai-factory/goose-openai-compatible"
CONTAINER_AUTH_PATH = "/run/auth/openai-compatible-credential"
THINKING_EFFORT_CHOICES = ("off", "low", "medium", "high", "max")


def write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except Exception:
        os.close(fd)
        raise


def write_text_private(path: Path, text: str) -> None:
    write_private(path, text.encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sops-secret", required=True, help="operator-local sops-encrypted credential file")
    parser.add_argument("--endpoint", required=True, help="OpenAI-compatible chat completions endpoint URL")
    parser.add_argument("--model", required=True, help="deploy-selected model name used uniformly by all goose roles")
    parser.add_argument("--provider-name", default="operator_openai_compatible")
    parser.add_argument("--root", default=DEFAULT_ROOT, help="transient host material root")
    parser.add_argument("--context-limit", type=int, default=200000)
    parser.add_argument(
        "--thinking-effort",
        choices=THINKING_EFFORT_CHOICES,
        help="optional goose unified thinking effort (GOOSE_THINKING_EFFORT) applied uniformly by all goose roles; omit to leave reasoning unset",
    )
    args = parser.parse_args()

    secret_path = Path(args.sops_secret).expanduser()
    if not secret_path.is_file():
        raise SystemExit(f"sops-encrypted credential file not found: {secret_path}")
    try:
        decrypted = subprocess.run(
            ["sops", "--decrypt", str(secret_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError as error:
        raise SystemExit(f"sops is unavailable: {error}") from error
    if decrypted.returncode != 0:
        detail = decrypted.stderr.decode("utf-8", errors="replace").strip()
        raise SystemExit(f"sops decryption failed without exposing credential material: {detail}")
    credential = decrypted.stdout.strip()
    if len(credential) < 8:
        raise SystemExit("decrypted credential is absent or implausibly short; refusing to materialize")
    if b"\n" in credential:
        raise SystemExit("decrypted credential must be a single-line raw token; refusing ambiguous material")

    root = Path(args.root).expanduser()
    config_dir = root / "config"
    custom_dir = config_dir / "custom_providers"
    auth_path = root / "auth" / "openai-compatible-credential"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)

    write_private(auth_path, credential + b"\n")
    config_lines = [
        f"active_provider: {args.provider_name}",
        "providers:",
        f"  {args.provider_name}:",
        "    enabled: true",
        f"    model: {args.model}",
        "    configured: true",
        "GOOSE_DISABLE_KEYRING: true",
    ]
    if args.thinking_effort is not None:
        config_lines.append(f"GOOSE_THINKING_EFFORT: {args.thinking_effort}")
    write_text_private(
        config_dir / "config.yaml",
        "\n".join(config_lines) + "\n",
    )
    provider_document = {
        "name": args.provider_name,
        "engine": "openai",
        "display_name": "Operator OpenAI-compatible provider",
        "description": "Operator-selected OpenAI-compatible endpoint",
        "base_url": args.endpoint,
        "models": [
            {
                "name": args.model,
                "context_limit": args.context_limit,
                "input_token_cost": 0,
                "output_token_cost": 0,
                "cache_read_token_cost": 0,
                "cache_write_token_cost": 0,
            }
        ],
        "supports_streaming": True,
        "requires_auth": True,
        "auth": {
            "command": "/bin/cat",
            "args": [CONTAINER_AUTH_PATH],
            "refresh_interval": 0,
            "timeout_seconds": 5,
        },
    }
    write_text_private(
        custom_dir / f"{args.provider_name}.json",
        json.dumps(provider_document, indent=2, sort_keys=True) + "\n",
    )

    print(
        json.dumps(
            {
                "status": "materialized",
                "config_dir": str(config_dir),
                "auth_file": str(auth_path),
                "container_auth_path": CONTAINER_AUTH_PATH,
                "credential_bytes": len(credential),
                "mode": "0600",
                "model": args.model,
                "thinking_effort": args.thinking_effort,
                "provider_name": args.provider_name,
                "secret_at_rest": "sops-encrypted operator file; plaintext material is transient deployment state",
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
