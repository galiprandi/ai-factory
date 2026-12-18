#!/usr/bin/env python3
"""Offline test runner with Python-level network access hard-disabled.

This runner proves empirically that the offline test suite never uses network
access: it replaces every Python socket creation and resolution entry point
with a hard failure before running the standard-library unittest discovery
over the offline test suite. Any test attempting Python-level network access
fails loudly instead of silently depending on a network.

The Kafka client used by the publish plumbing tests is always replaced with a
unittest.mock double inside the tests themselves, so no native client socket
exists either. Where bubblewrap is available, the even stronger native-level
evidence command is documented in the repository README:

    bwrap --unshare-net --ro-bind / / --proc /proc --tmpfs /tmp \
        bash -c '.venv/bin/python -m unittest discover -s tests -t .'

Run from the repository root:

    .venv/bin/python tests/no_network_runner.py
"""

from __future__ import annotations

import socket
import sys
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent


def install_network_block() -> None:
    """Block every Python-level network egress path.

    ``socket.socket`` is replaced with a subclass of the real socket class so
    that library import machinery subclassing or instantiating it (ssl,
    asyncio) keeps working, while every operation that could move traffic or
    resolve names raises. Socket creation alone moves no traffic; connecting,
    sending datagrams, and name resolution do, so those are hard failures.
    """

    def blocked(*_args, **_kwargs):
        raise RuntimeError(
            "network access is hard-disabled in the offline test run: "
            "the offline suite must never use the network"
        )

    real_socket_class = socket.socket

    class OfflineSocket(real_socket_class):
        def connect(self, *_args, **_kwargs):
            blocked()

        def connect_ex(self, *_args, **_kwargs):
            blocked()

        def sendto(self, *_args, **_kwargs):
            blocked()

        def sendmsg(self, *_args, **_kwargs):
            blocked()

        def sendmsg_afalg(self, *_args, **_kwargs):
            blocked()

        def bind(self, *_args, **_kwargs):
            blocked()

    socket.socket = OfflineSocket  # type: ignore[assignment]
    socket.create_connection = blocked  # type: ignore[assignment]
    socket.getaddrinfo = blocked  # type: ignore[assignment]
    socket.gethostbyname = blocked  # type: ignore[assignment]
    socket.gethostbyname_ex = blocked  # type: ignore[assignment]
    socket.gethostbyaddr = blocked  # type: ignore[assignment]
    socket.socketpair = blocked  # type: ignore[assignment]
    socket.fromfd = blocked  # type: ignore[assignment]


def main() -> int:
    install_network_block()
    sys.path.insert(0, str(REPOSITORY_ROOT))

    loader = unittest.TestLoader()
    suite = loader.discover(
        start_dir=str(REPOSITORY_ROOT / "tests"),
        pattern="test_*.py",
        top_level_dir=str(REPOSITORY_ROOT),
    )
    runner = unittest.TextTestRunner(verbosity=1)
    result = runner.run(suite)

    if result.wasSuccessful():
        print(
            "NO-NETWORK OFFLINE EVIDENCE: PASS "
            "(all offline tests passed with Python-level network access hard-disabled)"
        )
        return 0
    print("NO-NETWORK OFFLINE EVIDENCE: FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
