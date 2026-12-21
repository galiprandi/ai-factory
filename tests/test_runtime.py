"""Offline tests for ephemeral runtime command construction."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.runtime import AcpDockerRuntime


class RuntimeCommandTest(unittest.TestCase):
    def test_docker_command_is_ephemeral_nonprivileged_and_resource_limited(self):
        actor = load_actor_catalog().actors[0]
        runtime = AcpDockerRuntime(bootstrap_servers=[], output_topic="ai-factory.smoke.v1")
        args = runtime.docker_args(actor)
        self.assertIn("--rm", args)
        self.assertIn("-i", args)
        self.assertIn("no-new-privileges", args)
        self.assertIn("ALL", args)
        self.assertIn("--read-only", args)
        self.assertIn("0.25", args)
        self.assertIn("128m", args)
        self.assertIn("64", args)
        self.assertNotIn("--privileged", args)
        self.assertEqual(args[-2:], ["python", "/app/echo_agent.py"])

    def test_bootstrap_hostname_is_mapped_using_host_resolution(self):
        actor = load_actor_catalog().actors[0]
        runtime = AcpDockerRuntime(
            bootstrap_servers=["lenovo.local:9092"], output_topic="ai-factory.smoke.v1"
        )
        with patch("socket.gethostbyname", return_value="172.27.0.1"):
            args = runtime.docker_args(actor)
        index = args.index("--add-host")
        self.assertEqual(args[index + 1], "lenovo.local:172.27.0.1")


if __name__ == "__main__":
    unittest.main()
