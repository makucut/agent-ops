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

    def test_unknown_and_late_receipt(self):
        self.submit()
        for at in (0, 15, 30, 60, 120):
            result = self.tick(at)
        self.assertEqual(self.attempts, [0])
        self.assertEqual(result["status"], "unconfirmed")
        ident = result["notification_id"]
        for key, role, target in (("wrong", "qa", "synthetic-private"), (ident, "pm", "synthetic-private"),
                                  (ident, "qa", "other")):
            with self.assertRaises(vault.VaultError):
                jobs.acknowledge("ao-test", role, key, target)
        for _ in range(2):
            ack = jobs.acknowledge("ao-test", "qa", ident, "synthetic-private")
            self.assertEqual(ack["status"], "received")
        self.assertNotIn("synthetic-private", json.dumps(result))
        self.assertNotIn("business", json.dumps(result))

    def test_definite_prelaunch_only(self):
        self.submit()
        for at in (0, 15, 30, 60, 120):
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


if __name__ == "__main__":
    unittest.main()
