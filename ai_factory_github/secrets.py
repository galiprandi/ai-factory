"""Encrypted-secret runtime handling for the GitHub adapter.

The PAT is decrypted from a sops-encrypted file into memory at runtime.
It is never written plaintext anywhere, never copied into workdirs, and
redacted from every output/error path the adapter produces. Missing or
undecryptable secret material fails closed: no operation that needs the
credential can proceed.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

DEFAULT_SECRET_PATH = Path.home() / "secrets" / "ai-factory-github-pat"
SECRET_PATH_ENV = "AI_FACTORY_GITHUB_PAT_FILE"


class SecretUnavailableError(Exception):
    """The credential could not be loaded; every credentialed operation fails closed."""


def basic_auth_credential(token: str) -> str:
    """Base64-encoded ``x-access-token:<token>`` basic-auth credential.

    GitHub's git smart-HTTP transport does not accept ``Bearer`` tokens; it
    requires HTTP Basic auth with the PAT as the password of the literal user
    ``x-access-token``. The base64 form is credential material exactly like
    the plaintext token: it is redacted from all output and scanned for in
    workdirs.
    """

    import base64

    return base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")


def redact_text(text: str, token: str) -> str:
    """Replace every occurrence of the token in ``text`` with a redaction marker.

    Defense-in-depth: the adapter never places the token in URLs, files, or
    arguments, but every output and error path — including third-party API
    error bodies — is passed through this function so that even an unexpected
    echo of the credential cannot leak.
    """

    if not token:
        return text
    redacted = text.replace(token, "***REDACTED***")
    # Also redact the form in which the token appears inside Authorization
    # headers or basic-auth userinfo, in case either is ever embedded in a
    # larger string.
    redacted = redacted.replace(f"Bearer {token}", "***REDACTED***")
    redacted = redacted.replace(f"x-access-token:{token}", "***REDACTED***")
    # The base64 basic-auth form is equally credential material.
    redacted = redacted.replace(basic_auth_credential(token), "***REDACTED***")
    redacted = redacted.replace(
        f"Authorization: Basic {basic_auth_credential(token)}", "***REDACTED***"
    )
    return redacted


class PatSecret:
    """In-memory holder for the decrypted PAT with redaction helpers."""

    def __init__(self, token: str) -> None:
        if not token or not token.strip():
            raise SecretUnavailableError("decrypted secret is empty; failing closed")
        self._token = token.strip()

    @property
    def token(self) -> str:
        return self._token

    @property
    def authorization_header(self) -> str:
        """Bearer header for the GitHub REST API."""
        return f"Bearer {self._token}"

    @property
    def git_authorization_header(self) -> str:
        """Basic-auth header for the git smart-HTTP transport.

        Empirically verified against real GitHub: git operations over HTTPS
        reject ``Bearer`` (HTTP 401 on ``info/refs``) and require Basic auth
        with the literal user ``x-access-token``.
        """
        return f"Authorization: Basic {basic_auth_credential(self._token)}"

    def redact(self, text: object) -> str:
        """Return ``text`` as a string with every token occurrence redacted."""

        return redact_text(str(text), self._token)

    def __repr__(self) -> str:  # never leak via repr/logging
        return "PatSecret(***REDACTED***)"

    def __str__(self) -> str:
        return "***REDACTED***"


def resolve_secret_path(path: str | os.PathLike[str] | None = None) -> Path:
    """Resolve the secret file path: explicit argument, env override, or default."""

    if path is not None:
        return Path(path)
    env_override = os.environ.get(SECRET_PATH_ENV)
    if env_override:
        return Path(env_override)
    return DEFAULT_SECRET_PATH


def load_pat_secret(path: str | os.PathLike[str] | None = None) -> PatSecret:
    """Decrypt the sops-encrypted PAT file into memory. Fails closed.

    The plaintext exists only in this process's memory: ``sops --decrypt``
    writes to stdout, captured in-memory by the subprocess pipe. Nothing is
    ever written to disk in plaintext by this adapter.
    """

    secret_path = resolve_secret_path(path)
    if not secret_path.is_file():
        raise SecretUnavailableError(
            f"encrypted secret file not found at {secret_path}; "
            "the PAT must be provisioned encrypted per the secrets-management "
            "skill before credentialed operations are possible"
        )
    try:
        result = subprocess.run(
            ["sops", "--decrypt", str(secret_path)],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SecretUnavailableError(
            f"unable to execute sops for secret decryption: {exc}"
        ) from exc
    if result.returncode != 0:
        # stderr of sops never contains the plaintext secret (decryption
        # failed), but include only a trimmed diagnostic.
        stderr_text = result.stderr.decode("utf-8", errors="replace").strip()
        raise SecretUnavailableError(
            f"sops failed to decrypt {secret_path} (exit {result.returncode}): "
            f"{stderr_text[:200]}"
        )
    try:
        plaintext = result.stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SecretUnavailableError(
            "decrypted secret is not valid UTF-8; refusing to use it"
        ) from exc
    return PatSecret(plaintext)
