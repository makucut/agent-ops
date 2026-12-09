#!/usr/bin/env python3
"""Offline tests for project registry commands."""

import argparse
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agentops_project as project


def main_issue(root, *, project_id="agent-ops", main_id="ao-main"):
    return {
        "id": main_id,
        "title": "human main",
        "status": "open",
        "metadata": {
            "kind": "main",
            "owner": "human",
            "project": project_id,
            "project_root": str(root),
            "project_status": "active",
            "project_registered_at": "2026-12-09T00:00:00Z",
            "coordinator": "gpt-6.2/codex@this-machine",
            "coordinator_actor": "coordinator-actor",
            "coordinator_route_id": "rt_project",
        },
    }


class ProjectCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / "packages").mkdir()
        self.env = mock.patch.dict(
            os.environ,
            {
                "AGENTOPS_ACTOR": "coordinator-actor",
                "AGENTOPS_NOW": "2026-12-09T12:00:00Z",
            },
            clear=False,
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def register_args(self, **overrides):
        values = {
            "project": "agent-ops",
            "root": str(self.repo),
            "main": "ao-main",
            "dry_run": False,
            "json": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_register_updates_human_main_metadata(self):
        issue = main_issue(self.repo)
        with mock.patch.object(project, "read_issue", return_value=issue), \
             mock.patch.object(project, "load_projects", return_value=[]), \
             mock.patch.object(project, "update_metadata") as update:
            result = project.register_project(self.register_args())

        self.assertEqual("agent-ops", result["project"])
        self.assertEqual("active", result["status"])
        self.assertEqual(str(self.repo.resolve()), result["root"])
        values = update.call_args.args[2]
        self.assertEqual("agent-ops", values["project"])
        self.assertEqual(result["root"], values["project_root"])
        self.assertEqual("active", values["project_status"])

    def test_register_requires_current_coordinator_actor(self):
        issue = main_issue(self.repo)
        with mock.patch.object(project, "read_issue", return_value=issue), \
             mock.patch.object(project, "load_projects", return_value=[]):
            os.environ["AGENTOPS_ACTOR"] = "worker-actor"
            with self.assertRaisesRegex(project.ProjectError, "coordinator actor"):
                project.register_project(self.register_args())

    def test_register_rejects_duplicate_project(self):
        other = main_issue(self.root / "other", main_id="ao-other")
        with mock.patch.object(project, "read_issue", return_value=main_issue(self.repo)), \
             mock.patch.object(project, "load_projects", return_value=[
                 project.project_record(other)
             ]):
            with self.assertRaisesRegex(project.ProjectError, "already registered"):
                project.register_project(self.register_args())

    def test_register_rejects_duplicate_root(self):
        other = main_issue(self.repo, project_id="other", main_id="ao-other")
        with mock.patch.object(project, "read_issue", return_value=main_issue(self.repo)), \
             mock.patch.object(project, "load_projects", return_value=[
                 project.project_record(other)
             ]):
            with self.assertRaisesRegex(project.ProjectError, "project root"):
                project.register_project(self.register_args())

    def test_register_uses_client_cwd_for_relative_root(self):
        issue = main_issue(self.repo)
        os.environ["AGENTOPS_PROJECT_CWD"] = str(self.root)
        try:
            with mock.patch.object(project, "read_issue", return_value=issue), \
                 mock.patch.object(project, "load_projects", return_value=[]), \
                 mock.patch.object(project, "update_metadata") as update:
                project.register_project(self.register_args(root="repo"))
        finally:
            os.environ.pop("AGENTOPS_PROJECT_CWD", None)
        self.assertEqual(str(self.repo), update.call_args.args[2]["project_root"])

    def test_current_uses_longest_root_match(self):
        projects = [
            project.project_record(main_issue(self.root, project_id="parent")),
            project.project_record(main_issue(self.repo, project_id="child")),
        ]
        selected = project.resolve_current(projects, str(self.repo / "packages"))
        self.assertEqual("child", selected["project"])

    def test_current_rejects_equal_depth_ambiguity(self):
        projects = [
            project.project_record(main_issue(self.root, project_id="one")),
            project.project_record(main_issue(self.root, project_id="two")),
        ]
        with self.assertRaisesRegex(project.ProjectError, "ambiguous"):
            project.resolve_current(projects, str(self.root))

    def test_list_active_filters_status(self):
        active = project.project_record(main_issue(self.repo))
        inactive_issue = main_issue(self.root / "old", project_id="old")
        inactive_issue["metadata"]["project_status"] = "inactive"
        inactive = project.project_record(inactive_issue)
        with mock.patch.object(project, "load_projects", return_value=[active, inactive]), \
             mock.patch("builtins.print") as output:
            result = project.command_list(
                argparse.Namespace(active=True, json=True)
            )
        self.assertEqual(0, result)
        payload = json.loads(output.call_args.args[0])
        self.assertEqual(["agent-ops"], [row["project"] for row in payload["projects"]])

    def test_inherit_delegates_to_human_main(self):
        record = project.project_record(main_issue(self.repo))
        inherited = {
            "task": "ao-main",
            "dry_run": True,
            "active_subtasks": [],
        }
        with mock.patch.object(project, "load_projects", return_value=[record]), \
             mock.patch.object(project.inherit_ops, "inherit", return_value=inherited) as inherit, \
             mock.patch("builtins.print"):
            result = project.command_inherit(
                argparse.Namespace(
                    project="agent-ops",
                    session="new-session",
                    signature="",
                    dry_run=True,
                    json=True,
                )
            )
        self.assertEqual(0, result)
        self.assertEqual("ao-main", inherit.call_args.args[0].main)


if __name__ == "__main__":
    unittest.main()
