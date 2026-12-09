#!/usr/bin/env python3
"""Offline behavior tests for coordinator inheritance."""

import copy
import os
import sys
import tempfile
import unittest
from argparse import Namespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import agentops_inherit as inherit  # noqa: E402


def issue(issue_id, status, metadata):
    return {
        "id": issue_id,
        "status": status,
        "metadata": copy.deepcopy(metadata),
    }


class FakeDatabase:
    def __init__(self):
        self.main = issue(
            "ao-main",
            "open",
            {
                "kind": "main",
                "owner": "human",
                "coordinator": "gpt-5/codex@old-machine",
                "coordinator_actor": "old-actor",
                "coordinator_session": "old-session",
                "coordinator_client": "codex",
                "coordinator_machine": "old-machine",
            },
        )
        self.children = [
            issue(
                "ao-main.1",
                "open",
                {
                    "kind": "subtask",
                    "parent": "ao-main",
                    "owner": "gpt-5/codex@old-machine",
                    "owner_actor": "old-actor",
                    "worker": "deepseek/codex@worker-machine",
                    "worker_actor": "worker-actor",
                    "worker_session": "worker-session",
                    "reviewer_session": "review-session",
                },
            ),
            issue(
                "ao-main.2",
                "closed",
                {
                    "kind": "subtask",
                    "parent": "ao-main",
                    "owner": "gpt-5/codex@old-machine",
                    "coordinator_session": "old-session",
                },
            ),
        ]
        self.comments = []
        self.updates = []
        self.comment_fields = []

    def read_issue(self, issue_id):
        if issue_id != "ao-main":
            raise AssertionError("unexpected issue: %s" % issue_id)
        return copy.deepcopy(self.main)

    def read_children(self, issue_id):
        if issue_id != "ao-main":
            raise AssertionError("unexpected parent: %s" % issue_id)
        return copy.deepcopy(self.children)

    def read_comments(self, issue_id):
        if issue_id != "ao-main":
            raise AssertionError("unexpected comments: %s" % issue_id)
        return copy.deepcopy(self.comments)

    def update_issue(self, actor, issue_id, values, unset=None):
        self.updates.append((actor, issue_id, copy.deepcopy(values)))
        target = self.main if issue_id == "ao-main" else next(
            item for item in self.children if item["id"] == issue_id
        )
        target["metadata"].update(values)
        for key in unset or []:
            target["metadata"].pop(key, None)

    def add_inherit_comment(self, actor, issue_id, fields):
        self.comment_fields.append((actor, issue_id, copy.deepcopy(fields)))
        body = ["```handoff inherit"]
        body.extend("%s: %s" % item for item in fields.items())
        body.append("```")
        self.comments.append({"text": "\n".join(body)})


class InheritCases(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.temp = tempfile.TemporaryDirectory()
        self.args = Namespace(
            main="ao-main",
            session="new-session",
            signature="gpt-6/codex@new-machine",
            dry_run=False,
            json=False,
        )

    def tearDown(self):
        self.temp.cleanup()

    def run_inherit(self):
        with mock.patch.dict(
            os.environ,
            {
                "AGENTOPS_ACTOR": "new-actor",
                "AGENTOPS_NOW": "2026-12-08T12:00:00Z",
                "AGENTOPS_ROUTE_VAULT": os.path.join(self.temp.name, "routes.json"),
            },
            clear=False,
        ), mock.patch.object(
            inherit, "read_issue", side_effect=self.db.read_issue
        ), mock.patch.object(
            inherit, "read_children", side_effect=self.db.read_children
        ), mock.patch.object(
            inherit, "read_comments", side_effect=self.db.read_comments
        ), mock.patch.object(
            inherit, "update_issue", side_effect=self.db.update_issue
        ), mock.patch.object(
            inherit, "add_inherit_comment", side_effect=self.db.add_inherit_comment
        ):
            return inherit.inherit(self.args)

    def test_dry_run_plans_without_writes(self):
        self.args.dry_run = True
        result = self.run_inherit()
        self.assertTrue(result["dry_run"])
        self.assertEqual(["ao-main.1", "ao-main"], result["changed"])
        self.assertEqual([], self.db.updates)
        self.assertEqual([], self.db.comment_fields)

    def test_inherit_updates_active_children_and_preserves_worker(self):
        result = self.run_inherit()
        self.assertFalse(result["dry_run"])
        self.assertEqual(["ao-main.1", "ao-main"], [item[1] for item in self.db.updates])

        child = self.db.children[0]["metadata"]
        self.assertEqual("new-actor", child["coordinator_actor"])
        self.assertTrue(child["coordinator_route_id"].startswith("rt_"))
        self.assertNotIn("coordinator_session", child)
        self.assertEqual("gpt-6/codex@new-machine", child["owner"])
        self.assertEqual("worker-session", child["worker_session"])
        self.assertEqual("worker-actor", child["worker_actor"])
        self.assertEqual("review-session", child["reviewer_session"])

        closed = self.db.children[1]["metadata"]
        self.assertEqual("old-session", closed["coordinator_session"])
        self.assertNotIn("owner_actor", closed)

        main = self.db.main["metadata"]
        self.assertEqual("new-actor", main["coordinator_actor"])
        self.assertTrue(main["coordinator_route_id"].startswith("rt_"))
        self.assertNotIn("coordinator_session", main)
        self.assertEqual("old-actor", main["handoff_from_actor"])
        self.assertEqual(
            inherit.fingerprint("old-session"),
            main["handoff_from_session_fingerprint"],
        )

        comment = self.db.comment_fields[0][2]
        self.assertEqual("new-actor", comment["new-actor"])
        self.assertEqual(inherit.fingerprint("new-session"), comment["new-session-fingerprint"])
        self.assertNotIn("new-session", comment.values())

    def test_second_run_is_idempotent(self):
        self.run_inherit()
        first_updates = list(self.db.updates)
        first_comments = list(self.db.comment_fields)

        self.db.updates.clear()
        self.db.comment_fields.clear()
        result = self.run_inherit()

        self.assertTrue(result["already_inherited"])
        self.assertEqual([], self.db.updates)
        self.assertEqual([], self.db.comment_fields)
        self.assertEqual(2, len(first_updates))
        self.assertEqual(1, len(first_comments))

    def test_default_signature_uses_old_coordinator(self):
        self.args.signature = ""
        self.run_inherit()
        self.assertEqual(
            "gpt-5/codex@old-machine",
            self.db.main["metadata"]["coordinator"],
        )

    def test_missing_old_session_is_rejected(self):
        self.db.main["metadata"].pop("coordinator_session")
        with self.assertRaisesRegex(inherit.InheritError, "coordinator_session"):
            self.run_inherit()

    def test_unexpected_child_owner_is_rejected(self):
        self.db.children[0]["metadata"]["owner"] = "other/codex@machine"
        with self.assertRaisesRegex(inherit.InheritError, "not the coordinator"):
            self.run_inherit()
        self.assertEqual([], self.db.updates)


if __name__ == "__main__":
    unittest.main()
