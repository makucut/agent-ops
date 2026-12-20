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
        "project": "agent-ops",
        "task": "验证提醒增量同步",
        "kind": "task",
        "status": "doing",
        "brief": "test evidence",
        "owner": "gpt-6/codex@client-a.local",
        "worker": "gpt-5/codex@server.local",
        "updated_at": "2026-12-07T05:00:00Z",
        "closed_at": "",
    }


def bd_issue(issue_id="ao-child.1", parent="ao-main.1"):
    return {
        "id": issue_id,
        "title": "synthetic task",
        "description": "old dispatch text",
        "status": "in_progress",
        "assignee": "worker-session",
        "updated_at": "2026-12-17T01:00:00Z",
        "metadata": {
            "kind": "subtask",
            "parent": parent,
            "project": "agent-ops",
            "worker": "gpt-5/codex@server.local",
            "worker_client": "codex",
            "worker_machine": "client-a.local",
        },
    }


def main_issue(issue_id, coordinator, machine, title="registered duty"):
    return {
        "id": issue_id,
        "title": title,
        "status": "open",
        "metadata": {
            "kind": "main",
            "owner": "human",
            "coordinator": coordinator,
            "coordinator_machine": machine,
        },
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

    def test_matching_full_or_half_width_project_prefix_is_removed(self):
        row = issue()
        row["task"] = "agent-ops｜验证提醒增量同步"
        self.assertEqual(
            SYNC.reminder_title(row),
            "ao-test : agent-ops | 验证提醒增量同步",
        )
        row["task"] = "agent-ops | 验证提醒增量同步"
        self.assertEqual(
            SYNC.reminder_title(row),
            "ao-test : agent-ops | 验证提醒增量同步",
        )

    def test_five_line_card_uses_project_id_owner_worker_and_brief(self):
        row = issue()
        self.assertEqual(
            SYNC.reminder_title(row),
            "ao-test : agent-ops | 验证提醒增量同步",
        )
        self.assertEqual(
            SYNC.reminder_body(row).splitlines(),
            [
                "状态: doing",
                "owner: gpt-6/codex@client-a.local",
                "worker: gpt-5/codex@server.local",
                "brief: test evidence",
            ],
        )
        self.assertEqual(
            SYNC.render_preview(row).splitlines(),
            [
                SYNC.reminder_title(row),
                *SYNC.reminder_body(row).splitlines(),
            ],
        )

    def test_registered_owner_is_bound_to_parent_not_machine(self):
        issues = [
            main_issue("ao-main.1", "coordinator-a/codex", "same-machine.local", "duty a"),
            main_issue("ao-main.2", "coordinator-b/codex", "same-machine.local", "duty b"),
            bd_issue("ao-child.1", "ao-main.1"),
            bd_issue("ao-child.2", "ao-main.2"),
        ]
        rows = SYNC.parse_bd(issues)
        owners = {row["id"]: row["owner"] for row in rows}
        self.assertEqual(owners["ao-child.1"], "duty a@same-machine.local")
        self.assertEqual(owners["ao-child.2"], "duty b@same-machine.local")
        self.assertNotEqual(owners["ao-child.1"], owners["ao-child.2"])
        self.assertEqual(owners["ao-main.1"], "duty a@same-machine.local")
        self.assertEqual(owners["ao-main.2"], "duty b@same-machine.local")
        registry = SYNC.coordinator_registry(issues)
        self.assertEqual(registry["ao-main.1"]["duty"], "duty a")
        self.assertEqual(registry["ao-main.2"]["duty"], "duty b")
        rendered = "\n".join(SYNC.reminder_body(row) for row in rows)
        self.assertNotIn("worker-session", rendered)
        self.assertNotIn("coordinator_session", rendered)
        self.assertNotIn("coordinator-a/codex", rendered)
        self.assertNotIn("coordinator-b/codex", rendered)

    def test_coordinator_duty_prefers_new_field_and_falls_back_to_legacy(self):
        issues = [
            main_issue("ao-main.1", "release/codex", "same-machine.local", "project title"),
            main_issue("ao-main.2", "ci/codex", "same-machine.local", "legacy project"),
            bd_issue("ao-child.1", "ao-main.1"),
            bd_issue("ao-child.2", "ao-main.2"),
        ]
        issues[0]["metadata"]["coordinator_duty"] = "release"
        issues[0]["metadata"]["duty"] = "ignored legacy"
        issues[1]["metadata"]["duty"] = "CI"
        rows = SYNC.parse_bd(issues)
        owners = {row["id"]: row["owner"] for row in rows}
        self.assertEqual(owners["ao-child.1"], "release@same-machine.local")
        self.assertEqual(owners["ao-child.2"], "CI@same-machine.local")
        registry = SYNC.coordinator_registry(issues)
        self.assertEqual(registry["ao-main.1"]["duty"], "release")
        self.assertEqual(registry["ao-main.2"]["duty"], "CI")

    def test_unclaimed_worker_and_unregistered_owner_are_explicit(self):
        unregistered = bd_issue("ao-child.3", "ao-missing")
        unregistered["assignee"] = ""
        unregistered["metadata"].pop("worker")
        rows = SYNC.parse_bd([unregistered])
        self.assertEqual(rows[0]["owner"], SYNC.UNVERIFIED_OWNER)
        self.assertEqual(rows[0]["worker"], SYNC.UNCLAIMED_WORKER)

    def test_duplicate_project_and_visible_id_keep_latest_row_only(self):
        old = bd_issue("ao-child.1", "ao-main.1")
        new = bd_issue("ao-child.1", "ao-main.1")
        new["updated_at"] = "2026-12-17T02:00:00Z"
        rows = SYNC.deduplicate_rows([old, new])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["updated_at"], new["updated_at"])

    def test_same_visible_id_in_different_projects_stays_separate(self):
        first = issue()
        second = issue()
        second.update({"project": "makucut", "task": "different project"})
        rows = SYNC.deduplicate_rows([first, second])
        self.assertEqual(len(rows), 2)
        script = SYNC.build_applescript(rows)
        self.assertIn('set taskTitleKey to "ao-test : agent-ops |"', script)
        self.assertIn('set taskTitleKey to "ao-test : makucut |"', script)

    def test_closed_task_uses_close_reason_over_nonstandard_result(self):
        row = issue()
        row["status"] = "done"
        row["brief"] = "PASS closed after owner review"
        comments = [
            {
                "text": "```handoff-result\nstatus: ok\nnotes: nonstandard result\n```",
            }
        ]
        self.assertEqual(
            SYNC.latest_progress_brief(comments, closed_reason=row["brief"]),
            "PASS closed after owner review",
        )

    def test_open_task_uses_latest_standard_result_and_has_safe_fallback(self):
        comments = [
            {
                "text": "```handoff result\nstatus: blocked\nnotes: first result\n```",
            },
            {
                "text": "```handoff result\nstatus: ok\nnotes: latest result\n```",
            },
        ]
        self.assertEqual(SYNC.latest_progress_brief(comments), "latest result")
        self.assertEqual(SYNC.latest_progress_brief([]), SYNC.NO_PROGRESS)

    def test_result_for_another_task_is_not_used_as_progress(self):
        comments = [
            {
                "text": "```handoff result\ntask: ao-other\nstatus: ok\nnotes: wrong task\n```",
            }
        ]
        self.assertEqual(
            SYNC.latest_progress_brief(comments, issue_id="ao-test"),
            SYNC.NO_PROGRESS,
        )

    def test_refresh_briefs_reads_only_selected_rows_and_reuses_close_reason(self):
        open_row = issue()
        closed_row = issue()
        closed_row.update({"id": "ao-closed", "status": "done", "brief": "owner close reason"})
        calls = []

        def loader(issue_id):
            calls.append(issue_id)
            return [
                {
                    "text": "```handoff result\nstatus: ok\nnotes: current progress\n```",
                }
            ]

        rows = SYNC.refresh_briefs([open_row, closed_row], comments_loader=loader)
        self.assertEqual(calls, ["ao-test"])
        self.assertEqual(rows[0]["brief"], "current progress")
        self.assertEqual(rows[1]["brief"], "owner close reason")

    def test_existing_reminder_is_found_by_new_title_key_or_old_body_marker(self):
        script = SYNC.build_applescript([issue()])
        self.assertIn('set taskTitleKey to "ao-test : agent-ops |"', script)
        self.assertIn("candidateBody contains taskMarker", script)
        self.assertIn("candidateName starts with taskTitleKey", script)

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
        row["brief"] = "new visible progress"
        after = SYNC.visible_fingerprint([row])
        self.assertNotEqual(before, after)

    def test_sync_has_no_markdown_source_fallback(self):
        self.assertFalse(hasattr(SYNC, "parse_tasks"))
        self.assertFalse(hasattr(SYNC, "TASKS_PATH"))


if __name__ == "__main__":
    unittest.main()
