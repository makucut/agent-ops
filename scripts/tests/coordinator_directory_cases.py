#!/usr/bin/env python3
"""Offline cases for the read-only coordinator directory candidate."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import agentops_coordinators as directory  # noqa: E402


def main_record(
    task="ao-main-1",
    project="agent-ops",
    coordinator="model/client@machine",
    actor="actor-1",
    duty="release",
    status="open",
    updated="2026-12-17T08:00:00Z",
    title="Release coordination",
    scope="release and deployment",
    handoff="handoffs/release.md",
):
    return {
        "id": task,
        "project": project,
        "status": status,
        "title": title,
        "updated_at": updated,
        "metadata": {
            "kind": "main",
            "owner": "human",
            "project": project,
            "coordinator": coordinator,
            "coordinator_actor": actor,
            "coordinator_duty": duty,
            "coordinator_scope": scope,
            "handoff": handoff,
            "coordinator_route_id": "rt_private",
            "coordinator_route_fingerprint": "rt_private...",
        },
    }


def child_record(task="ao-main.1", parent="ao-main-1", project="agent-ops"):
    return {
        "id": task,
        "project": project,
        "status": "in_progress",
        "title": "Child work",
        "updated_at": "2026-12-17T08:01:00Z",
        "parent": parent,
        "metadata": {
            "kind": "subtask",
            "owner": "model/client@machine",
            "parent": parent,
            "project": project,
            "worker": "worker/model@other-machine",
            "worker_route_id": "rt_worker_private",
            "coordinator": "wrong/coordinator@child-machine",
            "coordinator_actor": "wrong-child-actor",
        },
    }


class CoordinatorDirectoryCases(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"AGENTOPS_ACTOR": "test-actor"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_list_supports_multiple_duties_duplicate_names_and_missing_text(self):
        records = [
            main_record(
                "ao-release-a",
                duty="release",
                coordinator="first/client@machine",
                actor="first-actor",
                updated="2026-12-17T08:00:00Z",
            ),
            main_record(
                "ao-release-b",
                duty="release",
                coordinator="second/client@machine",
                actor="second-actor",
                updated="2026-12-17T07:00:00Z",
            ),
            main_record(
                "ao-ci",
                duty="CI",
                coordinator="third/client@machine",
                actor="third-actor",
                updated="2026-12-17T06:00:00Z",
            ),
            dict(
                main_record(
                    "ao-missing-duty",
                    coordinator="fourth/client@machine",
                    actor="fourth-actor",
                    updated="2026-12-17T05:00:00Z",
                ),
                metadata={
                    "kind": "main",
                    "owner": "human",
                    "project": "agent-ops",
                    "coordinator": "fourth/client@machine",
                    "coordinator_actor": "fourth-actor",
                    "coordinator_route_id": "rt_private",
                },
            ),
        ]
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        page = source.read_directory()
        self.assertEqual(
            [item["main_task"] for item in page["items"]],
            ["ao-release-a", "ao-release-b", "ao-ci", "ao-missing-duty"],
        )
        self.assertEqual(
            [item["coordinator"] for item in page["items"] if item["main_task"].startswith("ao-release")],
            ["first/client@machine", "second/client@machine"],
        )
        missing = next(
            item for item in page["items"] if item["main_task"] == "ao-missing-duty"
        )
        self.assertEqual(missing["duty"], directory.MISSING_DUTY)
        self.assertTrue(all(item["candidate_only"] for item in page["items"]))
        rendered = json.dumps(page, ensure_ascii=False)
        self.assertNotIn("rt_private", rendered)

    def test_find_matches_handoff_location_and_optional_fields_change_snapshot(self):
        records = [
            main_record(
                "ao-release",
                duty="release",
                scope="release and deployment",
                handoff="handoffs/release.md",
            ),
        ]
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        page = source.read_directory(query="handoffs/release.md")
        self.assertEqual([item["main_task"] for item in page["items"]], ["ao-release"])
        first = source.read_directory()
        records[0]["metadata"]["handoff"] = "handoffs/release-v2.md"
        with self.assertRaisesRegex(directory.BriefError, "snapshot changed"):
            source.read_directory(expected_snapshot=first["snapshot"])

    def test_duty_write_updates_optional_fields_and_preserves_other_metadata(self):
        record = main_record(
            "ao-main-1",
            coordinator="ci/client@machine",
            actor="ci-actor",
        )
        record["metadata"].update(
            {
                "coordinator_route_id": "rt_old_private",
                "coordinator_route_fingerprint": "rt_old_private...",
                "external_visible": False,
            }
        )
        record["metadata"].pop("coordinator_duty")
        record["metadata"].pop("coordinator_scope")
        record["metadata"].pop("handoff")
        updates = []

        def update_backend(command):
            updates.append(list(command))
            for index, argument in enumerate(command):
                if argument == "--set-metadata" and index + 1 < len(command):
                    key, value = command[index + 1].split("=", 1)
                    record["metadata"][key] = value
            return record

        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            show_backend=lambda task_id: record,
            update_backend=update_backend,
        )
        result = source.write_duty(
            "ao-main-1",
            duty="release",
            scope="release and deployment",
            handoff="handoffs/release.md",
        )
        command = updates[0]
        self.assertIn("--actor", command)
        self.assertIn("test-actor", command)
        self.assertIn("--if-status", command)
        self.assertIn("open", command)
        self.assertIn("--set-metadata", command)
        self.assertIn("coordinator_duty=release", command)
        self.assertIn("coordinator_scope=release and deployment", command)
        self.assertIn("handoff=handoffs/release.md", command)
        self.assertNotIn("coordinator=ci/client@machine", command)
        self.assertNotIn("coordinator_route_id=rt_old_private", command)
        self.assertEqual(result["candidate"]["duty"], "release")
        self.assertEqual(result["candidate"]["scope"], "release and deployment")
        self.assertEqual(result["candidate"]["handoff"], "handoffs/release.md")
        self.assertEqual(result["candidate"]["coordinator"], "ci/client@machine")
        self.assertEqual(
            record["metadata"]["coordinator_route_id"], "rt_old_private"
        )
        self.assertEqual(record["metadata"]["external_visible"], False)

    def test_duty_write_rejects_non_human_main_closed_and_empty_updates(self):
        record = main_record("ao-main-1")
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            show_backend=lambda task_id: record,
        )
        with self.assertRaisesRegex(directory.BriefError, "at least one duty field"):
            source.write_duty("ao-main-1")

        child = child_record()
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            show_backend=lambda task_id: child,
        )
        with self.assertRaisesRegex(directory.BriefError, "not a human main task"):
            source.write_duty("ao-main.1", duty="release")

        record["status"] = "closed"
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            show_backend=lambda task_id: record,
        )
        with self.assertRaisesRegex(directory.BriefError, "closed task history"):
            source.write_duty("ao-main-1", duty="release")

    def test_missing_optional_fields_do_not_block_and_unset_can_clear(self):
        record = main_record("ao-main-1")
        record["metadata"].pop("coordinator_duty")
        record["metadata"].pop("coordinator_scope")
        record["metadata"].pop("handoff")

        def update_backend(command):
            for index, argument in enumerate(command):
                if argument == "--unset-metadata" and index + 1 < len(command):
                    record["metadata"].pop(command[index + 1], None)
            return record

        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            show_backend=lambda task_id: record,
            update_backend=update_backend,
        )
        result = source.write_duty(
            "ao-main-1", unset_duty=True, unset_scope=True, unset_handoff=True
        )
        self.assertEqual(result["candidate"]["duty"], directory.MISSING_DUTY)
        self.assertEqual(result["candidate"]["scope"], "")
        self.assertEqual(result["candidate"]["handoff"], directory.MISSING_DUTY)
        self.assertTrue(result["candidate_only"])

    def test_find_matches_duty_name_and_multi_word_query(self):
        records = [
            main_record("ao-ci", duty="CI and deployment", coordinator="ci/client@machine"),
            main_record("ao-doc", duty="documentation", coordinator="docs/client@machine"),
        ]
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        page = source.read_directory(query="ci deployment")
        self.assertEqual([item["main_task"] for item in page["items"]], ["ao-ci"])
        page = source.read_directory(query="docs/client")
        self.assertEqual([item["main_task"] for item in page["items"]], ["ao-doc"])

    def test_closed_history_is_optional_and_route_changes_do_not_merge_roles(self):
        old = main_record(
            "ao-release-old",
            duty="release",
            coordinator="old/client@machine",
            actor="old-actor",
            status="closed",
            updated="2026-12-16T08:00:00Z",
        )
        new = main_record(
            "ao-release-new",
            duty="release",
            coordinator="new/client@machine",
            actor="new-actor",
            status="open",
            updated="2026-12-17T08:00:00Z",
        )
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: [old, new],
        )
        current = source.read_directory()
        self.assertEqual([item["main_task"] for item in current["items"]], ["ao-release-new"])
        history = source.read_directory(include_closed=True)
        self.assertEqual(
            [(item["main_task"], item["coordinator"]) for item in history["items"]],
            [
                ("ao-release-new", "new/client@machine"),
                ("ao-release-old", "old/client@machine"),
            ],
        )

    def test_directory_reads_new_and_legacy_duty_fields(self):
        records = [
            main_record(
                "ao-new-duty",
                duty="release",
                coordinator="new/client@machine",
                actor="new-actor",
            ),
            main_record(
                "ao-legacy-duty",
                duty="CI",
                coordinator="old/client@machine",
                actor="old-actor",
                updated="2026-12-16T08:00:00Z",
            ),
        ]
        records[0]["metadata"].pop("coordinator_duty")
        records[0]["metadata"]["duty"] = "release"
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        page = source.read_directory()
        rows = {item["main_task"]: item for item in page["items"]}
        self.assertEqual(rows["ao-new-duty"]["duty"], "release")
        self.assertEqual(rows["ao-legacy-duty"]["duty"], "CI")

    def test_optional_project_filter_can_read_multiple_projects(self):
        records = [
            main_record("ao-agent-ops", project="agent-ops"),
            main_record("ao-other", project="other-project"),
        ]
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy(None),
            list_backend=lambda _include_closed: records,
        )
        page = source.read_directory()
        self.assertEqual(len(page["items"]), 2)
        self.assertEqual(page["authorization_omitted"], 0)

    def test_coordinator_route_change_invalidates_snapshot(self):
        records = [main_record("ao-main-1", coordinator="old/client@machine", actor="old-actor")]
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        first = source.read_directory()
        records[0]["metadata"]["coordinator"] = "new/client@machine"
        records[0]["metadata"]["coordinator_actor"] = "new-actor"
        with self.assertRaisesRegex(directory.BriefError, "snapshot changed"):
            source.read_directory(expected_snapshot=first["snapshot"])
        refreshed = source.read_directory()
        self.assertEqual(refreshed["items"][0]["coordinator"], "new/client@machine")
        self.assertEqual(refreshed["items"][0]["coordinator_actor"], "new-actor")
        self.assertNotIn("old/client@machine", json.dumps(refreshed, ensure_ascii=False))

    def test_unauthorized_project_and_role_are_omitted_or_rejected(self):
        records = [
            main_record("ao-authorized", project="agent-ops"),
            main_record("ao-forbidden", project="other-project"),
        ]
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        page = source.read_directory()
        self.assertEqual([item["main_task"] for item in page["items"]], ["ao-authorized"])
        self.assertEqual(page["authorization_omitted"], 1)

        def forbidden(_include_closed):
            raise AssertionError("backend must not run after role rejection")

        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy(
                {"agent-ops"}, actor_role="worker", allowed_roles={"coordinator"}
            ),
            list_backend=forbidden,
        )
        with self.assertRaisesRegex(directory.BriefError, "role is not authorized"):
            source.read_directory()

    def test_pagination_and_snapshot_drift_are_bounded(self):
        records = [
            main_record(
                "ao-main-%03d" % index,
                updated="2026-12-17T%02d:00:00Z" % (index % 24),
            )
            for index in range(100)
        ]
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        first = source.read_directory()
        self.assertLessEqual(len(first["items"]), directory.MAX_INDEX_ITEMS)
        collected = [item["main_task"] for item in first["items"]]
        cursor = first["cursor"]
        while cursor < 100:
            page = source.read_directory(
                cursor=cursor, expected_snapshot=first["snapshot"]
            )
            collected.extend(item["main_task"] for item in page["items"])
            cursor = page["cursor"]
        self.assertEqual(len(collected), 100)
        self.assertEqual(len(set(collected)), 100)
        records[0]["updated_at"] = "2026-12-17T23:59:00Z"
        with self.assertRaisesRegex(directory.BriefError, "snapshot changed"):
            source.read_directory(cursor=first["cursor"], expected_snapshot=first["snapshot"])

    def test_parent_reverse_lookup_uses_parent_not_child_worker(self):
        parent = main_record(
            "ao-main-1",
            coordinator="parent/client@machine",
            actor="parent-actor",
            duty="release",
        )
        child = child_record()
        records = {"ao-main.1": child, "ao-main-1": parent}

        def show(task_id):
            return records[task_id]

        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}), show_backend=show
        )
        result = source.read_parent("ao-main.1")
        self.assertEqual(result["parent_task"], "ao-main-1")
        self.assertEqual(result["candidate"]["coordinator"], "parent/client@machine")
        self.assertEqual(result["candidate"]["duty"], "release")
        rendered = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("worker_route_id", rendered)
        self.assertNotIn("rt_worker_private", rendered)
        self.assertNotIn("wrong-child-actor", rendered)

    def test_parent_without_registered_coordinator_returns_no_candidate(self):
        parent = main_record("ao-main-1")
        parent["metadata"].pop("coordinator")
        parent["metadata"].pop("coordinator_actor")
        child = child_record()
        records = {"ao-main.1": child, "ao-main-1": parent}

        def show(task_id):
            return records[task_id]

        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}), show_backend=show
        )
        result = source.read_parent("ao-main.1")
        self.assertIsNone(result["candidate"])
        self.assertTrue(any("no candidate" in notice for notice in result["notices"]))

    def test_command_is_read_only_project_filtered_and_bounded(self):
        records = [main_record("ao-main-1")]
        with tempfile.TemporaryDirectory() as temporary:
            list_path = os.path.join(temporary, "list.json")
            arguments_path = os.path.join(temporary, "arguments")
            ao_path = os.path.join(temporary, "ao")
            with open(list_path, "w", encoding="utf-8") as output:
                json.dump(records, output)
            with open(ao_path, "w", encoding="utf-8") as output:
                output.write("#!/bin/sh\n")
                output.write("printf '%s\\n' \"$@\" > " + arguments_path + "\n")
                output.write("cat " + list_path + "\n")
            os.chmod(ao_path, 0o700)
            environment = dict(os.environ)
            environment["AGENTOPS_AO_BIN"] = ao_path
            process = subprocess.run(
                [
                    sys.executable,
                    os.path.join(ROOT, "scripts", "agentops_coordinators.py"),
                    "list",
                    "--project",
                    "agent-ops",
                ],
                capture_output=True,
                text=True,
                env=environment,
                check=False,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            with open(arguments_path, encoding="utf-8") as output:
                arguments = output.read().splitlines()
            self.assertIn("--readonly", arguments)
            self.assertIn("project=agent-ops", arguments)
            self.assertIn("100", arguments)
            self.assertNotIn("--all", arguments)
            payload = json.loads(process.stdout)
            self.assertEqual(payload["items"][0]["main_task"], "ao-main-1")
            self.assertTrue(payload["candidate_only"])


if __name__ == "__main__":
    unittest.main()
