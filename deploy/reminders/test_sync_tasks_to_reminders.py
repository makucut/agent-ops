#!/usr/bin/env python3
"""AppleScript 生成器的离线回归测试；不访问 macOS 提醒事项。"""
import importlib.util
import pathlib
import unittest


HERE = pathlib.Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "sync_tasks_to_reminders", HERE / "sync_tasks_to_reminders.py"
)
SYNC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SYNC)


def issue():
    return {
        "id": "ao-test",
        "task": "验证提醒增量同步",
        "kind": "task",
        "status": "doing",
        "evidence": "test evidence",
        "owner": "human",
        "worker": "gpt-5/codex@server.local",
        "updated_at": "2026-12-07T05:00:00Z",
        "closed_at": "",
    }


class IncrementalAppleScriptTests(unittest.TestCase):
    def test_script_never_deletes_reminders(self):
        script = SYNC.build_applescript([issue()])
        self.assertNotIn("delete", script.lower())

    def test_existing_reminder_is_found_by_stable_issue_id(self):
        script = SYNC.build_applescript([issue()])
        self.assertIn('set taskMarker to "agentops-id: ao-test"', script)
        self.assertIn('candidateBody contains taskMarker', script)

    def test_existing_index_is_read_once_not_per_task(self):
        script = SYNC.build_applescript([issue(), {**issue(), "id": "ao-test-2"}])
        self.assertEqual(script.count("set candidateNames to name of every reminder of L"), 1)
        self.assertEqual(script.count("set candidateBodies to body of every reminder of L"), 1)
        self.assertEqual(
            script.count("set candidateCompleted to completed of every reminder of L"), 1
        )

    def test_unchanged_reminder_uses_the_batched_index_without_property_reads(self):
        script = SYNC.build_applescript([issue()])
        self.assertIn("set currentCompleted to item matchedIndex of candidateCompleted", script)
        self.assertNotIn("name of rr", script)
        self.assertNotIn("body of rr", script)
        self.assertNotIn("completed of rr", script)
        self.assertEqual(script.count("set properties of reminder matchedIndex of L"), 1)

    def test_body_includes_owner_worker_and_evidence(self):
        body = SYNC.reminder_body(issue())
        self.assertIn("类型: task", body)
        self.assertIn("owner: human", body)
        self.assertIn("worker: gpt-5/codex@server.local", body)
        self.assertIn("证据: test evidence", body)

    def test_title_shows_visible_worker_signature(self):
        self.assertEqual(
            SYNC.reminder_title(issue()),
            "⏳ [gpt-5/codex@server.local] ao-test 验证提醒增量同步",
        )

    def test_unclaimed_title_falls_back_to_owner(self):
        row = issue()
        row["worker"] = "—"
        row["owner"] = "deepseek-flash/opencode@client-a.local"
        self.assertIn(
            "[deepseek-flash/opencode@client-a.local]",
            SYNC.reminder_title(row),
        )

    def test_rows_are_grouped_by_visible_agent_with_active_agent_first(self):
        rows = []
        for signature, status, updated_at in (
            ("a/model@host", "todo", "2026-12-07T05:01:00Z"),
            ("z/model@host", "doing", "2026-12-07T05:00:00Z"),
            ("a/model@host", "doing", "2026-12-07T05:02:00Z"),
            ("m/model@host", "done", "2026-12-07T05:03:00Z"),
        ):
            row = issue()
            row.update({
                "id": signature.split("/")[0] + "-" + status,
                "owner": signature,
                "worker": signature,
                "status": status,
                "updated_at": updated_at,
            })
            rows.append(row)

        ordered = SYNC.sort_reminder_rows(rows)
        signatures = [SYNC.visible_signature(row) for row in ordered]
        self.assertEqual(signatures, [
            "a/model@host",
            "a/model@host",
            "z/model@host",
            "m/model@host",
        ])
        self.assertEqual([row["status"] for row in ordered[:2]], ["doing", "todo"])

    def test_metadata_accepts_json_text(self):
        self.assertEqual(
            SYNC.metadata_of({"metadata": '{"kind":"private","owner":"local/model@host"}'}),
            {"kind": "private", "owner": "local/model@host"},
        )

    def test_completed_state_is_declarative(self):
        row = issue()
        row["status"] = "done"
        script = SYNC.build_applescript([row])
        self.assertIn("set taskDone to true", script)
        self.assertIn("completed:taskDone", script)

    def test_recent_board_keeps_all_active_and_limits_todo_and_closed(self):
        rows = []
        for index in range(12):
            row = issue()
            row["id"] = "ao-todo-%02d" % index
            row["status"] = "todo"
            row["updated_at"] = "2026-12-07T05:%02d:00Z" % index
            rows.append(row)
        for index in range(8):
            row = issue()
            row["id"] = "ao-done-%02d" % index
            row["status"] = "done"
            row["updated_at"] = "2026-12-06T05:%02d:00Z" % index
            row["closed_at"] = "2026-12-06T06:%02d:00Z" % index
            rows.append(row)
        for status in ("doing", "review", "blocked"):
            row = issue()
            row["id"] = "ao-%s" % status
            row["status"] = status
            rows.append(row)

        selected = SYNC.select_recent_rows(rows)
        ids = {row["id"] for row in selected}
        self.assertEqual(SYNC.RECENT_TODO + SYNC.RECENT_CLOSED + 3, len(selected))
        self.assertTrue({"ao-doing", "ao-review", "ao-blocked"} <= ids)
        self.assertIn("ao-todo-11", ids)
        self.assertNotIn("ao-todo-03", ids)
        self.assertIn("ao-done-07", ids)
        self.assertNotIn("ao-done-02", ids)

    def test_fingerprint_ignores_heartbeat_metadata(self):
        row = issue()
        before = SYNC.visible_fingerprint([row])
        row["last_heartbeat_at"] = "2026-12-07T05:59:00Z"
        after = SYNC.visible_fingerprint([row])
        self.assertEqual(before, after)

    def test_fingerprint_changes_when_visible_fields_change(self):
        row = issue()
        before = SYNC.visible_fingerprint([row])
        row["evidence"] = "new visible evidence"
        after = SYNC.visible_fingerprint([row])
        self.assertNotEqual(before, after)

    def test_sync_has_no_markdown_source_fallback(self):
        self.assertFalse(hasattr(SYNC, "parse_tasks"))
        self.assertFalse(hasattr(SYNC, "TASKS_PATH"))


if __name__ == "__main__":
    unittest.main()
