#!/usr/bin/env python3
"""Offline tests for signed project handshake messages."""

import argparse
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agentops_message as message
import agentops_project as project
import agentops_route_vault as route_vault


class MessageCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.source_root = self.root / "source"
        self.target_root = self.root / "target"
        self.source_root.mkdir()
        self.target_root.mkdir()
        self.vault_path = self.root / "route-vault.json"
        self.issues = {
            "ao-source": self.project_issue(
                "ao-source",
                "source",
                self.source_root,
                "source-actor",
                "rt_source",
            ),
            "ao-target": self.project_issue(
                "ao-target",
                "target",
                self.target_root,
                "target-actor",
                "rt_target",
            ),
        }
        self.comments = []
        self.executions = []
        self.env = mock.patch.dict(
            os.environ,
            {
                "AGENTOPS_ACTOR": "source-actor",
                "AGENTOPS_NOW": "2026-12-09T12:00:00Z",
                "AGENTOPS_PROJECT_CWD": str(self.source_root),
                "AGENTOPS_PROJECT_MESSAGE_KEY": "test-project-message-key",
                "AGENTOPS_ROUTE_VAULT": str(self.vault_path),
            },
            clear=False,
        )
        self.env.start()
        self.patchers = [
            mock.patch.object(
                message.project,
                "load_projects",
                side_effect=self.load_projects,
            ),
            mock.patch.object(
                message.project,
                "read_issue",
                side_effect=self.read_issue,
            ),
            mock.patch.object(
                message,
                "build_delivery",
                side_effect=self.build_delivery,
            ),
            mock.patch.object(
                message.notify,
                "execute",
                side_effect=self.execute,
            ),
            mock.patch.object(
                message.notify,
                "run_ao",
                side_effect=self.run_ao,
            ),
        ]
        self.mocks = [patcher.start() for patcher in self.patchers]

    def tearDown(self):
        for patcher in reversed(self.patchers):
            patcher.stop()
        self.env.stop()
        self.temp.cleanup()

    def project_issue(
        self,
        issue_id,
        project_id,
        root,
        actor,
        route_id,
    ):
        return {
            "id": issue_id,
            "title": "%s main" % project_id,
            "status": "open",
            "metadata": {
                "kind": "main",
                "owner": "human",
                "project": project_id,
                "project_root": str(root),
                "project_status": "active",
                "project_registered_at": "2026-12-09T00:00:00Z",
                "coordinator": "gpt-6.2/codex@this-machine",
                "coordinator_actor": actor,
                "coordinator_route_id": route_id,
                "coordinator_client": "codex",
                "coordinator_machine": "this-machine",
            },
        }

    def load_projects(self):
        return [
            project.project_record(self.issues["ao-source"]),
            project.project_record(self.issues["ao-target"]),
        ]

    def read_issue(self, issue_id):
        return self.issues[issue_id]

    def build_delivery(self, args, target_issue, message_id):
        return message.notify.Delivery(
            True,
            0,
            "queued",
            message.notify.Route(
                "coordinator",
                target_issue["metadata"]["coordinator"],
                "session-secret",
                "codex",
                "this-machine",
                target_issue["metadata"]["coordinator_route_id"],
            ),
            ["codex", "queue", "--message", message.wake_message(message_id)],
            message=message.wake_message(message_id),
            transport="local",
        )

    def execute(self, delivery, timeout):
        self.executions.append((delivery, timeout))
        return delivery

    def run_ao(self, ao, args, capture=True, input_text=None):
        self.comments.append(
            {
                "ao": ao,
                "args": list(args),
                "input": input_text,
            }
        )
        return subprocess.CompletedProcess(
            [ao, *args],
            0,
            stdout="",
            stderr="",
        )

    def send_args(self, target="target", **overrides):
        values = {
            "project": target,
            "text": "Check the shared API contract.",
            "ao": str(self.root / "ao"),
            "config": str(self.root / "routes.json"),
            "json": False,
            "timeout": 1,
            "dry_run": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def reply_args(self, message_id, **overrides):
        values = {
            "message_id": message_id,
            "text": "Confirmed. We will use version two.",
            "ao": str(self.root / "ao"),
            "config": str(self.root / "routes.json"),
            "json": False,
            "timeout": 1,
            "dry_run": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def stored_messages(self):
        return route_vault.load()["project_messages"]

    def first_message(self):
        rows = list(self.stored_messages().values())
        self.assertEqual(1, len(rows))
        return rows[0]

    def test_send_stores_signed_lock_and_two_audit_comments(self):
        result = message.command_send(self.send_args())

        self.assertEqual(0, result)
        record = self.first_message()
        self.assertTrue(record["message_id"].startswith("pm_"))
        self.assertTrue(route_vault.verify_project_message(record))
        self.assertFalse(record["human_decision"])
        self.assertEqual("none", record["authority"])
        self.assertTrue(record["requires_human_approval"])
        self.assertEqual("coordinator", record["sender_role"])
        self.assertEqual("coordinator", record["recipient_role"])
        self.assertEqual("queued", record["delivery_reason"])
        self.assertEqual("queued", record["delivery_state"])
        lock = route_vault.project_lock("source", "target")
        self.assertEqual(record["message_id"], lock["message_id"])
        self.assertEqual(2, len(self.comments))
        self.assertEqual(
            ["ao-source", "ao-target"],
            [row["args"][1] for row in self.comments],
        )
        self.assertIn("human-decision: false", self.comments[0]["input"])
        self.assertIn("authority: none", self.comments[0]["input"])
        self.assertIn("requires-human-approval: true", self.comments[0]["input"])
        wake = self.executions[0][0].message
        self.assertEqual("ao message show %s" % record["message_id"], wake)

    def test_show_verifies_signature_and_needs_no_actor(self):
        message.command_send(self.send_args())
        record = self.first_message()
        os.environ.pop("AGENTOPS_ACTOR", None)

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = message.command_show(
                argparse.Namespace(message_id=record["message_id"], json=True)
            )

        self.assertEqual(0, result)
        payload = json.loads(output.getvalue())
        self.assertTrue(payload["signature_verified"])
        self.assertEqual("locked", payload["channel_state"])
        self.assertEqual(record["text"], payload["text"])

    def test_tampered_message_fails_signature_verification(self):
        message.command_send(self.send_args())
        record = self.first_message()
        data = route_vault.load()
        data["project_messages"][record["message_id"]]["text"] = "tampered"
        route_vault.write(data)

        with self.assertRaisesRegex(route_vault.VaultError, "signature"):
            route_vault.get_project_message(record["message_id"])

    def test_reverse_direction_is_locked_without_adapter_call(self):
        message.command_send(self.send_args())
        os.environ["AGENTOPS_ACTOR"] = "target-actor"
        os.environ["AGENTOPS_PROJECT_CWD"] = str(self.target_root)

        with self.assertRaisesRegex(message.MessageError, "channel_locked"):
            message.command_send(self.send_args(project="source"))

        self.assertEqual(1, len(self.executions))
        self.assertEqual(1, len(self.stored_messages()))

    def test_reply_marks_thread_replied_and_clears_lock(self):
        message.command_send(self.send_args())
        parent = self.first_message()
        os.environ["AGENTOPS_ACTOR"] = "target-actor"
        os.environ["AGENTOPS_PROJECT_CWD"] = str(self.target_root)

        result = message.command_reply(self.reply_args(parent["message_id"]))

        self.assertEqual(0, result)
        messages = self.stored_messages()
        parent = messages[parent["message_id"]]
        reply = messages[parent["reply_id"]]
        self.assertEqual("replied", parent["status"])
        self.assertEqual("reply", reply["message_type"])
        self.assertEqual(parent["message_id"], reply["parent_id"])
        self.assertEqual("target", reply["from_project"])
        self.assertEqual("source", reply["to_project"])
        self.assertIsNone(route_vault.project_lock("source", "target"))
        self.assertEqual(4, len(self.comments))
        self.assertEqual(2, len(self.executions))

    def test_expired_lock_permits_a_new_message(self):
        message.command_send(self.send_args())
        first = self.first_message()

        os.environ["AGENTOPS_NOW"] = "2026-12-09T13:00:01Z"
        result = message.command_send(
            self.send_args(text="The first window expired.")
        )

        self.assertEqual(0, result)
        self.assertEqual(2, len(self.stored_messages()))
        lock = route_vault.project_lock(
            "source",
            "target",
            at="2026-12-09T13:00:02Z",
        )
        self.assertNotEqual(first["message_id"], lock["message_id"])
        self.assertEqual(2, len(self.executions))

    def test_inactive_target_is_rejected(self):
        self.issues["ao-target"]["metadata"]["project_status"] = "inactive"
        with self.assertRaisesRegex(message.MessageError, "target project target is inactive"):
            message.command_send(self.send_args())

    def test_self_target_is_rejected(self):
        with self.assertRaisesRegex(message.MessageError, "must differ"):
            message.command_send(self.send_args(project="source"))

    def test_non_coordinator_actor_is_rejected(self):
        os.environ["AGENTOPS_ACTOR"] = "stranger"
        with self.assertRaisesRegex(message.MessageError, "coordinator actor"):
            message.command_send(self.send_args())

    def test_missing_route_does_not_store_message(self):
        failed = message.notify.Delivery(
            False,
            message.notify.EXIT_NO_ROUTE,
            "no-route",
            message.notify.Route("coordinator", "", "", "", ""),
            [],
        )
        with mock.patch.object(message, "build_delivery", return_value=failed):
            with self.assertRaisesRegex(message.MessageError, "no deliverable route"):
                message.command_send(self.send_args())

        self.assertEqual({}, self.stored_messages())
        self.assertEqual([], self.executions)

    def test_delivery_failure_clears_lock_for_retry(self):
        failed = message.notify.Delivery(
            False,
            message.notify.EXIT_UNAVAILABLE,
            "client-not-installed",
            message.notify.Route(
                "coordinator",
                "gpt-6.2/codex@this-machine",
                "session-secret",
                "codex",
                "this-machine",
                "rt_target",
            ),
            [],
            message="ao message show pm_failed",
            detail="codex missing",
        )
        self.mocks[2].side_effect = None
        self.mocks[2].return_value = self.build_delivery(
            None,
            self.issues["ao-target"],
            "pm_failed",
        )
        self.mocks[3].side_effect = None
        self.mocks[3].return_value = failed

        result = message.command_send(self.send_args())

        self.assertEqual(message.notify.EXIT_UNAVAILABLE, result)
        record = self.first_message()
        self.assertEqual("delivery_failed", record["status"])
        self.assertIsNone(route_vault.project_lock("source", "target"))

    def test_concurrent_top_level_messages_allow_one_store(self):
        first = message.signed_record(
            message_id="pm_concurrent_one",
            message_type="message",
            parent_id="",
            from_project="source",
            to_project="target",
            from_main="ao-source",
            to_main="ao-target",
            sender="gpt-6.2/codex@this-machine",
            recipient="gpt-6.2/codex@this-machine",
            body="first",
            sent_at="2026-12-09T12:00:00Z",
        )
        second = dict(first)
        second["message_id"] = "pm_concurrent_two"
        second["thread_id"] = second["message_id"]
        second["text"] = "second"
        second["signature_v1"] = route_vault.sign_project_message(second)
        records = []
        for name, record in (("one", first), ("two", second)):
            path = self.root / ("%s.json" % name)
            path.write_text(json.dumps(record), encoding="utf-8")
            records.append(path)

        code = (
            "import json,sys;"
            "sys.path.insert(0,%r);"
            "import agentops_route_vault as v;"
            "r=json.load(open(sys.argv[1],encoding='utf-8'));"
            "v.store_project_message(r)"
        ) % str(ROOT / "scripts")
        env = os.environ.copy()
        processes = [
            subprocess.Popen(
                [sys.executable, "-c", code, str(path)],
                cwd=str(ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for path in records
        ]
        results = [process.communicate(timeout=10) for process in processes]
        codes = [process.returncode for process in processes]

        self.assertEqual([0, 1], sorted(codes))
        errors = "\n".join(stderr for _stdout, stderr in results)
        self.assertIn("channel_locked", errors)
        self.assertEqual(1, len(self.stored_messages()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
