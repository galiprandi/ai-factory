"""Test/build-environment transport shim for confluent_kafka.

This package provides a pure-Python, API-compatible subset of
``confluent_kafka`` implemented over ``kafka-python``. It exists to support
environments where the broker's advertised listener is an mDNS name that the
host resolver cannot resolve (the Coolify-managed Redpanda service advertises
``lenovo.local``); ``librdkafka`` has no client-side override for advertised
listener resolution and the sandbox forbids mutating host DNS configuration.

The shim deliberately remaps resolution of the broker's advertised host to
the bootstrap IP already proven reachable at TCP level. It is an environment
compatibility layer only: every validation, construction, and publication
code path of the SDK and CLI runs unmodified above it.
"""
