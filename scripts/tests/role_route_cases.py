#!/usr/bin/env python3
"""Synthetic tests for unvalidated role routes backed by Beads."""

import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import agentops_role_routes as roles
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
        self.bd_calls = []
        self.comments = []

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old)
        self.temp.cleanup()

    def declare(self, role, session):
        return vault.declare_role(role, session, "codex", "synthetic-machine", "actor")

    def fake_bd(self, arguments, input_text=""):
        self.bd_calls.append((list(arguments), input_text))
        command = arguments[0]
        if command == "create":
            metadata = json.loads(arguments[arguments.index("--metadata") + 1])
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "id": "ao-synthetic",
                "title": arguments[1],
                "metadata": metadata,
            }), stderr="")
        if command == "update":
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "id": arguments[1],
                "metadata": {"ownerRole": "ceo", "workerRole": "qa", "private": "false"},
            }), stderr="")
        if command == "show":
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "id": arguments[1],
                "metadata": {"ownerRole": "qa", "workerRole": "pm"},
            }), stderr="")
        if command == "comment":
            self.comments.append(input_text)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(arguments)

    def test_first_declaration_creates_qa_pm_ceo_and_last_wins(self):
        for role in ("qa", "pm", "ceo"):
            self.assertEqual(self.declare(role, role + "-1")["role"], role)
        first = self.declare("qa", "old-session")
        state = vault.load()
        state["role_routes"]["qa"]["current"]["route_id"] = "rr_missing_route"
        vault.write(state)
        second = self.declare("qa", "new-session")
        self.assertNotEqual(first["route_id"], second["route_id"])
        self.assertEqual(vault.get_role_route("qa")["session"], "new-session")
        self.assertEqual(len(vault.get_role_history("qa")), 3)

    def test_create_writes_real_beads_metadata_and_private_flag(self):
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            result = roles.create_beads_task(
                "real task", "qa", "qa", "description", "acceptance"
            )
        self.assertEqual(result["id"], "ao-synthetic")
        self.assertEqual(result["metadata"]["ownerRole"], "qa")
        self.assertTrue(result["metadata"]["private"])
        self.assertIn("--description", self.bd_calls[0][0])

    def test_bind_updates_beads_only_and_does_not_use_role_tasks(self):
        args = SimpleNamespace(task="ao-old", owner_role="ceo", worker_role="qa")
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch("builtins.print"):
                roles.command_bind(args)
        self.assertEqual(self.bd_calls[0][0][0], "update")
        self.assertNotIn("role_tasks", vault.load())

    def test_owner_worker_comments_and_unbound_delivery(self):
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch("builtins.print") as output:
                roles.command_send(SimpleNamespace(task="ao-t", sender="owner", text="to worker"))
        self.assertEqual(json.loads(output.call_args.args[0])["status"], "undelivered")
        self.assertIn("status=undelivered", self.comments[0])

        self.declare("qa", "qa-session")
        self.declare("pm", "pm-session")
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch("builtins.print") as output:
                roles.command_send(SimpleNamespace(task="ao-t", sender="worker", text="to owner"))
        self.assertEqual(json.loads(output.call_args.args[0])["status"], "delivered")
        self.assertEqual(json.loads(output.call_args.args[0])["to_role"], "qa")
        self.assertIn("to=qa", self.comments[-1])

    def test_cli_help_exposes_all_role_route_commands(self):
        help_text = roles.parser().format_help()
        for command in ("declare", "create", "bind", "send", "show", "history"):
            self.assertIn(command, help_text)

    def test_wrapper_help_and_ao_create_route_to_beads(self):
        fake = pathlib.Path(self.temp.name) / "bd"
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            " create) printf '%s\\n' '{\"id\":\"ao-real-synthetic\",\"metadata\":{}}' ;;\n"
            " *) exit 0 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        env = dict(os.environ)
        env.update({
            "AGENTOPS_ROLE": "authority",
            "AGENTOPS_BD_BIN": str(fake),
            "AGENTOPS_ACTOR": "cli-synthetic",
        })
        wrapper = str(ROOT / "scripts/agentops_bd.sh")
        help_result = subprocess.run(
            [wrapper, "role-route", "--help"], env=env, text=True,
            capture_output=True, check=False,
        )
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("declare", help_result.stdout)
        create_result = subprocess.run(
            [wrapper, "create", "synthetic title", "--type", "task",
             "--owner-role", "qa", "--worker-role", "pm"],
            env=env, text=True, capture_output=True, check=False,
        )
        self.assertEqual(create_result.returncode, 0)
        self.assertIn('"id":"ao-real-synthetic"', create_result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
