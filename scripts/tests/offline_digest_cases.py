#!/usr/bin/env python3
"""Offline tests for the bounded AO digest workflow."""

import json
from email import policy
from email.parser import Parser
import pathlib
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import agentops_offline_digest as digest


class OfflineDigestCases(unittest.TestCase):
    def test_delayed_window_and_recovery(self):
        event = dict(task="ao-a", status="blocked", pending="是", role="qa", summary="等待授权")
        recovered = dict(event, status="open", pending="否", summary="已恢复")
        review = dict(recovered, task="ao-b", kind="review", summary="候选待验收")
        blocked = dict(event, task="ao-c")
        raw = digest.digest_message("test@example.invalid", [review, event, recovered, blocked],
                                    "trace", "2026-12-20T15:15:00Z", "2026-12-20T16:55:00Z")
        msg = Parser(policy=policy.default).parsestr(raw)
        self.assertIn("12-20 23:15:00–12-21 00:55:00 +08:00", str(msg["Subject"]))
        self.assertIn("3 项 · 待决 1", str(msg["Subject"]))
        body = msg.get_content()
        self.assertLess(body.index("ao-c"), body.index("ao-b"))
        self.assertLess(body.index("ao-b"), body.index("ao-a"))
        self.assertIn("已恢复", body)
        self.assertEqual(body.count("ao-a"), 1)

    def test_partial_batch_does_not_advance(self):
        digest.offline(self.path, "test@example.invalid")
        original = self.path.read_bytes()
        with mock.patch.object(digest, "run_ao", side_effect=[[dict(id="ao-a", updated_at=digest.now_text())], []]):
            with self.assertRaises(digest.DigestError):
                digest.send_digest(self.path, "unused", None, dry_run=True)
        self.assertEqual(self.path.read_bytes(), original)

    def test_session_redaction_across_outputs(self):
        from agentops_progress import card, work_rows
        from agentops_web_read import clean
        for token in ("ses_abcdef123456", "SeS_Example_12-x", "SES_Test9"):
            value = f"任务（{token}），完成。ao-ses_example cases_ok"
            event = dict(task="ao-demo", status="open", role=token, summary=value, pending="否")
            raw = digest.digest_message("test@example.invalid", [event])
            msg = Parser(policy=policy.default).parsestr(raw)
            row = dict(id="ao-demo", title=value, comments=[dict(text=value)])
            for output in (digest.sanitize(value), clean(value), msg.get_content(),
                           str(card(*next(work_rows([row]))))):
                self.assertNotIn(token, output)
                self.assertIn("完成。ao-ses_example cases_ok", output)
            self.assertNotIn(token, str(msg["Subject"]))
            self.assertNotIn("ses_", digest.sanitize("X " + token, 7).lower())
            self.assertNotIn(token, digest.sanitize(token))

    def test_waiting_note_preserves_result(self):
        row = dict(id="ao-demo", status="open", updated_at=digest.now_text(), comments=[
            dict(id="a", text="handoff result\nnotes: ready for review", created_at=digest.now_text()),
            dict(id="b", text="等待", created_at=digest.now_text())])
        with mock.patch.object(digest, "run_ao", side_effect=[[row], [row]]):
            event, = digest.collect_events("unused", "")
        self.assertEqual(event["kind"], "review")
        self.assertIn("ready for review", event["brief"])

    def test_waiting_context_keeps_outcome_and_decision(self):
        for note, pending in (("等待人工确认", "是"), ("Waiting for decision", "是"),
                              ("等待测试环境", "否"), ("等待解除阻塞", "否")):
            for prior in (True, False):
                comments = [{"id": "n", "text": note, "created_at": digest.now_text()}]
                if prior:
                    comments.insert(0, {"id": "r", "text": "handoff result\nnotes: ready for review",
                                        "created_at": digest.now_text()})
                row = dict(id="ao-a", status="open", updated_at=digest.now_text(), comments=comments)
                with mock.patch.object(digest, "run_ao", side_effect=[[row], [row]]):
                    event, = digest.collect_events("unused", "")
                self.assertEqual(event["kind"], "review" if prior else "note")
                self.assertEqual(event["pending"], pending)
                body = Parser(policy=policy.default).parsestr(
                    digest.digest_message("qa@example.invalid", [event])).get_content()
                self.assertEqual("ready for review" in body, prior)
                self.assertIn(note, body)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.temp.name) / "state.json"
        self.now = mock.patch.dict(digest.os.environ, {"AGENTOPS_NOW": "2026-12-20T04:00:00Z"})
        self.now.start()

    def tearDown(self):
        self.now.stop()
        self.temp.cleanup()

    def test_offline_and_online_are_local_only(self):
        state = digest.offline(self.path, "kaka@example.com")
        self.assertEqual(state["status"], "offline")
        self.assertEqual(digest.load_state(self.path)["recipient"], "kaka@example.com")
        state = digest.online(self.path)
        self.assertEqual(state["status"], "online")

    def test_cli_summarizes_state_without_dumping_history(self):
        state = digest.offline(self.path, "test@example.invalid")
        state.update(comment_counts={str(i): i for i in range(500)}, sent_keys=["hidden"],
                     pending={"events": [{"summary": "hidden"}]})
        digest.save_state(self.path, state)
        with mock.patch.object(digest, "authority_command", return_value=None), mock.patch("builtins.print") as log:
            for command in ("offline", "status", "online"):
                self.assertEqual(digest.main([command, "--state-file", str(self.path)]), 0)
                line = log.call_args.args[0]
                self.assertLess(len(line), 300)
                self.assertNotIn("hidden", line)
                self.assertNotIn("comment_counts", line)
                self.assertEqual(json.loads(line)["pending_events"], 1)
        self.assertEqual(len(digest.load_state(self.path)["comment_counts"]), 500)

    def test_batch_briefs_keep_decisions_without_command_transcripts(self):
        items = [{"id": f"ao-{i}", "updated_at": "2026-12-20T04:01:00Z",
                  "status": "blocked", "notes": "cmd: " + "noise " * 100 +
                  "\nerror_summary: timeout\nnext_action: retry token=secret"} for i in range(47)]
        with mock.patch.object(digest, "run_ao", side_effect=[items, items[:40], items[40:]]):
            events = digest.collect_events("unused", "")
        events.append(dict(events[-1], brief="newest"))
        raw = digest.digest_message("test@example.invalid", events)
        body = Parser(policy=policy.default).parsestr(raw).get_content()
        self.assertEqual(body.count("ao-"), 47)
        self.assertIn("timeout → retry", body)
        self.assertIn("newest", body)
        self.assertNotIn("secret", body)
        self.assertNotIn("noise", body)
        self.assertNotIn("最新回报", body)
        self.assertIn("待决", body)

    def test_brief_threshold_and_legacy_pending(self):
        events = [{"task": f"ao-{i}", "status": "open", "summary": "x" * 300,
                   "pending": "否"} for i in range(5)]
        for count in (1, 4, 5):
            raw = digest.digest_message("test@example.invalid", events[:count])
            body = Parser(policy=policy.default).parsestr(raw).get_content()
            self.assertNotIn("x" * 100, body)
            self.assertEqual(body.count("ao-"), count)

    def test_client_forwards_all_commands_without_local_state(self):
        config = self.path.with_name("ao.conf")
        config.write_text("role=coordinator\nssh_host=demo\nremote_repo=~/my repo\n")
        with mock.patch.dict(digest.os.environ, {"AGENTOPS_CONFIG": str(config)}, clear=True), mock.patch.object(digest.subprocess, "run") as run:
            run.return_value.returncode = 255
            for action in ("offline", "status", "send", "online"):
                self.assertEqual(digest.main([action, "--state-file", str(self.path)]), 255)
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[-2], "demo")
                self.assertIn('''cd "$HOME"/'my repo' ''', cmd[-1])
                self.assertIn("--authority " + action, cmd[-1])
            self.assertFalse(self.path.exists())

    def test_preview_does_not_consume_debug_or_stage_mail(self):
        digest.offline(self.path, "kaka@example.com", debug=True)
        before = self.path.read_bytes()
        with mock.patch.object(digest, "collect_events", return_value=[]):
            body = digest.send_digest(self.path, "unused", None, dry_run=True)
        self.assertIn("离线摘要测试邮件", Parser(policy=policy.default).parsestr(body).get_content())
        self.assertEqual(self.path.read_bytes(), before)

    def test_bridge_uses_stdin_and_never_falls_back_on_failure(self):
        digest.offline(self.path, "kaka@example.com", debug=True)
        bridge = self.path.with_name("bridge")
        bridge.touch()
        with mock.patch.object(digest, "DIGEST_SENDER", bridge), mock.patch.object(
            digest.subprocess, "run"
        ) as run, mock.patch.object(digest, "load_dev_viewer_sender") as smtp:
            run.side_effect = OSError()
            with self.assertRaises(digest.DigestError):
                digest.send_digest(self.path, "unused", None)
            self.assertEqual(digest.load_state(self.path)["debug_remaining"], 3)
            run.side_effect = None
            digest.send_digest(self.path, "unused", None)
            self.assertEqual(run.call_args.args[0], [str(bridge), "kaka@example.com"])
            self.assertIn("Subject:", run.call_args.kwargs["input"])
            self.assertTrue(run.call_args.kwargs["check"])
            smtp.assert_not_called()

    def test_trace_matches_mail_and_survives_skipped_check(self):
        digest.offline(self.path, "test@example.com", debug=True)
        with mock.patch.object(digest, "send_mail") as sender, mock.patch("builtins.print") as log:
            self.assertEqual(digest.send_report(self.path, "unused", ""), 0)
            trace = digest.load_state(self.path)["last_accepted"]["trace_id"]
            self.assertIn("status=accepted trace_id=" + trace, log.call_args.args[0])
            self.assertIn("2026-12-20T12:00:00+08:00", log.call_args.args[0])
            body = Parser(policy=policy.default).parsestr(sender.call_args.args[0]).get_content()
            self.assertIn(trace, body)
            digest.offline(self.path, "test@example.com")
            with mock.patch.object(digest, "collect_events", return_value=[]):
                self.assertEqual(digest.send_report(self.path, "unused", ""), 0)
            line = log.call_args.args[0]
            self.assertIn("status=skipped", line)
            self.assertIn("no-new-events", line)
            self.assertIn("last_trace_id=" + trace, line)
            sender.assert_called_once()

    def test_trace_reports_send_failure(self):
        digest.offline(self.path, "test@example.com", debug=True)
        with mock.patch.object(digest, "send_mail", side_effect=OSError()), mock.patch("builtins.print") as log:
            self.assertEqual(digest.send_report(self.path, "unused", ""), 2)
            self.assertIn("status=failed trace_id=ao-", log.call_args.args[0])
            self.assertNotIn("last_accepted", digest.load_state(self.path))

    def test_online_sends_nothing(self):
        called = []
        result = digest.send_digest(self.path, "unused", lambda *a, **k: called.append(1))
        self.assertEqual(result, "online: no digest sent")
        self.assertEqual(called, [])

    def test_normal_offline_uses_fifteen_minute_interval(self):
        state = digest.offline(self.path, "kaka@example.com")
        self.assertEqual(state["interval_seconds"], 15 * 60)
        self.assertEqual(state["debug_remaining"], 0)

    def test_debug_sends_immediately_without_reading_tasks(self):
        state = digest.offline(self.path, "kaka@example.com", debug=True)
        self.assertEqual(state["interval_seconds"], 0)
        state["last_sent_at"] = digest.now_text()
        digest.save_state(self.path, state)
        sender = mock.Mock()
        with mock.patch.object(digest, "collect_events", side_effect=AssertionError):
            for remaining in (2, 1, 0):
                self.assertEqual(digest.send_digest(self.path, "unused", sender), "sent: 1 event(s)")
                self.assertEqual(digest.load_state(self.path), dict(state, debug_remaining=remaining))
            self.assertEqual(digest.send_digest(self.path, "unused", sender), "debug: checks complete")
        self.assertEqual(sender.call_count, 3)

    def test_legacy_debug_retries_without_touching_pending_mail(self):
        state = digest.offline(self.path, "kaka@example.com", debug=True)
        state.update(interval_seconds=180, debug_remaining=1, last_sent_at=digest.now_text(),
                     pending={"events": [], "cursor": "saved"})
        digest.save_state(self.path, state)
        sender = mock.Mock(side_effect=[RuntimeError(), None])
        with self.assertRaises(digest.DigestError):
            digest.send_digest(self.path, "unused", sender)
        self.assertEqual(digest.load_state(self.path), state)
        digest.send_digest(self.path, "unused", sender)
        self.assertEqual(digest.load_state(self.path), dict(state, debug_remaining=0))

    def test_normal_interval_still_applies(self):
        state = digest.offline(self.path, "kaka@example.com")
        state["last_sent_at"] = digest.now_text()
        digest.save_state(self.path, state)
        self.assertEqual(digest.send_digest(self.path, "unused", None), "interval: no digest sent")

    def test_success_deduplicates_and_filters_sensitive_fields(self):
        digest.offline(self.path, "kaka@example.com")
        events = [{
            "key": "ao-x@c1", "task": "ao-x", "status": "blocked",
            "summary": "token=[redacted] /private/private.log", "pending": "是",
            "updated_at": "2026-12-20T04:01:00Z",
        }]
        sent = []
        with mock.patch.object(digest, "collect_events", return_value=events):
            result = digest.send_digest(
                self.path, "unused", lambda body, **kwargs: sent.append(body)
            )
        self.assertEqual(result, "sent: 1 event(s)")
        self.assertEqual(len(sent), 1)
        self.assertNotIn("token=", sent[0].lower())
        self.assertNotIn("/private/", sent[0])
        state = digest.load_state(self.path)
        self.assertIsNone(state["pending"])
        self.assertEqual(state["cursor"], "2026-12-20T04:01:00Z")
        self.now.stop()
        self.now = mock.patch.dict(
            digest.os.environ, {"AGENTOPS_NOW": "2026-12-20T04:31:00Z"}
        )
        self.now.start()
        with mock.patch.object(digest, "collect_events", return_value=[]):
            self.assertEqual(
                digest.send_digest(self.path, "unused", lambda *a, **k: sent.append("dup")),
                "no-new-events: no digest sent",
            )
        self.assertEqual(len(sent), 1)

    def test_smtp_failure_retains_pending(self):
        digest.offline(self.path, "kaka@example.com")
        events = [{
            "key": "ao-x@c1", "task": "ao-x", "status": "open",
            "summary": "new result", "pending": "否",
            "updated_at": "2026-12-20T04:01:00Z",
        }]
        with mock.patch.object(digest, "collect_events", return_value=events):
            with self.assertRaisesRegex(digest.DigestError, "pending digest retained"):
                digest.send_digest(
                    self.path, "unused", lambda *a, **k: (_ for _ in ()).throw(RuntimeError())
                )
        state = digest.load_state(self.path)
        self.assertIsNotNone(state["pending"])
        self.assertNotEqual(state["cursor"], state["pending"]["cursor"])

    def test_email_contains_only_bounded_fields(self):
        body = digest.digest_message("kaka@example.com", [{
            "task": "ao-x", "status": "open", "summary": "latest", "pending": "否",
            "key": "ao-x@c1", "updated_at": "2026-12-20T04:01:00Z",
        }])
        message = Parser(policy=policy.default).parsestr(body)
        content = message.get_content()
        self.assertIn("任务: ao-x", content)
        self.assertIn("latest", content)
        self.assertNotIn("comments", content)
        self.assertNotIn("session", content.lower())

    def test_new_comments_on_older_tasks_have_distinct_private_keys(self):
        issue = {"id": "ao-x", "status": "open", "comment_count": 2,
                 "updated_at": "2026-12-20T03:00:00Z"}
        cursor = "2026-12-20T04:00:00Z"
        def collect(number, sent):
            comment = {"id": "00000000-0000-0000-0000-%012d" % number,
                       "created_at": "2026-12-20T04:01:00Z", "text": "progress"}
            with mock.patch.object(digest, "run_ao", side_effect=[
                [issue], [dict(issue, comments=[comment])]
            ]):
                return digest.collect_events("ao", cursor, sent, cursor)
        legacy = ["ao-x@[redacted]"]
        first = collect(1, legacy)[0]
        self.assertNotIn("00000000-", first["key"])
        self.assertEqual(first["updated_at"], "2026-12-20T04:01:00Z")
        self.assertEqual(collect(1, legacy + [first["key"]]), [])
        second = collect(2, legacy + [first["key"]])[0]
        self.assertNotEqual(first["key"], second["key"])

    def test_count_change_rechecks_an_old_task_without_scanning_history(self):
        issue = {"id": "ao-x", "updated_at": "2026-12-20T03:00:00Z", "comment_count": 1}
        counts = {}
        cursor = "2026-12-20T04:00:00Z"
        with mock.patch.object(digest, "run_ao", return_value=[issue]) as read:
            self.assertEqual(digest.collect_events("ao", cursor, comment_counts=counts), [])
            read.assert_called_once()
        comment = {"id": "new", "created_at": "2026-12-20T04:30:00Z"}
        with mock.patch.object(digest, "run_ao", side_effect=[
            [dict(issue, comment_count=2)], [dict(issue, comments=[comment])]
        ]):
            events = digest.collect_events("ao", cursor, comment_counts=counts)
            self.assertEqual(events[0]["key"], "ao-x@new")

    def test_legacy_key_does_not_replay_already_sent_comment(self):
        issue = {"id": "ao-x", "updated_at": "2026-12-20T04:00:00Z"}
        comment = {"id": "00000000-0000-0000-0000-000000000001",
                   "created_at": "2026-12-20T04:01:00Z"}
        with mock.patch.object(digest, "run_ao", side_effect=[
            [issue], [dict(issue, comments=[comment])]
        ]):
            self.assertEqual(digest.collect_events(
                "ao", issue["updated_at"], ["ao-x@[redacted]"], "2026-12-20T04:02:00Z"
            ), [])

    def test_collect_events_reads_read_only_timeline_and_redacts(self):
        list_result = [{
            "id": "ao-x",
            "status": "blocked",
            "updated_at": "2026-12-20T04:01:00Z",
        }]
        detail_result = [{
            "id": "ao-x",
            "status": "blocked",
            "comments": [
                {"id": "old", "created_at": "2026-12-20T04:00:01Z", "text": "old"},
                {
                    "id": "new",
                    "created_at": "2026-12-20T04:01:00Z",
                    "text": "token=secret raw session rt_abc /private/private/log",
                },
            ],
        }]
        with mock.patch.object(
            digest, "run_ao", side_effect=[list_result, detail_result]
        ) as read:
            events = digest.collect_events("ao", "2026-12-20T04:00:00Z")
        self.assertEqual(read.call_count, 2)
        self.assertEqual(events[0]["task"], "ao-x")
        self.assertNotIn("secret", events[0]["summary"])
        self.assertNotIn("rt_abc", events[0]["summary"])
        self.assertNotIn("/private/", events[0]["summary"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
