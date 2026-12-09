#!/usr/bin/env python3
"""End-to-end tests for the local collaborator profile and commands."""

import json
import os
import pathlib
import socket
import stat
import subprocess
import sys
import tempfile
import unittest

from web_fixtures import FakeAuthority
import agentops_web_access
from agentops_web_server import WebService


ROOT = pathlib.Path(__file__).resolve().parents[2]
CLIENT = ROOT / "scripts" / "agentops_web_client.py"


def unused_port():
    with socket.socket() as handle:
        handle.bind(("127.0.0.1", 0))
        return handle.getsockname()[1]


class WebClientCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.fake = FakeAuthority(self.root)
        self.old_env = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.fake.env())
        self.password = "local collaborator password"
        agentops_web_access.register(
            "partner", ["demo"], None, self.password, "test-actor"
        )
        read_port = unused_port()
        write_port = unused_port()
        while write_port == read_port:
            write_port = unused_port()
        self.service = WebService(
            ("127.0.0.1", read_port),
            ("127.0.0.1", write_port),
            public_web_url="https://tasks.example",
            public_api_url="https://api.example",
        )
        self.service.start()
        self.api_base = "http://127.0.0.1:%d/api/v1" % write_port
        self.profile = self.root / "profile.json"

    def tearDown(self):
        self.service.stop()
        os.environ.clear()
        os.environ.update(self.old_env)
        self.temp.cleanup()

    def run_client(self, *args, password=None):
        env = self.fake.env()
        env["AGENTOPS_WEB_PROFILE"] = str(self.profile)
        return subprocess.run(
            [sys.executable, str(CLIENT), *args],
            cwd=ROOT,
            env=env,
            input=(password.encode("utf-8") if password is not None else None),
            capture_output=True,
            text=False,
            check=False,
        )

    def test_connect_board_claim_and_comment(self):
        connected = self.run_client(
            "connect",
            self.api_base,
            "--name",
            "partner",
            "--stdin",
            "--json",
            password=self.password,
        )
        self.assertEqual(connected.returncode, 0, connected.stderr.decode())
        self.assertNotIn(self.password, connected.stdout.decode())
        self.assertEqual(stat.S_IMODE(self.profile.stat().st_mode), 0o600)

        board = self.run_client("board", "--json")
        self.assertEqual(board.returncode, 0, board.stderr.decode())
        rows = json.loads(board.stdout)["items"]
        self.assertEqual(rows[0]["id"], "ao-main.1")

        claimed = self.run_client("claim", "ao-main.1", "--json")
        self.assertEqual(claimed.returncode, 0, claimed.stderr.decode())
        self.assertTrue(json.loads(claimed.stdout)["claimed"])

        commented = self.run_client(
            "comment",
            "ao-main.1",
            "--stdin",
            "--json",
            password="Ready from the local client.\n",
        )
        self.assertEqual(commented.returncode, 0, commented.stderr.decode())
        self.assertEqual(
            json.loads(commented.stdout)["comment"]["text"],
            "Ready from the local client.",
        )

    def test_failed_connect_writes_no_profile(self):
        result = self.run_client(
            "connect",
            self.api_base,
            "--name",
            "wrong",
            "--stdin",
            password="incorrect password",
        )
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.profile.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
