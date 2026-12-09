#!/usr/bin/env python3
"""Offline tests for the external web read model."""

import json
import os
import pathlib
import sys
import tempfile
import textwrap
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agentops_web


class WebReadCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.issues_path = self.root / "issues.json"
        self.comments_path = self.root / "comments.json"
        self.bd = self.root / "bd"
        self.bd.write_text(
            textwrap.dedent(
                """\
                #!/bin/sh
                set -eu
                while [ "${1:-}" = "--actor" ]; do
                  shift 2
                done
                case "${1:-}" in
                  list) cat "$FAKE_ISSUES" ;;
                  show|comments)
                    if [ "$1" = comments ]; then
                      cat "$FAKE_COMMENTS"
                    else
                      cat "$FAKE_ISSUES"
                    fi
                    ;;
                  *) exit 2 ;;
                esac
                """
            ),
            encoding="utf-8",
        )
        self.bd.chmod(0o755)
        self.env = os.environ.copy()
        self.env["FAKE_ISSUES"] = str(self.issues_path)
        self.env["FAKE_COMMENTS"] = str(self.comments_path)

    def tearDown(self):
        self.temp.cleanup()

    def write_data(self):
        self.issues_path.write_text(
            json.dumps(
                [
                    {
                        "id": "ao-main",
                        "title": "Public project",
                        "status": "open",
                        "metadata": {
                            "kind": "main",
                            "owner": "human",
                            "project": "demo",
                            "web_access": "readonly",
                            "web_slug": "demo",
                            "web_title": "Demo project",
                            "web_summary": "Shared work",
                            "coordinator_actor": "internal-secret",
                        },
                    },
                    {
                        "id": "ao-main.1",
                        "title": "Internal fallback title",
                        "description": "raw internal description",
                        "parent": "ao-main",
                        "status": "open",
                        "labels": ["api"],
                        "created_at": "2026-12-10T00:00:00Z",
                        "updated_at": "2026-12-10T01:00:00Z",
                        "metadata": {
                            "kind": "subtask",
                            "parent": "ao-main",
                            "project": "demo",
                            "owner": "gpt/codex@machine",
                            "external_visible": True,
                            "external_title": "Shared API contract",
                            "external_summary": "Confirm the request shape.",
                            "external_claimable": True,
                            "worker_route_id": "rt_secret",
                        },
                    },
                    {
                        "id": "ao-main.2",
                        "title": "Hidden task",
                        "parent": "ao-main",
                        "status": "open",
                        "metadata": {
                            "project": "demo",
                            "external_visible": False,
                        },
                    },
                    {
                        "id": "ao-main.4",
                        "title": "Default-visible task",
                        "parent": "ao-main",
                        "status": "open",
                        "updated_at": "2026-12-10T02:00:00Z",
                        "metadata": {
                            "kind": "subtask",
                            "parent": "ao-main",
                            "project": "demo",
                            "external_summary": "Visible without an explicit flag.",
                        },
                    },
                    {
                        "id": "ao-private",
                        "title": "Private task",
                        "parent": "ao-main",
                        "status": "open",
                        "updated_at": "2026-12-10T03:00:00Z",
                        "metadata": {
                            "kind": "private",
                            "parent": "ao-main",
                            "project": "demo",
                            "external_visible": True,
                            "external_summary": "Private work must stay hidden.",
                        },
                    },
                    {
                        "id": "ao-other",
                        "title": "Other project",
                        "status": "open",
                        "metadata": {
                            "kind": "main",
                            "owner": "human",
                            "project": "other",
                            "web_access": "readonly",
                        },
                    },
                ]
            ),
            encoding="utf-8",
        )
        self.comments_path.write_text(
            json.dumps(
                [
                    {
                        "id": "c1",
                        "author": "web-access:wa_1",
                        "text": agentops_web.EXTERNAL_COMMENT_PREFIX
                        + "Visible collaborator comment",
                        "created_at": "2026-12-10T02:00:00Z",
                    },
                    {
                        "id": "c2",
                        "author": "coordinator",
                        "text": "internal comment",
                    },
                ]
            ),
            encoding="utf-8",
        )

    def client(self):
        return agentops_web.BdClient(command=str(self.bd), env=self.env)

    def test_projects_and_tasks_fail_closed(self):
        self.write_data()
        client = self.client()
        issues = client.list_issues()
        projects = agentops_web.project_records(issues)
        self.assertEqual([row["project"] for row in projects], ["demo", "other"])
        demo = agentops_web.find_project(projects, "demo")
        tasks = agentops_web.project_tasks(issues, demo)
        self.assertEqual(
            {row["id"] for row in tasks},
            {"ao-main", "ao-main.1", "ao-main.4"},
        )
        self.assertNotIn("ao-main.2", {row["id"] for row in tasks})
        self.assertNotIn("ao-private", {row["id"] for row in tasks})

    def test_public_task_excludes_internal_fields_and_comments(self):
        self.write_data()
        client = self.client()
        issues = client.list_issues()
        demo = agentops_web.find_project(agentops_web.project_records(issues), "demo")
        issue = agentops_web.find_public_task(issues, demo, "ao-main.1")
        row = agentops_web.public_task(
            demo,
            issue,
            web_base_url="https://task.example",
            comments=client.comments("ao-main.1"),
            access_id="wa_1",
            api_base_url="https://api.example",
        )
        serialized = json.dumps(row)
        self.assertEqual(row["title"], "Shared API contract")
        self.assertEqual(row["kind"], "subtask")
        self.assertTrue(row["claimable"])
        self.assertEqual(
            [item["text"] for item in row["comments"]],
            ["Visible collaborator comment", "internal comment"],
        )
        self.assertNotIn("raw internal description", serialized)
        self.assertNotIn("coordinator_actor", serialized)
        self.assertNotIn("worker_route_id", serialized)
        self.assertIn("internal comment", serialized)
        self.assertEqual(
            row["links"]["web"],
            "https://task.example/p/demo/tasks/ao-main.1",
        )
        self.assertEqual(
            row["links"]["self"],
            "https://api.example/api/v1/projects/demo/tasks/ao-main.1",
        )
        default_claim = dict(issue)
        default_claim["metadata"] = {
            "kind": "subtask",
            "parent": "ao-main",
            "project": "demo",
        }
        self.assertTrue(agentops_web.task_claimable(demo, default_claim))
        default_claim["metadata"]["external_claimable"] = False
        self.assertFalse(agentops_web.task_claimable(demo, default_claim))

    def test_filter_and_pagination(self):
        rows = [
            {"title": "Shared contract", "external_summary": "API", "status": "open"},
            {"title": "Closed task", "external_summary": "", "status": "closed"},
        ]
        selected = agentops_web.filter_public_tasks(rows, query="api", status="open")
        self.assertEqual(selected, [rows[0]])
        page = agentops_web.page_rows(rows, limit=1, offset=1)
        self.assertEqual(page["items"], [rows[1]])
        self.assertIsNone(page["next_offset"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
