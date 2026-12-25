"""Synthetic transport and receipt tests. No live routes or clients."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agentops_role_routes as roles


class TransportCases(unittest.TestCase):
    def test_origin_and_client_are_independent(self):
        route = dict(role="qa", client="codex", session="fixture", machine="remote")
        config = {"machine": "local", "ssh": {"remote": {"host": "test-host"}}}
        for mode, status, received in (
            ("missing", "adapter_not_available", False),
            ("invalid", "delivery_failed", False),
            ("busy", "delivery_failed", False),
            ("broken_pipe", "delivery_failed", True),
            ("slow", "delivery_timeout", True),
            ("unknown", "delivery_timeout", False),
        ):
            with self.subTest(mode=mode):
                clock, inbox = [], []

                def transport(command):
                    self.assertEqual(command[0], "ssh")
                    if mode == "missing":
                        raise FileNotFoundError
                    clock.append(0)
                    if mode in ("slow", "unknown"):
                        clock.append(10)
                        raise subprocess.TimeoutExpired("ssh", 10)
                    if mode == "broken_pipe":
                        inbox.append("ao-test")
                        raise BrokenPipeError
                    return SimpleNamespace(returncode=75 if mode == "busy" else 1)

                result = roles.deliver_route(route, "ao-test", runner=transport, config=config)
                if mode == "slow":
                    clock.append(16)
                    inbox.append("ao-test")
                self.assertEqual(result["status"], status)
                self.assertEqual(bool(inbox), received)


import json
from concurrent.futures import ThreadPoolExecutor
import agentops_delivery as jobs
import agentops_route_vault as vault


class JobCases(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, AGENTOPS_ROUTE_VAULT=str(Path(folder.name) / "vault"),
                         AGENTOPS_ACTOR="owner")
        env.start()
        self.addCleanup(env.stop)
        vault.declare_role("qa", "synthetic-private", "codex", "local")
        self.issue = {"id": "ao-test", "status": "open", "comments": []}
        self.launch = patch.object(jobs, "spawn")
        self.launch.start()
        self.addCleanup(self.launch.stop)
        self.output = patch.object(roles, "emit")
        self.output.start()
        self.addCleanup(self.output.stop)
        self.writes = []
        self.attempts = []

    def submit(self, key="one", fail=False):
        def write(args, body):
            self.writes.append(body)
            self.issue["comments"].append({"text": body})
            if fail:
                raise vault.VaultError("lost response")
        with patch.object(roles, "bd_run", write):
            return jobs.submit(SimpleNamespace(task="ao-test", text="business", idempotency_key=key),
                               self.issue, "qa", "owner")

    def row(self):
        return list(jobs.records(vault.load()).values())[0]

    def tick(self, at, outcome="delivery_timeout"):
        row = self.row()
        def deliver(route, task):
            self.attempts.append(at)
            return {"status": outcome}
        return jobs.tick(row["notification_id"], row["start"] + at, lambda _: self.issue, deliver)

    def tick2(self, ident, at, outcome="delivery_timeout"):
        row = jobs.records(vault.load())[ident]
        def deliver(route, task):
            return {"status": outcome}
        return jobs.tick(ident, row["start"] + at, lambda _: self.issue, deliver)

    def test_unknown_and_late_receipt(self):
        self.submit()
        for at in (0, 15, 30, 60, 120, 239, 299, 300):
            result = self.tick(at)
            if at < 300:
                self.assertEqual(result["status"], "delivering", at)
        self.assertEqual(self.attempts, [0])
        self.assertEqual(result["status"], "unconfirmed")
        ident = result["notification_id"]
        for key, role, target in (("wrong", "qa", "synthetic-private"), (ident, "pm", "synthetic-private"),
                                  (ident, "qa", "other")):
            with self.assertRaises(vault.VaultError):
                jobs.acknowledge("ao-test", role, key, target)
        for _ in range(2):
            with patch.object(jobs.time, "time", return_value=result["start"] + 361):
                ack = jobs.acknowledge("ao-test", "qa", ident, "synthetic-private")
            self.assertEqual(ack["elapsed_ms"], 361000)
            self.assertEqual(ack["status"], "received")
        self.assertNotIn("synthetic-private", json.dumps(result))
        self.assertNotIn("business", json.dumps(result))

    def test_ack_at_239_stops_checks_without_resend(self):
        self.submit()
        self.tick(0, "delivery_running")
        row = self.tick(120)
        self.assertEqual(row["status"], "delivering")
        with patch.object(jobs.time, "time", return_value=row["start"] + 239):
            ack = jobs.acknowledge("ao-test", "qa", row["notification_id"], "synthetic-private")
        self.assertEqual(ack["elapsed_ms"], 239000)
        self.assertEqual(self.tick(300)["status"], "received")
        self.assertEqual(self.attempts, [0])

    def test_resume_uses_original_deadline(self):
        self.submit()
        row = self.tick(0)
        clock = [row["start"] + 239]
        def advance(seconds):
            clock[0] += seconds
        with patch.object(jobs.time, "time", side_effect=lambda: clock[0]), \
                patch.object(jobs.time, "sleep", side_effect=advance) as sleep, \
                patch.object(roles, "bd_json", return_value=self.issue), \
                patch.object(roles, "deliver_route") as deliver:
            jobs.work(row["notification_id"])
            sleep.assert_called_once_with(61)
            deliver.assert_not_called()
            self.assertEqual(self.row()["elapsed_ms"], 300000)
            self.assertEqual(self.row()["status"], "unconfirmed")

    def test_legacy_unconfirmed_can_ack_but_never_reopens(self):
        self.submit()
        row = self.tick(0)
        ident = row["notification_id"]
        vault.mutate_state(lambda data: jobs.change(jobs.records(data)[ident], "unconfirmed",
                                                    "receipt_missing", row["start"] + 120))
        self.assertEqual(self.tick(239)["status"], "unconfirmed")
        ack = jobs.acknowledge("ao-test", "qa", ident, "synthetic-private")
        self.assertEqual(ack["status"], "received")
        self.assertEqual(self.attempts, [0])

    def test_extension_does_not_reopen_missed_retry_slots(self):
        self.submit()
        self.tick(0, "not_started_temporary")
        for at in (120, 239, 299, 300):
            self.tick(at)
        self.assertEqual(self.attempts, [0])

    def test_unknown_exit_diagnostics_are_safe_and_never_retried(self):
        self.submit()
        def deliver(*args):
            self.attempts.append(1)
            return dict(status="delivery_failed", returncode=255, command=["ssh", "private"],
                        stderr="private", error="private")
        for at in (0, 15, 30, 60, 120, 239, 299, 300):
            row = self.row()
            result = jobs.tick(row["notification_id"], row["start"] + at, lambda _: self.issue, deliver)
        self.assertEqual(self.attempts, [1])
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual(result["events"][-2]["reason"], "outcome_unknown")
        self.assertEqual(jobs.public(result)["adapter_rc"], 255)
        self.assertEqual(jobs.public(result)["error_category"], "ssh_exit")
        self.assertNotIn("private", json.dumps(result))

    def test_unconfirmed_preserves_hint_after_nonzero_adapter_rc(self):
        vault.declare_role("cli", "cli-private", "claude-code", "local")
        def write(args, body):
            self.issue["comments"].append({"text": body})
        with patch.object(roles, "bd_run", write):
            jobs.submit(SimpleNamespace(task="ao-test", text="ctx", idempotency_key="hint-keep"),
                        self.issue, "cli", "owner")
        def deliver(*args):
            return dict(status="delivery_failed", returncode=1, command=["ssh", "host"])
        for at in (0, 15, 30, 60, 120, 300):
            row = self.row()
            result = jobs.tick(row["notification_id"], row["start"] + at, lambda _: self.issue, deliver)
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual(result["adapter_rc"], 1)
        self.assertEqual(result["hint"], jobs.notify.CLI_INVALID_SESSION_HINT)

    def test_desktop_route_fails_at_enqueue_with_hint(self):
        vault.declare_role("desk", "desk-private", "codex-desktop", "local")
        def write(args, body):
            self.issue["comments"].append({"text": body})
        with patch.object(roles, "bd_run", write):
            jobs.submit(SimpleNamespace(task="ao-test", text="ctx", idempotency_key="desk"),
                        self.issue, "desk", "owner")
        row = next(r for r in jobs.records(vault.load()).values()
                   if r["to_role"] == "desk")
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["reason"], "adapter_not_available")
        self.assertEqual(row["attempts"], 0)
        public = jobs.public(row)
        self.assertIn("人类转发", public["hint"])
        self.assertIn("勿重复发送", public["hint"])

    def test_headless_running_and_unconfirmed_carry_hint(self):
        vault.declare_role("headless", "headless-private", "opencode", "local")
        def write(args, body):
            self.issue["comments"].append({"text": body})
        with patch.object(roles, "bd_run", write):
            jobs.submit(SimpleNamespace(task="ao-test", text="ctx", idempotency_key="hl"),
                        self.issue, "headless", "owner")
        ident = next(r for r in jobs.records(vault.load()).values()
                     if r["to_role"] == "headless")["notification_id"]
        result = self.tick2(ident, 0, "delivery_running")
        self.assertEqual(result["reason"], "running")
        self.assertIn("勿盲目重发",
                      jobs.public(jobs.records(vault.load())[ident])["hint"])
        self.tick2(ident, 120, "delivery_timeout")
        self.tick2(ident, 300, "delivery_timeout")
        final = jobs.records(vault.load())[ident]
        self.assertEqual(final["status"], "unconfirmed")
        self.assertIn("勿盲目重发", jobs.public(final)["hint"])

    def test_headless_fast_failure_carries_invalid_session_hint(self):
        vault.declare_role("headless2", "h2-private", "opencode", "local")
        def write(args, body):
            self.issue["comments"].append({"text": body})
        with patch.object(roles, "bd_run", write):
            jobs.submit(SimpleNamespace(task="ao-test", text="ctx", idempotency_key="hl2"),
                        self.issue, "headless2", "owner")
        ident = next(r for r in jobs.records(vault.load()).values()
                     if r["to_role"] == "headless2")["notification_id"]
        def deliver(route, task):
            return {"status": "delivery_failed", "command": ["opencode"],
                    "returncode": 1}
        result = jobs.tick(ident, self.row()["start"], lambda _: self.issue, deliver)
        self.assertEqual(result["status"], "delivering")
        self.assertEqual(jobs.public(result)["error_category"], "adapter_exit")
        self.assertIn("ao executor", jobs.public(result)["hint"])

    def test_permanent_failure_still_stops_immediately(self):
        self.submit()
        self.assertEqual(self.tick(0, "adapter_not_available")["status"], "failed")
        self.assertEqual(self.tick(300)["status"], "failed")
        self.assertEqual(self.attempts, [0])

    def test_definite_prelaunch_only(self):
        self.submit()
        for at in (0, 15, 30, 60, 120, 239, 299, 300):
            result = self.tick(at, "not_started_temporary")
        self.assertEqual(self.attempts, [0, 30, 60])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(self.writes), 1)

    def test_concurrency_and_explicit_new_request(self):
        with patch.object(roles, "bd_run", side_effect=lambda args, body: self.writes.append(body)):
            args = SimpleNamespace(task="ao-test", text="business", idempotency_key="one")
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(lambda _: jobs.submit(args, self.issue, "qa", "owner"), range(8)))
                list(pool.map(lambda _: self.tick(0, "adapter_completed"), range(8)))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.attempts, [0])
        self.assertEqual(self.row()["status"], "delivering")
        first = self.row()["notification_id"]
        self.submit("two")
        self.assertEqual(len(self.writes), 2)
        second = next(k for k in jobs.records(vault.load()) if k != first)
        jobs.tick(second, self.row()["start"] + 1, lambda _: self.issue, lambda *_: {"status": "delivery_timeout"})
        with self.assertRaises(vault.VaultError):
            jobs.acknowledge("ao-test", "qa", None, "synthetic-private")

    def test_interrupted_comment_reconciles_without_second_write(self):
        with self.assertRaises(vault.VaultError):
            self.submit(fail=True)
        self.assertEqual(self.row()["status"], "submitting")
        self.submit()
        with patch.object(roles, "bd_json", return_value=self.issue):
            jobs.resume("ao-test", self.row()["notification_id"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.row()["status"], "queued")

    def test_replacement_and_stop(self):
        self.submit()
        vault.declare_role("qa", "new", "codex", "local")
        self.assertEqual(self.tick(0)["reason"], "route_changed")
        self.assertFalse(self.attempts)
        for state in ("closed", "deferred", "withdrawn", "paused"):
            self.assertTrue(jobs.stopped({"status": state}))

    def test_detached_stdio(self):
        with patch.object(jobs, "spawn", ORIGINAL_SPAWN), patch.object(subprocess, "Popen") as popen:
            jobs.spawn("nt_fixture")
            kw = popen.call_args.kwargs
            self.assertTrue(kw["start_new_session"] and kw["close_fds"])
            self.assertTrue(all(kw[key] == subprocess.DEVNULL for key in ("stdin", "stdout", "stderr")))


ORIGINAL_SPAWN = jobs.spawn


class PackagedCases(unittest.TestCase):
    def test_detached_client_and_exact_ack(self):
        import time
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / ".beads").mkdir()
            store = base / "storage"
            store.write_text("""#!/bin/sh
