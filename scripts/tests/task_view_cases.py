#!/usr/bin/env python3
"""Synthetic tests for grouped task summary and pagination views."""

import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import agentops_task_view as view


class TaskViewCases(unittest.TestCase):
    def test_projection(self):
        from agentops_progress import card, work_rows
        row = dict(id="ao-x", status="open", description="goal", metadata={"brief": "old"},
                   comments=[dict(id="a", text="handoff dispatch\ngoal: ship", created_at="2026-01-01T23:59:00Z"),
                             dict(id="b", text="handoff result\nnotes: " + "x" * 200, created_at="2026-01-02T00:00:00Z"),
                             dict(id="c", text="plain"), dict(id="d", text="heartbeat: ok")])
        item = card(*next(work_rows([row])))
        self.assertEqual(item["brief"], "old")
        self.assertEqual([e["ref"] for e in item["progress"]], ["b", "a"])
        self.assertTrue(item["progress"][0]["text"].endswith("…"))
        self.assertEqual(card(*next(work_rows([dict(id="ao-y")])))["progress"], [])

    def test_compact(self):
        rows = self.rows + [dict(id="ao-4", status="blocked", metadata={"workerRole": "qa"}),
                            dict(id="ao-5", status="deferred")]
        def read(args, **kwargs):
            return rows
        def output(*args):
            with mock.patch.object(view, "run", read), mock.patch("builtins.print") as out:
                view.main(args)
                return json.loads(out.call_args.args[0])
        self.assertEqual(output("list", "--compact")["total"], 4)
        self.assertEqual(output("list", "--compact", "--status", "open")["total"], 2)
        self.assertEqual(output("list", "--compact", "--role", "qa")["total"], 1)
        self.assertEqual(output("list", "--compact", "--limit", "1")["next_offset"], 1)
        self.assertEqual(len(output("show", "ao-4", "ao-5")), 2)
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home):
            self.assertEqual(output("board", "--compact")["items"][0][0], "ao-4")
        with self.assertRaises(SystemExit):
            output("show", "ao-missing", "--compact")

    def test_since_comments_and_maintenance(self):
        from agentops_progress import focus, work_rows
        rows = [dict(id=f"ao-{i}", status="open", comment_count=0, comments=[]) for i in range(81)]
        def board(token=None):
            return focus(list(work_rows(rows)), 0, 10, lambda args: rows, token)
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home):
            initial = board("expired")
            self.assertTrue(initial["reset"])
            for i, row in enumerate(rows):
                row["comments"].append(dict(id="one", text="PM maintenance: project", created_at="2026-01-01T00:00:00Z"))
                row["comment_count"] = 1
            rows[-1]["comments"].extend(dict(id=ref, text="阻塞 " + ref, created_at="2026-01-01T00:00:00Z")
                                        for ref in ("two", "three"))
            rows[-1]["comment_count"] = 3
            changes = board(initial["marker"])
            self.assertEqual(changes["maintenance"], 80)
            self.assertEqual(changes["total"], 1)
            self.assertEqual(changes, board(initial["marker"]))
            self.assertIn("two", str(changes["items"]))
            self.assertIn("three", str(changes["items"]))
            self.assertEqual(board(changes["marker"])["total"], 1)
            rows[-1]["comments"].append(dict(id="four", text="已恢复", created_at="2026-01-01T00:00:01Z"))
            rows[-1]["comment_count"] += 1
            resolved = board(changes["marker"])
            self.assertEqual(board(resolved["marker"])["total"], 0)

    def test_transitions_ignore_heartbeat_age(self):
        from agentops_progress import focus, work_rows
        rows = [dict(id="ao-a", status="blocked", comment_count=0, metadata={}),
                dict(id="ao-b", status="in_progress", comment_count=0,
                     metadata={"last_heartbeat_at": "2020-01-02T00:00:00Z"})]
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home):
            before = focus(list(work_rows(rows)), 0, 10, None, None)
            rows[0].update(status="open", priority=0, metadata={"roadmap": "Now", "workerRole": "qa"})
            after = focus(list(work_rows(rows)), 0, 10, None, before["marker"])
            for result in (before, after):
                self.assertNotIn("ao-b", str(result["items"]))
            for term in ("解阻", "进入 Now", "升 P0", "改派"):
                self.assertIn(term, str(after["items"]))

    def test_insert_before_page_does_not_advance(self):
        from agentops_progress import focus, work_rows
        for mode in ("P0", "report"):
            with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home):
                rows = [dict(id=f"ao-{i}", status="open", comment_count=0, comments=[]) for i in range(4)]
                def read(mark=None, offset=0, **kwargs):
                    return focus(list(work_rows(rows)), offset, 2, lambda args: rows, mark, **kwargs)
                base = read()["marker"]
                for row in rows[1:]:
                    row.update(comment_count=1, comments=[dict(id="note", text="change")])
                first = read(base)
                self.assertEqual(first["next_offset"], 2)
                if mode == "P0":
                    rows[0].update(priority=0)
                else:
                    rows[0].update(comment_count=2, comments=[
                        dict(id="one", text="handoff result\nstatus: blocked\nnotes: blocked evidence"),
                        dict(id="two", text="等待")])
                second = read(base, 2)
                self.assertTrue(second.get("restart"))
                self.assertEqual(second["marker"], base)
                self.assertIn("ao-0", str(read(second["marker"])["items"]))
                drift = read(base, 2, snapshot_id=first["snapshot"])
                self.assertTrue(drift["restart"])
                retry = read(drift["marker"])
                if mode == "report":
                    self.assertIn("blocked evidence", str(retry["items"]))
                end = read(base, 2, snapshot_id=retry["snapshot"])
                self.assertIsNone(end["next_offset"])
                self.assertNotEqual(end["marker"], base)
                self.assertNotIn("ao-3", str(read(end["marker"])["items"]))

    def test_pending_decisions_on_cold_and_warm_pages(self):
        rows = [dict(id=f"ao-{i}", status="open" if i < 87 else "closed", priority=3,
                     metadata={"roadmap": "Now"}, comment_count=3) for i in range(885)]
        rows[10]["metadata"]["pending_decision"] = "confirm"
        rows[11]["metadata"]["wait_human"] = True
        rows[87]["metadata"]["wait_human"] = True
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home), \
                mock.patch.object(view, "run", return_value=rows) as read, mock.patch("builtins.print") as out:
            token = None
            for flags in (["--json"], ["--compact", "--text"]):
                for warm in (False, True):
                    read.reset_mock()
                    view.main(["board", *flags, *(["--since", token] if warm else [])])
                    page = out.call_args.args[0]
                    self.assertEqual(read.call_count, 1)
                    self.assertEqual(page.count("待决"), 2)
                    self.assertIn("ao-10", page)
                    self.assertIn("ao-11", page)
                    self.assertNotIn("ao-87", page)
                    if not warm and "--json" in flags:
                        token = json.loads(page)["marker"]

    def test_board_cold_read(self):
        rows = [dict(id=f"ao-{i}", status="closed" if i >= 87 else "open", priority=3,
                     comment_count=4, title="示例", metadata={"brief": "摘要"}) for i in range(885)]
        rows[85].update(status="blocked", blocked_reason="缺少授权", priority=0,
                        dependencies=[{"type": "blocks", "depends_on_id": "ao-86"}])
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home), \
                mock.patch.object(view, "run", return_value=rows) as read, mock.patch("builtins.print") as out:
            view.main(["board", "--compact", "--json"])
            result = json.loads(out.call_args.args[0])
            self.assertEqual(result["total"], 87)
            self.assertEqual(result["items"][0][0], "ao-85")
            self.assertNotIn("closed", str(result["items"]))
            self.assertIn("缺少授权", str(result["items"]))
            self.assertEqual(read.call_count, 1)
            view.main(["board", "--text"])
            self.assertIn("等待 #ao-86", out.call_args.args[0])
            self.assertIn("未关闭", out.call_args.args[0])
            self.assertEqual(view.summary(rows[85])["blocked_reason"], "缺少授权")
            view.main(["show", "ao-85", "--compact"])
            self.assertEqual(json.loads(out.call_args.args[0])["blocked_reason"], "缺少授权")

    def test_new_blocker_precedes_standing_priorities(self):
        from agentops_progress import focus, work_rows
        rows = [dict(id=f"ao-{i}", status="open", priority=0, comment_count=0) for i in range(15)]
        rows[-1]["priority"] = 2
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home):
            first = focus(list(work_rows(rows)), 0, 5, None, None, browse=True)
            second = focus(list(work_rows(rows)), 5, 5, None, first["marker"], first["snapshot"], browse=True)
            self.assertNotIn("restart", second)
            rows[-1]["status"] = "blocked"
            delta = focus(list(work_rows(rows)), 0, 5, None, first["marker"], browse=True)
            self.assertEqual(delta["items"][0][0], "ao-14")

    def test_closed_changes_follow_active_changes(self):
        from agentops_progress import focus, work_rows
        rows = [dict(id=f"ao-{i}", status="open", comment_count=0) for i in range(20)]
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home):
            base = focus(list(work_rows(rows)), 0, 10, None, None, browse=True)
            for row in rows[:-1]:
                row["status"] = "closed"
            rows[-1]["status"] = "blocked"
            delta = focus(list(work_rows(rows)), 0, 1, None, base["marker"], browse=True)
            self.assertEqual(delta["items"][0][0], "ao-19")
            self.assertEqual(delta["next_offset"], 1)
            self.assertEqual(delta["total"], 20)

    def test_terminal_intent_and_legacy_pipe(self):
        rows = [dict(id=f"ao-{i}", title="示例", description="long description",
                     priority=0, status="open", metadata={"project": "demo", "workerRole": "qa"})
                for i in range(55)]
        rows.extend([dict(id="ao-b", status="blocked"), dict(id="ao-c", status="closed")])
        def output(*flags):
            with mock.patch.object(view, "run", return_value=rows), mock.patch("builtins.print") as out:
                view.main(["list", *flags])
                return out.call_args.args[0]
        with mock.patch.object(sys.stdout, "isatty", return_value=False):
            legacy = json.loads(output())
            self.assertEqual(legacy["limit"], 50)
            self.assertEqual(legacy["total"], 55)
            with mock.patch.dict(os.environ, AO_VIEW_TTY="1"):
                page = output()
                self.assertEqual(len(page.splitlines()), 11)
                self.assertIn("阻塞", page)
                self.assertIn("共 56 项", page)
                self.assertNotIn("long description", page)
                self.assertEqual(json.loads(output("--json")), legacy)
                self.assertEqual(len(json.loads(output("--compact"))["items"]), 10)
                filtered = output("--role", "qa", "--project", "demo", "--limit", "3", "--offset", "3")
                self.assertEqual(len(filtered.splitlines()), 4)
                self.assertIn("--offset 6", filtered)

    def setUp(self):
        self.rows = [
            {"id": "ao-open-1", "title": "Open 1", "status": "open", "updated_at": "2026-01-02", "metadata": {"project": "demo"}},
            {"id": "ao-open-2", "title": "Open 2", "status": "open", "updated_at": "2026-01-01", "metadata": {"project": "demo"}},
            {"id": "ao-closed", "title": "Closed", "status": "closed", "updated_at": "2026-01-03", "metadata": {"project": "demo"}},
        ]

    def test_list_defaults_open_and_paginates(self):
        with mock.patch.object(view, "run", return_value=self.rows):
            with mock.patch("builtins.print") as output:
                view.main(["list", "--limit", "1", "--offset", "0"])
        result = json.loads(output.call_args.args[0])
        self.assertEqual([item["id"] for item in result["items"]], ["ao-open-1"])
        self.assertEqual(result["next_offset"], 1)
        self.assertEqual(result["total"], 2)

    def test_show_summary_and_detail(self):
        task = {"id": "ao-x", "title": "X", "status": "open", "metadata": {"project": "demo"}, "comments": [{"text": "detail"}]}
        with mock.patch.object(view, "run", return_value=task):
            with mock.patch("builtins.print") as output:
                view.main(["show", "ao-x"])
        self.assertNotIn("comments", json.loads(output.call_args.args[0]))
        with mock.patch.object(view, "run", return_value=task):
            with mock.patch("builtins.print") as output:
                view.main(["show", "ao-x", "--detail"])
        self.assertIn("comments", json.loads(output.call_args.args[0]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
