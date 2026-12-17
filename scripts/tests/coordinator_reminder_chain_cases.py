#!/usr/bin/env python3
"""Offline chain from coordinator duty maintenance through Reminders preview."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agentops_coordinators as directory  # noqa: E402
import importlib.util  # noqa: E402

_SPEC = importlib.util.spec_from_file_location(
    "sync_tasks_to_reminders",
    ROOT / "deploy" / "reminders" / "sync_tasks_to_reminders.py",
)
reminders = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(reminders)


def main_record(task, coordinator, actor, duty=None, legacy=False):
    metadata = {
        "kind": "main",
        "owner": "human",
        "project": "agent-ops",
        "coordinator": coordinator,
        "coordinator_actor": actor,
        "coordinator_machine": "same-machine.local",
    }
    if duty:
        key = "duty" if legacy else "coordinator_duty"
        metadata[key] = duty
    return {
        "id": task,
        "title": "project title",
        "status": "open",
        "updated_at": "2026-12-17T08:00:00Z",
        "metadata": metadata,
    }


def child_record(task, parent):
    return {
        "id": task,
        "title": "child work",
        "status": "in_progress",
        "assignee": "worker-actor",
        "updated_at": "2026-12-17T08:01:00Z",
        "metadata": {
            "kind": "subtask",
            "owner": "human",
            "parent": parent,
            "project": "agent-ops",
            "worker": "worker/codex",
            "worker_machine": "same-machine.local",
        },
    }


class CoordinatorReminderChainCases(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"AGENTOPS_ACTOR": "test-actor"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _records(self):
        return [
            main_record("ao-new", "release/codex", "release-actor", "release"),
            main_record("ao-legacy", "ci/codex", "ci-actor", "CI", legacy=True),
            child_record("ao-new.1", "ao-new"),
            child_record("ao-legacy.1", "ao-legacy"),
        ]

    def _write_duty(self, records):
        def apply_update(command):
            for index, argument in enumerate(command):
                if argument == "--set-metadata" and index + 1 < len(command):
                    key, value = command[index + 1].split("=", 1)
                    records[0]["metadata"][key] = value
            return records

        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            show_backend=lambda task_id: records[0],
            update_backend=apply_update,
        )
        source.write_duty(
            "ao-new",
            duty="release",
            scope="release and deployment",
            handoff="handoffs/release.md",
        )
        return source

    def test_maintenance_directory_and_preview_share_duty_fields(self):
        records = self._records()
        self._write_duty(records)
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        page = source.read_directory(query="release")
        self.assertEqual([item["main_task"] for item in page["items"]], ["ao-new"])
        self.assertEqual(page["items"][0]["duty"], "release")
        self.assertEqual(page["items"][0]["handoff"], "handoffs/release.md")

        rows = {row["id"]: row for row in reminders.parse_bd(records)}
        self.assertEqual(rows["ao-new.1"]["owner"], "release@same-machine.local")
        preview = reminders.render_preview(rows["ao-new.1"]).splitlines()
        self.assertEqual(len(preview), 5)
        self.assertEqual(preview[2], "owner: release@same-machine.local")

    def test_legacy_duty_records_remain_visible(self):
        records = self._records()
        source = directory.CoordinatorDirectorySource(
            directory.CoordinatorDirectoryPolicy({"agent-ops"}),
            list_backend=lambda _include_closed: records,
        )
        page = source.read_directory(query="CI")
        self.assertEqual([item["main_task"] for item in page["items"]], ["ao-legacy"])
        self.assertEqual(page["items"][0]["duty"], "CI")

        rows = {row["id"]: row for row in reminders.parse_bd(records)}
        self.assertEqual(rows["ao-legacy.1"]["owner"], "CI@same-machine.local")
        preview = reminders.render_preview(rows["ao-legacy.1"]).splitlines()
        self.assertEqual(preview[2], "owner: CI@same-machine.local")

    def test_same_machine_roles_and_repeated_parse_stay_distinct_and_stable(self):
        records = self._records()
        first = reminders.parse_bd(records)
        second = reminders.parse_bd(records)
        owners = {row["id"]: row["owner"] for row in first}
        self.assertEqual(owners["ao-new.1"], "release@same-machine.local")
        self.assertEqual(owners["ao-legacy.1"], "CI@same-machine.local")
        self.assertNotEqual(owners["ao-new.1"], owners["ao-legacy.1"])
        self.assertEqual(first, second)
        self.assertEqual(
            reminders.visible_fingerprint(first),
            reminders.visible_fingerprint(second),
        )
        ids = [(row["project"], row["id"]) for row in first]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
