"""Offline tests for MP-11 encrypted-secret handling."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_github.secrets import (
    PatSecret,
    SecretUnavailableError,
    load_pat_secret,
    redact_text,
    resolve_secret_path,
)

FAKE_TOKEN = "ghp_TESTFIXTURE0123456789abcdefghij"


def sops_available() -> bool:
    return shutil.which("sops") is not None and Path.home().joinpath(
        ".config/sops/age/keys.txt"
    ).is_file()


def age_public_key() -> str | None:
    age_keygen = shutil.which("age-keygen") or str(Path.home() / ".local/bin/age-keygen")
    if not Path(age_keygen).exists() and shutil.which("age-keygen") is None:
        return None
    try:
        result = subprocess.run(
            [age_keygen, "-y", str(Path.home() / ".config/sops/age/keys.txt")],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def encrypt_fixture(secret_dir: Path, plaintext: str, name: str = "test-pat") -> Path | None:
    """Encrypt a test-fixture secret with real sops into /tmp — never ~/secrets."""

    pub = age_public_key()
    if pub is None:
        return None
    plain = secret_dir / f"{name}.plain"
    plain.write_text(plaintext)
    target = secret_dir / name
    shutil.copy(plain, target)
    result = subprocess.run(
        [
            "sops",
            "--encrypt",
            "--age",
            pub,
            "--input-type",
            "binary",
            "--output-type",
            "binary",
            "--in-place",
            str(target),
        ],
        capture_output=True,
        timeout=15,
    )
    plain.unlink()
    if result.returncode != 0:
        return None
    return target


class RedactionTest(unittest.TestCase):
    def test_exact_token_redacted(self):
        out = redact_text(f"error: token {FAKE_TOKEN} appeared", FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, out)
        self.assertIn("***REDACTED***", out)

    def test_bearer_form_redacted(self):
        out = redact_text(f"Authorization: Bearer {FAKE_TOKEN}", FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, out)

    def test_userinfo_form_redacted(self):
        out = redact_text(f"https://x-access-token:{FAKE_TOKEN}@github.com/x/y", FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, out)

    def test_multiple_occurrences_redacted(self):
        out = redact_text(f"{FAKE_TOKEN} and again {FAKE_TOKEN}", FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, out)

    def test_empty_token_is_noop(self):
        self.assertEqual(redact_text("anything", ""), "anything")

    def test_secret_repr_and_str_never_leak(self):
        secret = PatSecret(FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, repr(secret))
        self.assertNotIn(FAKE_TOKEN, str(secret))

    def test_secret_token_roundtrip_and_header(self):
        secret = PatSecret(FAKE_TOKEN)
        self.assertEqual(secret.token, FAKE_TOKEN)
        self.assertEqual(secret.authorization_header, f"Bearer {FAKE_TOKEN}")

    def test_empty_decrypted_material_fails_closed(self):
        with self.assertRaises(SecretUnavailableError):
            PatSecret("   ")


class LoadFailClosedTest(unittest.TestCase):
    def test_missing_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist"
            with self.assertRaises(SecretUnavailableError):
                load_pat_secret(missing)

    def test_default_missing_file_fails_closed(self):
        # ~/secrets/ai-factory-github-pat does not exist yet in this phase;
        # resolution with no override must fail closed.
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AI_FACTORY_GITHUB_PAT_FILE", None)
            path = resolve_secret_path(None)
            self.assertEqual(path, Path.home() / "secrets" / "ai-factory-github-pat")
            if not path.exists():
                with self.assertRaises(SecretUnavailableError):
                    load_pat_secret(None)

    def test_undecryptable_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            garbage = Path(tmp) / "garbage-secret"
            garbage.write_bytes(os.urandom(64))
            if not sops_available():
                self.skipTest("sops or age key unavailable on this host")
            with self.assertRaises(SecretUnavailableError):
                load_pat_secret(garbage)

    def test_env_override_resolution(self):
        with unittest.mock.patch.dict(os.environ, {"AI_FACTORY_GITHUB_PAT_FILE": "/tmp/x-y-z"}):
            self.assertEqual(resolve_secret_path(None), Path("/tmp/x-y-z"))


@unittest.skipUnless(sops_available(), "sops or age key unavailable on this host")
class SopsRoundtripTest(unittest.TestCase):
    def test_real_sops_decrypt_roundtrip_in_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = encrypt_fixture(Path(tmp), FAKE_TOKEN)
            if fixture is None:
                self.skipTest("age public key derivation unavailable")
            secret = load_pat_secret(fixture)
            self.assertEqual(secret.token, FAKE_TOKEN)
            # The plaintext fixture file was deleted after encryption; the
            # encrypted file must not contain the plaintext token.
            self.assertNotIn(FAKE_TOKEN.encode(), fixture.read_bytes())

    def test_fixture_never_written_under_home_secrets(self):
        # Guard test: the fixture machinery only ever writes beneath the
        # caller-provided /tmp directory.
        with tempfile.TemporaryDirectory() as tmp:
            fixture = encrypt_fixture(Path(tmp), FAKE_TOKEN)
            if fixture is not None:
                self.assertTrue(str(fixture).startswith(tmp))


if __name__ == "__main__":
    unittest.main()
