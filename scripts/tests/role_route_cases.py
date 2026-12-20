#!/usr/bin/env python3
"""Synthetic tests for unvalidated role declaration routing."""

import os
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import agentops_route_vault as vault


class RoleRouteCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = os.environ.copy()
        os.environ.update({
            "AGENTOPS_ROUTE_VAULT": str(pathlib.Path(self.temp.name) / "vault.json"),
            "AGENTOPS_ACTOR": "synthetic-role-test",
            "AGENTOPS_NOW": "2026-12-20T05:00:00Z",
        })

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old)
        self.temp.cleanup()

    def declare(self, role, session):
        return vault.declare_role(role, session, "codex", "synthetic-machine", "actor")

    def test_first_declaration_creates_qa_pm_ceo_without_qualification(self):
        for role in ("qa", "pm", "ceo"):
            route = self.declare(role, role + "-1")
            self.assertEqual(route["role"], role)
        self.assertEqual(len(vault.get_role_history("qa")), 1)

    def test_last_declaration_wins_and_history_is_kept_even_if_old_route_is_unreadable(self):
        first = self.declare("qa", "old-session")
        state = vault.load()
        state["role_routes"]["qa"]["current"]["route_id"] = "rr_missing_route"
        vault.write(state)
        second = self.declare("qa", "new-session")
        self.assertNotEqual(first["route_id"], second["route_id"])
        self.assertEqual(vault.get_role_route("qa")["session"], "new-session")
        self.assertEqual([item["session"] for item in vault.get_role_history("qa")], [
            "old-session", "new-session"
        ])

    def test_owner_worker_private_and_unbound_delivery(self):
        self.declare("qa", "qa-session")
        private = vault.save_role_task("task-private", "qa", "qa")
        self.assertTrue(private["private"])
        delivered = vault.send_role_task("task-private", "owner", "owner message")
        self.assertEqual(delivered["status"], "delivered")
        self.assertEqual(delivered["to_role"], "qa")
        reply = vault.send_role_task("task-private", "worker", "worker reply")
        self.assertEqual(reply["status"], "delivered")
        unbound = vault.save_role_task("task-unbound", "missing-owner", "missing-worker")
        self.assertFalse(unbound["private"])
        missing = vault.send_role_task("task-unbound", "owner", "queued only")
        self.assertEqual(missing["status"], "undelivered")

    def test_bind_relabels_old_task_without_moving_history_or_worker(self):
        original = vault.save_role_task("old-task", "qa", "pm")
        rebound = vault.save_role_task("old-task", "ceo", "qa")
        self.assertEqual(rebound["owner_role"], "ceo")
        self.assertEqual(rebound["worker_role"], "qa")
        self.assertEqual(rebound["history"][0]["owner_role"], "qa")
        self.assertEqual(rebound["history"][0]["worker_role"], "pm")
        self.assertEqual(original["task_id"], "old-task")


if __name__ == "__main__":
    unittest.main(verbosity=2)
