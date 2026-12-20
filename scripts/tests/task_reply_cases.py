#!/usr/bin/env python3
"""Checks that task reply uses owner/worker role routes without --from."""

import os
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import agentops_route_vault as vault
import agentops_workers as workers


class TaskReplyCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = os.environ.copy()
        os.environ.update({
            "AGENTOPS_ROUTE_VAULT": str(pathlib.Path(self.temp.name) / "vault.json"),
            "AGENTOPS_ACTOR": "qa-actor",
        })
        vault.declare_role("coordinator", "coord-session", "codex", "machine", "coord-actor")
        vault.declare_role("qa", "qa-session", "claude", "machine", "qa-actor")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old)
        self.temp.cleanup()

    def test_reply_role_uses_owner_and_worker_roles(self):
        issue = {"metadata": {"ownerRole": "coordinator", "workerRole": "qa"}}
        sender, _ = workers.reply_role(issue, "qa-actor")
        self.assertEqual(sender, "worker")
        os.environ["AGENTOPS_ACTOR"] = "coord-actor"
        sender, _ = workers.reply_role(issue, "coord-actor")
        self.assertEqual(sender, "coordinator")

    def test_resolve_route_uses_current_role_route(self):
        metadata = {"ownerRole": "coordinator", "workerRole": "qa"}
        route = workers.resolve_route("unused", metadata, "worker")
        self.assertEqual(route[:3], ("qa-session", "claude", "machine"))
        route = workers.resolve_route("unused", metadata, "coordinator")
        self.assertEqual(route[:3], ("coord-session", "codex", "machine"))

    def test_reply_parser_accepts_text_alias(self):
        parser = workers.build_parser()
        args = parser.parse_args(["reply", "ao-test", "--text", "hello"])
        self.assertEqual(args.message, "hello")


if __name__ == "__main__":
    unittest.main(verbosity=2)