case "$1" in
show) echo '{"id":"ao-test","status":"open"}' ;;
comment) cat >> "$HOME/comments" ;;
*) exit 99 ;;
esac
""")
            client = base / "client"
            client.write_text("""#!/bin/sh
set -eu
test "$5" = ao-test
echo "$5" >> "$HOME/inbox"
for i in 1 2 3 4 5 6 7 8 9 10; do
  test ! -f "$HOME/release" || break
  sleep 1
done
echo done > "$HOME/finished"
""")
            for executable in (store, client):
                executable.chmod(0o755)
            env = dict(HOME=folder, PATH=os.environ["PATH"], AGENTOPS_ROLE="authority",
                       AGENTOPS_AUTHORITY_ROOT=folder, AGENTOPS_BD_BIN=str(store),
                       AGENTOPS_CODEX_BIN=str(client), AGENTOPS_ACTOR="test",
                       AGENTOPS_MACHINE="fixture", AGENTOPS_CONFIG=str(base / "config"),
                       PYTHONDONTWRITEBYTECODE="1")
            ao = Path(__file__).resolve().parents[2] / "bin/ao.js"
            def call(*args, stdin="", fail=False):
                result = subprocess.run([str(ao), *args], text=True, capture_output=True,
                                        input=stdin, env=env, cwd=folder, timeout=6)
                self.assertEqual(result.returncode != 0, fail, result.stderr)
                self.assertNotIn("synthetic-private", result.stdout + result.stderr)
                return None if fail else json.loads(result.stdout)

            def wait_for(name):
                for _ in range(60):
                    if (base / name).exists():
                        return
                    time.sleep(.05)
                self.fail(name)

            call("role", "declare", "qa", "--machine", "fixture", "--client", "codex",
                 "--session", "synthetic-private")
            args = ("task", "send", "ao-test", "--to", "qa", "--text", "inspect",
                    "--idempotency-key", "same")
            start = time.monotonic()
            result = call(*args)
            print("queue ms", round((time.monotonic() - start) * 1000))
            self.assertEqual(result["status"], "queued")
            ident = result["notification_id"]
            wait_for("inbox")
            self.assertFalse((base / "finished").exists())
            self.assertTrue(call(*args)["duplicate"])
            self.assertEqual((base / "comments").read_text().count("inspect"), 1)
            self.assertEqual((base / "inbox").read_text(), "ao-test\n")
            ack = ("task", "ack", "ao-test", "--to", "qa", "--notification", ident)
            call(*ack, stdin="other", fail=True)
            self.assertEqual(call(*ack, stdin="synthetic-private")["status"], "received")
            (base / "release").touch()
            wait_for("finished")
            events = call("task", "delivery", "ao-test", "--notification", ident)["events"]
            self.assertEqual(events[-1]["status"], "received")
            self.assertNotIn("inspect", str(events))
            print("stages", [e["status"] for e in events])


if __name__ == "__main__":
    unittest.main()
