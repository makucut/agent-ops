#!/usr/bin/env python3
"""Offline tests for authority route storage and public session redaction."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
VAULT = ROOT / "scripts" / "agentops_route_vault.py"
SHOW = ROOT / "scripts" / "agentops_show.py"


class RouteVaultCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.env = os.environ.copy()
        self.env["AGENTOPS_ROUTE_VAULT"] = str(self.root / "routes.json")

    def tearDown(self):
        self.temp.cleanup()

    def run_vault(self, *args):
        return subprocess.run(
            [sys.executable, str(VAULT), *args],
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_store_get_and_revoke(self):
        stored = self.run_vault(
            "store",
            "--task",
            "ao-v1",
            "--role",
            "worker",
            "--client",
            "codex",
            "--session",
            "session-secret",
            "--machine",
            "local",
            "--json",
        )
        self.assertEqual(stored.returncode, 0, stored.stderr)
        row = json.loads(stored.stdout)
        self.assertTrue(row["route_id"].startswith("rt_"))
        self.assertNotIn("session", row)
        fetched = self.run_vault("get", "--route-id", row["route_id"])
        self.assertEqual(fetched.returncode, 0, fetched.stderr)
        self.assertEqual(json.loads(fetched.stdout)["session"], "session-secret")
        revoked = self.run_vault("revoke", "--task", "ao-v1")
        self.assertEqual(revoked.returncode, 0, revoked.stderr)
        self.assertNotEqual(
            self.run_vault("get", "--route-id", row["route_id"]).returncode, 0
        )

    def test_show_redacts_session_keys(self):
        bd = self.root / "bd"
        bd.write_text(
            "#!/bin/sh\nprintf '%s\\n' '{\"id\":\"ao-v1\",\"metadata\":{\"worker_session\":\"secret\",\"worker_route_id\":\"rt_1234567890\",\"worker\":\"x\"}}'\n",
            encoding="utf-8",
        )
        bd.chmod(0o755)
        env = self.env.copy()
        env["AGENTOPS_BD_BIN"] = str(bd)
        process = subprocess.run(
            [sys.executable, str(SHOW), "show", "ao-v1", "--json"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        output = json.loads(process.stdout)
        self.assertNotIn("worker_session", output["metadata"])
        self.assertEqual(output["metadata"]["worker_route_id"], "rt_1234567890")


if __name__ == "__main__":
    unittest.main(verbosity=2)
