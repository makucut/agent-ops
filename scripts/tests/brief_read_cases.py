#!/usr/bin/env python3
"""Offline authorization and budget cases for coordinator briefs."""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import agentops_brief as brief  # noqa: E402


def synthetic_task(index, *, blocked=False, authorization="read-only"):
    return {
        "task": "ao-synth-%04d" % index,
        "project": "agent-ops",
        "status": "open",
        "revision": "r%04d" % index,
        "version": "synthetic-v1",
        "authorization": authorization,
        "sha": "%064d" % index,
        "rc": 0,
        "blocked": blocked,
        "result_ready": False,
        "instruction": "Follow the synthetic scope.",
        "evidence": "artifacts/ao-sample.234/synthetic.txt",
        "dependencies": [{"task": "ao-parent"}],
        "session": "secret-session",
        "token": "secret-token",
    }


class BriefReadCases(unittest.TestCase):
    def test_thousand_items_are_stable_bounded_and_repeatable(self):
        tasks = [synthetic_task(index) for index in range(999, -1, -1)]
        tasks[42].update(blocked=True, authorization="owner approved")
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        first = reader.read_page(tasks)
        self.assertEqual(len(first["items"]), 10)
        self.assertEqual(first["cursor"], 10)
        self.assertEqual(first["remaining"], 990)
        self.assertLessEqual(brief._json_size(first), brief.MAX_PAGE_BYTES)
        self.assertLessEqual(max(brief._json_size(item) for item in first["items"]), brief.MAX_ITEM_BYTES)
        self.assertEqual([item["task"] for item in first["items"]], sorted(item["task"] for item in first["items"]))
        repeats = [reader.read_page(tasks) for _ in range(10)]
        self.assertEqual(len({json.dumps(item, sort_keys=True) for item in repeats}), 1)
        self.assertEqual(
            sum(brief._json_size(item) for item in repeats),
            10 * brief._json_size(first),
        )
        all_items = []
        cursor = 0
        while cursor < len(tasks):
            page = reader.read_page(tasks, cursor)
            all_items.extend(page["items"])
            cursor = page["cursor"]
        self.assertEqual(len(all_items), 1000)
        self.assertEqual([item["task"] for item in all_items], sorted(item["task"] for item in all_items))
        self.assertEqual(sum(item["blocked"] for item in all_items), 1)
        self.assertEqual(sum(item["rc"] == 0 for item in all_items), 1000)
        self.assertEqual(sum(item["sha"] == "%064d" % 42 for item in all_items), 1)
        rendered = json.dumps(all_items, ensure_ascii=False)
        self.assertNotIn("secret-session", rendered)
        self.assertNotIn("secret-token", rendered)

    def test_default_list_excludes_closed_and_recent_index_includes_closed(self):
        tasks = [synthetic_task(index) for index in range(3)]
        tasks[0]["status"] = "closed"
        tasks[1]["status"] = "open"
        tasks[2]["status"] = "in_progress"
        for task in tasks:
            task.update(title="task %s" % task["task"], updated_at="2026-12-17T03:00:00Z")
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        default_page = reader.read_page(tasks)
        self.assertEqual([item["task"] for item in default_page["items"]], ["ao-synth-0001", "ao-synth-0002"])
        self.assertEqual(default_page["closed_omitted"], 1)
        self.assertEqual(default_page["authorization_omitted"], 0)
        full_page = reader.read_page(tasks, include_closed=True)
        self.assertEqual(len(full_page["items"]), 3)
        self.assertEqual(full_page["closed_omitted"], 0)
        recent = reader.read_recent_index(tasks)
        self.assertEqual(len(recent["items"]), 3)
        self.assertTrue(any(item["status"] == "closed" for item in recent["items"]))

    def test_detail_and_events_do_not_bypass_limits(self):
        task = synthetic_task(1)
        task["instruction"] = "x" * 20000
        task["evidence"] = "y" * 20000
        task["dependencies"] = [{"task": "ao-dep-%03d" % index} for index in range(30)]
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        detail = reader.read_detail(task)
        self.assertLessEqual(brief._json_size(detail), brief.MAX_ITEM_BYTES)
        self.assertFalse(detail["complete"])
        self.assertEqual(len(detail["dependencies"]), 10)
        self.assertEqual(detail["dependency_count"], 30)
        self.assertNotIn("x" * 1000, json.dumps(detail))
        events = [
            {
                "project": "agent-ops",
                "event": index,
                "task": "ao-synth-%04d" % index,
                "kind": "comment",
                "actor": "synthetic",
                "blocked": index == 5,
                "message": "z" * 20000 if index == 15 else "ok",
            }
            for index in range(20)
        ]
        page = reader.read_events(events)
        self.assertEqual(len(page["events"]), 10)
        self.assertLessEqual(brief._json_size(page), brief.MAX_PAGE_BYTES)
        self.assertLessEqual(max(brief._json_size(item) for item in page["events"]), brief.MAX_ITEM_BYTES)
        self.assertTrue(any(item["blocked"] for item in page["events"]))
        self.assertTrue(any("blocked event is present" in notice for notice in page["notices"]))

    def test_authorization_filter_and_revocation_do_not_leak(self):
        tasks = [synthetic_task(1), synthetic_task(2)]
        tasks[1]["project"] = "other-project"
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        page = reader.read_page(tasks)
        self.assertEqual([item["task"] for item in page["items"]], ["ao-synth-0001"])
        self.assertEqual(page["authorization_omitted"], 1)
        policy.revoke()
        with self.assertRaisesRegex(brief.BriefError, "role is not authorized"):
            reader.read_page(tasks)
        rendered = str(brief.BriefError("unauthorized"))
        self.assertNotIn("other-project", rendered)

    def test_missing_authorization_is_explicit_and_blocks_execution(self):
        task = synthetic_task(1)
        task["authorization"] = None
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        page = reader.read_page([task])
        self.assertIn("authorization", page["items"][0]["missing_fields"])
        self.assertTrue(any("incomplete brief is present" in notice for notice in page["notices"]))
        self.assertFalse(page["items"][0]["complete"])

    def test_invalid_cursor_and_errors_are_short(self):
        tasks = [synthetic_task(1)]
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        with self.assertRaisesRegex(brief.BriefError, "cursor is beyond"):
            reader.read_page(tasks, cursor=2)
        rendered = reader.read_error(RuntimeError("secret /private/path stack"))
        self.assertEqual(rendered["error"], "bounded_read_failed")
        self.assertNotIn("secret", json.dumps(rendered))


    def test_recent_index_paginates_616_items_and_keeps_light_fields(self):
        tasks = []
        for index in range(616):
            task = synthetic_task(index)
            task.update(
                title="Synthetic task %04d" % index,
                updated_at="2026-12-17T00:%02d:00Z" % (index % 60),
            )
            tasks.append(task)
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        first = reader.read_recent_index(tasks)
        self.assertEqual(len(first["items"]), brief.MAX_INDEX_ITEMS)
        self.assertEqual(first["cursor"], 50)
        self.assertEqual(first["remaining"], 566)
        self.assertLessEqual(brief._json_size(first), brief.MAX_PAGE_BYTES)
        self.assertEqual(
            set(first["items"][0]),
            {"task", "status", "title", "title_truncated"},
        )
        seen = []
        cursor = 0
        snapshot = None
        pages = 0
        while cursor < len(tasks):
            page = reader.read_recent_index(tasks, cursor, snapshot)
            snapshot = page["snapshot"]
            seen.extend(item["task"] for item in page["items"])
            cursor = page["cursor"]
            pages += 1
        self.assertEqual(len(seen), 616)
        self.assertEqual(len(set(seen)), 616)
        self.assertEqual(pages, 13)

    def test_recent_index_is_recent_first_and_breaks_ties_by_task_id(self):
        tasks = []
        for index in range(3):
            task = synthetic_task(index)
            task.update(
                title="same title",
                updated_at="2026-12-17T01:00:00Z",
                status="open",
            )
            tasks.append(task)
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        page = reader.read_recent_index(tasks)
        self.assertEqual(
            [item["task"] for item in page["items"]],
            ["ao-synth-0000", "ao-synth-0001", "ao-synth-0002"],
        )

    def test_recent_index_rejects_snapshot_drift_and_revocation(self):
        tasks = []
        for index in range(60):
            task = synthetic_task(index)
            task.update(
                title="T" * 300,
                updated_at="2026-12-17T02:00:00Z",
            )
            tasks.append(task)
        policy = brief.BriefPolicy({"agent-ops"})
        reader = brief.CoordinatorBriefReader(policy)
        first = reader.read_recent_index(tasks)
        self.assertTrue(all(item["title_truncated"] for item in first["items"]))
        tasks[0]["status"] = "in_progress"
        with self.assertRaisesRegex(brief.BriefError, "snapshot changed"):
            reader.read_recent_index(tasks, first["cursor"], first["snapshot"])
        unchanged = [task for task in tasks if task["task"] != tasks[0]["task"]]
        restarted = reader.read_recent_index(unchanged)
        self.assertLessEqual(restarted["cursor"], brief.MAX_INDEX_ITEMS)
        self.assertGreater(restarted["cursor"], 0)
        policy.revoke()
        with self.assertRaisesRegex(brief.BriefError, "role is not authorized"):
            reader.read_recent_index(tasks)


if __name__ == "__main__":
    unittest.main()
