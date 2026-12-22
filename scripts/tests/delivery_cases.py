"""Synthetic transport and receipt tests. No live routes or clients."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agentops_role_routes as roles


class TransportCases(unittest.TestCase):
    def test_origin_and_client_are_independent(self):
        route = dict(role="qa", client="codex", session="fixture", machine="remote")
        config = {"machine": "local", "ssh": {"remote": {"host": "test-host"}}}
        for mode, status, received in (
            ("missing", "adapter_not_available", False),
            ("invalid", "delivery_failed", False),
            ("busy", "delivery_failed", False),
            ("broken_pipe", "delivery_failed", True),
            ("slow", "delivery_timeout", True),
            ("unknown", "delivery_timeout", False),
        ):
            with self.subTest(mode=mode):
                clock, inbox = [], []

                def transport(command):
                    self.assertEqual(command[0], "ssh")
                    if mode == "missing":
                        raise FileNotFoundError
                    clock.append(0)
                    if mode in ("slow", "unknown"):
                        clock.append(10)
                        raise subprocess.TimeoutExpired("ssh", 10)
                    if mode == "broken_pipe":
                        inbox.append("ao-test")
                        raise BrokenPipeError
                    return SimpleNamespace(returncode=75 if mode == "busy" else 1)

                result = roles.deliver_route(route, "ao-test", runner=transport, config=config)
                if mode == "slow":
                    clock.append(16)
                    inbox.append("ao-test")
                self.assertEqual(result["status"], status)
                self.assertEqual(bool(inbox), received)


if __name__ == "__main__":
    unittest.main()
