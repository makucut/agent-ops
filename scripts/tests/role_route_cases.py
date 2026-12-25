#!/usr/bin/env python3
"""Synthetic tests for unvalidated role routes backed by Beads."""

import json
import os
import pathlib
import shutil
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
import agentops_notify as agentops_notify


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
            metadata = (
                {"ownerRole": "qa", "workerRole": "qa"}
                if arguments[1] == "ao-private"
                else {"ownerRole": "qa", "workerRole": "pm"}
            )
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "id": arguments[1],
                "metadata": metadata,
            }), stderr="")
        if command == "comment":
            self.comments.append(input_text)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(arguments)

    def test_revoke_only_current_contact(self):
        old = self.declare("retired", "fixture-private")
        self.declare("other", "other-private")
        snapshot = vault.load()
        args = ["revoke", "retired", "--route-id", old["route_id"]]
        with mock.patch.object(roles, "bd_run", return_value=SimpleNamespace(stdout="[]")), \
                mock.patch("builtins.print") as out:
            self.assertEqual(roles.main(args + ["--dry-run"]), 0)
            self.assertEqual(vault.load(), snapshot)
            self.assertEqual(roles.main(args), 0)
            self.assertIsNone(vault.get_role_route("retired"))
            self.assertEqual(vault.get_role_history("retired"), [old])
            roles.main(["list"])
            self.assertEqual([r["role"] for r in json.loads(out.call_args.args[0])["items"]], ["other"])
            self.assertNotIn("fixture-private", str(out.call_args_list))
            self.assertEqual(vault.load()["role_routes"]["other"], snapshot["role_routes"]["other"])
            self.assertEqual(roles.main(args), 2)
            new = self.declare("retired", "replacement")
            self.assertEqual(roles.main(args), 2)
            self.assertEqual(vault.get_role_route("retired"), new)

    def test_resolve_session_exact_match_in_current_and_history(self):
        first = self.declare("devops", "sess-first")
        second = self.declare("devops", "sess-second")
        with mock.patch("builtins.print") as out:
            self.assertEqual(roles.main(["resolve-session", "devops", "--route-id", first["route_id"]]), 0)
            self.assertEqual(json.loads(out.call_args.args[0])["session"], "sess-first")
            self.assertEqual(roles.main(["resolve-session", "devops", "--route-id", second["route_id"]]), 0)
            self.assertEqual(json.loads(out.call_args.args[0])["session"], "sess-second")
            self.assertEqual(roles.main(["resolve-session", "devops", "--route-id", "rr_missing"]), 2)

    def test_revoke_refuses_busy_or_uncertain_contact(self):
        old = self.declare("retired", "fixture-private")
        args = ["revoke", "retired", "--route-id", old["route_id"]]
        for payload in ("invalid", "{}", '[{"status":"in_progress","metadata":{"workerRole":"retired"}}]',
                        '[{"status":"open","metadata":{"pending_notification_id":"n","pending_to":"retired"}}]'):
            with mock.patch.object(roles, "bd_run", return_value=SimpleNamespace(stdout=payload)):
                self.assertEqual(roles.main(args), 2)
                self.assertEqual(vault.get_role_route("retired"), old)
        for status in ("queued", "submitting", "delivering", "unconfirmed"):
            vault.mutate_state(lambda data: data.update(role_notifications={"test": dict(
                to_role="retired", target=old["route_id"], status=status)}))
            with mock.patch.object(roles, "bd_run", return_value=SimpleNamespace(stdout="[]")):
                self.assertEqual(roles.main(args), 2)
                self.assertEqual(vault.get_role_route("retired"), old)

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

    def test_executor_removal_preserves_replacement_and_manual_contacts(self):
        old = vault.declare_role("qa", "old", "claude", "machine", executor=True)
        with self.assertRaises(vault.VaultError):
            vault.remove_executor("qa", old["route_id"], "other")
        new = self.declare("qa", "replacement")
        self.assertEqual(vault.remove_executor("qa", old["route_id"], "machine"),
                         "route_unchanged")
        with self.assertRaises(vault.VaultError):
            vault.remove_executor("qa", new["route_id"], new["machine"])
        self.assertEqual(vault.get_role_route("qa"), new)

    def test_bind_updates_beads_only_and_does_not_use_role_tasks(self):
        args = SimpleNamespace(task="ao-old", owner_role="ceo", worker_role="qa")
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch("builtins.print"):
                roles.command_bind(args)
        self.assertEqual(self.bd_calls[0][0][0], "update")
        self.assertNotIn("role_tasks", vault.load())

    def test_owner_worker_comments_and_unbound_delivery(self):
        self.declare("qa", "qa-session")
        self.declare("pm", "pm-session")
        calls = []
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch.object(
                roles, "deliver_route",
                side_effect=lambda route, task: calls.append(route) or {
                    "status": "delivery_delivered", "command": ["codex"]
                },
            ):
                with mock.patch("builtins.print") as output:
                    roles.command_send(SimpleNamespace(task="ao-t", sender="owner", text="to worker"))
        result = json.loads(output.call_args.args[0])
        self.assertEqual(result["status"], "delivery_delivered")
        self.assertEqual(result["states"], ["comment_written", "route_resolved", "delivery_delivered"])
        self.assertEqual(calls[0]["session"], "pm-session")

        calls.clear()
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch.object(
                roles, "deliver_route",
                side_effect=lambda route, task: calls.append(route) or {
                    "status": "delivery_delivered", "command": ["claude"]
                },
            ):
                with mock.patch("builtins.print") as output:
                    roles.command_send(SimpleNamespace(task="ao-t", sender="worker", text="to owner"))
        result = json.loads(output.call_args.args[0])
        self.assertEqual(result["status"], "delivery_delivered")
        self.assertEqual(result["to_role"], "qa")
        self.assertEqual(calls[0]["session"], "qa-session")

    def test_send_without_target_defaults_to_coordinator(self):
        self.declare("coordinator", "coord-session")
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch.object(roles, "deliver_route", return_value={
                "status": "delivery_delivered", "command": ["codex"]
            }):
                with mock.patch("builtins.print") as output:
                    roles.command_send(SimpleNamespace(
                        task="ao-t", sender=None, text="wake coordinator"
                    ))
        result = json.loads(output.call_args.args[0])
        self.assertEqual(result["to_role"], "coordinator")

    def test_role_list_is_actor_free_and_redacted(self):
        self.declare("qa", "qa-session")
        with mock.patch("builtins.print") as output:
            roles.command_list(SimpleNamespace())
        result = json.loads(output.call_args.args[0])
        self.assertEqual(result["items"][0]["role"], "qa")
        self.assertNotIn("session", result["items"][0])

    def test_delivery_failure_states_and_comment_failure(self):
        self.declare("ceo", "ceo-old")
        self.declare("pm", "pm-old")
        self.declare("pm", "pm-new")
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch.object(roles, "deliver_route", return_value={
                "status": "delivery_failed", "command": ["codex"], "returncode": 1
            }) as deliver:
                with mock.patch("builtins.print") as output:
                    roles.command_send(SimpleNamespace(task="ao-t", sender="owner", text="failed"))
        result = json.loads(output.call_args.args[0])
        self.assertEqual(result["states"], ["comment_written", "route_resolved", "delivery_failed"])
        self.assertEqual(deliver.call_args.args[0]["session"], "pm-new")

        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch.object(roles, "deliver_route", return_value={
                "status": "adapter_not_available", "command": []
            }):
                with mock.patch("builtins.print") as output:
                    roles.command_send(SimpleNamespace(task="ao-t", sender="owner", text="no adapter"))
        self.assertEqual(json.loads(output.call_args.args[0])["status"], "adapter_not_available")

        with mock.patch.object(roles, "bd_run", side_effect=vault.VaultError("comment failed")):
            with mock.patch.object(roles, "deliver_route") as deliver:
                with self.assertRaises(vault.VaultError):
                    roles.command_send(SimpleNamespace(task="ao-t", sender="owner", text="write fails"))
                deliver.assert_not_called()

    def test_private_duplicate_and_no_route_states(self):
        self.declare("qa", "qa-session")
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch.object(roles, "deliver_route", return_value={
                "status": "delivery_delivered", "command": ["codex"]
            }):
                with mock.patch("builtins.print") as output:
                    roles.command_send(SimpleNamespace(task="ao-private", sender="owner", text="private"))
        self.assertEqual(json.loads(output.call_args.args[0])["to_role"], "qa")

        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch.object(roles, "deliver_route") as deliver:
                with mock.patch("builtins.print") as output:
                    roles.command_send(SimpleNamespace(task="ao-t", sender="owner", text="repeat"))
        self.assertEqual(json.loads(output.call_args.args[0])["states"], [
            "comment_written", "undelivered"
        ])
        deliver.assert_not_called()

    def test_existing_adapter_commands_are_called_through_fake_runner(self):
        route = {
            "role": "pm", "session": "pm-session", "client": "codex",
            "machine": "synthetic-machine", "route_id": "rr_pm",
        }
        calls = []
        result = roles.deliver_route(
            route, "ao-t", runner=lambda command: calls.append(command) or
            SimpleNamespace(returncode=0), config={"machine": "synthetic-machine"}
        )
        self.assertEqual(result["status"], "delivery_delivered")
        self.assertEqual(calls[0][:2], ["codex", "queue"])
        timeout = roles.deliver_route(
            route, "ao-t", runner=lambda command: SimpleNamespace(timed_out=True),
            config={"machine": "synthetic-machine"}
        )
        self.assertEqual(timeout["status"], "delivery_timeout")
        failed = roles.deliver_route(
            route, "ao-t", runner=lambda command: SimpleNamespace(returncode=1),
            config={"machine": "synthetic-machine"}
        )
        self.assertEqual(failed["status"], "delivery_failed")
        missing = roles.deliver_route(
            {**route, "client": "unknown"}, "ao-t",
            runner=lambda command: SimpleNamespace(returncode=0),
            config={"machine": "synthetic-machine"},
        )
        self.assertEqual(missing["status"], "adapter_not_available")

    def test_desktop_send_forwards_readable_hint(self):
        vault.declare_role("desk", "desk-session", "codex-desktop",
                           "synthetic-machine", "actor")
        with mock.patch.object(roles, "bd_run", side_effect=self.fake_bd):
            with mock.patch.object(roles, "deliver_route", return_value={
                "status": "adapter_not_available", "command": [],
                "hint": agentops_notify.DESKTOP_DELIVERY_HINT,
            }):
                with mock.patch("builtins.print") as output:
                    roles.command_send(SimpleNamespace(
                        task="ao-t", sender="owner", to="desk", text="ctx"))
        result = json.loads(output.call_args.args[0])
        self.assertEqual(result["status"], "adapter_not_available")
        self.assertIn("人类转发", result["hint"])
        self.assertIn("ao executor", result["hint"])

    def test_headless_running_delivery_carries_hint(self):
        route = {"role": "qa", "session": "s", "client": "opencode",
                 "machine": "local"}
        with mock.patch.object(roles.subprocess, "Popen") as launch:
            child = launch.return_value
            child.wait.side_effect = subprocess.TimeoutExpired("opencode", 10)
            result = roles.deliver_route(route, "ao-t", detached=True,
                                         config={"machine": "local"})
        self.assertEqual(result["status"], "delivery_running")
        self.assertIn("勿盲目重发", result["hint"])

    def test_claude_executor_continues_in_workspace(self):
        route = vault.declare_role("science", "fake", "claude-code", "local", "actor",
                                   executor=True, executor_cwd=self.temp.name)
        self.assertNotIn("executor_cwd", roles.public_route(route))
        with mock.patch.object(roles.subprocess, "Popen") as launch:
            child = launch.return_value
            child.wait.side_effect = subprocess.TimeoutExpired("claude", 10)
            result = roles.deliver_route(route, "ao-t", config={"machine": "local"})
            self.assertEqual(result["status"], "delivery_running")
            self.assertEqual(launch.call_args.kwargs["cwd"], self.temp.name)
            self.assertEqual(launch.call_args.kwargs["env"]["AO_WORKER"], "science")
            self.assertTrue(launch.call_args.kwargs["start_new_session"])
            child.kill.assert_not_called()
            child.terminate.assert_not_called()
            child.wait.side_effect = None
            for rc, expected in [(0, "adapter_completed"), (1, "delivery_failed")]:
                child.wait.return_value = rc
                result = roles.deliver_route(route, "ao-t", config={"machine": "local"})
                self.assertEqual(result["status"], expected)

    def test_legacy_executor_uses_original_directory(self):
        session = "00000000-0000-4000-8000-000000000001"
        folder = pathlib.Path(self.temp.name) / "projects" / "test"
        folder.mkdir(parents=True)
        (folder / (session + ".jsonl")).write_text(
            "".join(json.dumps({"sessionId": session, "cwd": cwd}) + "\n"
                    for cwd in (self.temp.name, "/later")))
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.temp.name}):
            route = {"session": session, "executor": True}
            self.assertEqual(roles.claude_workspace(route, True), self.temp.name)
            self.assertIsNone(roles.claude_workspace(route, False))

    def test_ssh_timeout_is_not_queue_acceptance(self):
        route = {"role": "qa", "client": "codex", "session": "synthetic", "machine": "remote"}
        config = {"machine": "local", "ssh": {"remote": {"host": "test-host"}}}
        with mock.patch.object(roles.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 10)) as run:
            result = roles.deliver_route(route, "ao-t", config=config)
        self.assertEqual(result["status"], "delivery_timeout")
        self.assertEqual(result["command"][0], "ssh")
        run.assert_called_once()

    def test_cli_help_exposes_all_role_route_commands(self):
        help_text = roles.parser().format_help()
        for command in ("declare", "create", "bind", "send", "show", "history", "list"):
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
        root = pathlib.Path(self.temp.name)
        (root / ".beads").mkdir()
        shutil.copytree(ROOT / "scripts", root / "scripts")
        wrapper = str(root / "scripts/agentops_bd.sh")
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
