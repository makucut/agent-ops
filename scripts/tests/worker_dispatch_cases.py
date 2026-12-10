#!/usr/bin/env python3
"""Offline tests for profile-and-tier worker dispatch selection."""

import json
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone


ROOT = pathlib.Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts" / "agentops_workers.py"


class WorkerDispatchCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.ao = self.root / "ao"
        self.claude = self.root / "claude"
        self.log = self.root / "ao.log"
        self.comment = self.root / "comment.txt"
        self.worker_log = self.root / "worker.log"
        self.health = self.root / "health.json"
        self.config = self.root / "workers.json"
        self.ao.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = --readonly ] && [ \"$2\" = show ]; then\n"
            "  printf '%s\\n' \"$FAKE_ISSUE\"\n"
            "  exit 0\n"
            "fi\n"
            "if [ \"$1\" = route-vault ] && [ \"$2\" = store ]; then\n"
            "  printf '%s\\n' '{\"route_id\":\"rt_offline\"}'\n"
            "  exit 0\n"
            "fi\n"
            "printf '%s\\n' \"$*\" >>\"$FAKE_AO_LOG\"\n"
            "if [ \"$1\" = comment ]; then "
            "{ printf '%s\\n' '---COMMENT---'; cat; } >>\"$FAKE_COMMENT\"; fi\n"
            "exit 0\n",
            encoding="utf-8",
        )
        self.ao.chmod(0o700)
        self.claude.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        self.claude.chmod(0o700)
        self.worker = self.root / "worker"
        self.worker.write_text(
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >>\"$FAKE_WORKER_LOG\"\n"
            "if [ -n \"${FAKE_WORKER_OUTPUT-}\" ]; then "
            "printf '%s\\n' \"$FAKE_WORKER_OUTPUT\"; fi\n"
            "exit \"${FAKE_WORKER_RC:-0}\"\n",
            encoding="utf-8",
        )
        self.worker.chmod(0o700)
        self.write_config()
        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        self.health.write_text(
            json.dumps(
                {
                    "version": 1,
                    "entries": {
                        "high/deepseek-v4.1-flash": {
                            "ok": True,
                            "reason": "ok",
                            "checked_at": now,
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        self.issue = {
            "id": "ao-x",
            "title": "profile dispatch",
            "status": "open",
            "metadata": {
                "kind": "subtask",
                "owner": "owner/codex@machine",
                "coordinator": "coordinator/codex@machine",
                "project": "agent-ops",
                "allow": ["scripts/"],
                "accept": "dispatch target resolves",
            },
        }
        self.env = os.environ.copy()
        self.env.update(
            {
                "AGENTOPS_ACTOR": "coordinator-actor",
                "AGENTOPS_AO_BIN": str(self.ao),
                "AGENTOPS_WORKERS_CONFIG": str(self.config),
                "AGENTOPS_WORKER_HEALTH": str(self.health),
                "AGENTOPS_CLAUDE_BIN": str(self.claude),
                "AGENTOPS_WORKER_CHECK_INTERVAL": "0",
                "FAKE_ISSUE": json.dumps(self.issue),
                "FAKE_AO_LOG": str(self.log),
                "FAKE_COMMENT": str(self.comment),
                "FAKE_WORKER_LOG": str(self.worker_log),
            }
        )

    def tearDown(self):
        self.temp.cleanup()

    def write_config(self):
        self.config.write_text(
            json.dumps(
                {
                    "tiers": {
                        "low": ["glm-5"],
                        "high": ["deepseek-v4.1-flash", "glm-5.3-flash"],
                        "max": ["glm-5.4"],
                    },
                    "workers": {
                        "frontend-test/claude@machine": {
                            "command": "%s -- --print" % self.worker,
                            "model": "frontend-test",
                            "client": "claude",
                            "machine": "machine",
                            "profile": "frontend-test",
                            "enabled": True,
                            "disabled_reason": None,
                            "disabled_at": None,
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

    def run_dispatch(self, *args):
        return subprocess.run(
            [
                sys.executable,
                str(HELPER),
                "dispatch",
                "ao-x",
                "--ao",
                str(self.ao),
                *args,
            ],
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_profile_and_tier_resolve_model_and_forward_tier(self):
        result = self.run_dispatch("--profile", "frontend-test", "--tier", "high")
        self.assertEqual(result.returncode, 0, result.stderr)
        worker_args = self.worker_log.read_text(encoding="utf-8").strip()
        tokens = shlex.split(worker_args)
        self.assertIn("--tier high", worker_args)
        self.assertIn("--model deepseek-v4.1-flash", worker_args)
        separator = tokens.index("--")
        self.assertLess(tokens.index("--tier"), separator)
        self.assertLess(tokens.index("--model"), separator)
        self.assertIn("Task ID: ao-x. Read the dispatch comment and execute.", worker_args)
        self.assertIn("Task ID: ao-x", worker_args)
        updates = self.log.read_text(encoding="utf-8")
        self.assertIn("worker_profile=frontend-test", updates)
        self.assertIn("worker_tier=high", updates)
        self.assertIn("worker_model=deepseek-v4.1-flash", updates)
        comment = self.comment.read_text(encoding="utf-8")
        self.assertIn("worker_profile: frontend-test", comment)
        self.assertIn("worker_tier: high", comment)
        self.assertIn("worker_model: deepseek-v4.1-flash", comment)

    def test_profile_dispatch_requires_tier(self):
        result = self.run_dispatch("--profile", "frontend-test")
        self.assertEqual(result.returncode, 1)
        self.assertIn("profile dispatch requires --tier", result.stderr)
        self.assertFalse(self.worker_log.exists())

    def test_dispatch_explicit_model_with_tier(self):
        result = self.run_dispatch(
            "--profile",
            "frontend-test",
            "--tier",
            "high",
            "--model",
            "glm-5.3-flash",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--tier high", self.worker_log.read_text(encoding="utf-8"))
        self.assertIn("--model glm-5.3-flash", self.worker_log.read_text(encoding="utf-8"))
        updates = self.log.read_text(encoding="utf-8")
        self.assertIn("worker_tier=high", updates)
        self.assertIn("worker_model=glm-5.3-flash", updates)
        self.assertIn("worker_model: glm-5.3-flash", self.comment.read_text(encoding="utf-8"))

    def test_dispatch_model_without_tier(self):
        result = self.run_dispatch(
            "--worker",
            "frontend-test/claude@machine",
            "--model",
            "glm-5.3-flash",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--model glm-5.3-flash", self.worker_log.read_text(encoding="utf-8"))
        self.assertIn("worker_model=glm-5.3-flash", self.log.read_text(encoding="utf-8"))

    def test_dispatch_model_must_belong_to_tier(self):
        result = self.run_dispatch(
            "--profile",
            "frontend-test",
            "--tier",
            "high",
            "--model",
            "glm-5",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--model glm-5", self.worker_log.read_text(encoding="utf-8"))
        self.assertIn(
            "warning: model glm-5 is not configured for tier high",
            self.comment.read_text(encoding="utf-8"),
        )

    def test_dispatch_tier_fallback_warns_when_no_healthy_model(self):
        self.health.write_text(json.dumps({"version": 1, "entries": {}}))
        result = self.run_dispatch("--profile", "frontend-test", "--tier", "high")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--model deepseek-v4.1-flash", self.worker_log.read_text(encoding="utf-8"))
        self.assertIn(
            "warning: no healthy model for tier: high",
            self.comment.read_text(encoding="utf-8"),
        )

    def test_dispatch_without_session_warns_but_runs(self):
        result = self.run_dispatch("--worker", "frontend-test/claude@machine")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Task ID: ao-x", self.worker_log.read_text(encoding="utf-8"))
        self.assertIn(
            "warning: session route missing",
            self.comment.read_text(encoding="utf-8"),
        )

    def test_antigravity_dispatch_uses_conversation_flag(self):
        self.write_config()
        data = json.loads(self.config.read_text(encoding="utf-8"))
        data["workers"]["creative-engine/antigravity@machine"] = {
            "command": "%s -- --print" % self.worker,
            "model": "creative-engine",
            "client": "antigravity",
            "machine": "machine",
            "profile": "",
            "enabled": True,
            "disabled_reason": None,
            "disabled_at": None,
        }
        self.config.write_text(json.dumps(data, indent=2), encoding="utf-8")
        result = self.run_dispatch(
            "--worker",
            "creative-engine/antigravity@machine",
            "--session",
            "agy-session",
            "--model",
            "creative-engine",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        worker_args = self.worker_log.read_text(encoding="utf-8")
        self.assertIn("--conversation agy-session", worker_args)
        self.assertNotIn("--session agy-session", worker_args)

    def test_dispatch_supports_session_placeholder(self):
        self.write_config()
        data = json.loads(self.config.read_text(encoding="utf-8"))
        data["workers"]["creative-engine/antigravity@machine"] = {
            "command": "%s --conversation {session} -- --print" % self.worker,
            "model": "creative-engine",
            "client": "antigravity",
            "machine": "machine",
            "profile": "",
            "enabled": True,
            "disabled_reason": None,
            "disabled_at": None,
        }
        self.config.write_text(json.dumps(data, indent=2), encoding="utf-8")
        result = self.run_dispatch(
            "--worker",
            "creative-engine/antigravity@machine",
            "--session",
            "agy-session",
            "--model",
            "creative-engine",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        worker_args = self.worker_log.read_text(encoding="utf-8")
        self.assertIn("--conversation agy-session", worker_args)
        self.assertNotIn("--session agy-session", worker_args)

    def test_dispatch_returns_structured_worker_error(self):
        self.env["FAKE_WORKER_OUTPUT"] = json.dumps(
            {"is_error": True, "result": "provider quota exhausted"}
        )
        result = self.run_dispatch("--profile", "frontend-test", "--tier", "high")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("provider quota exhausted", result.stderr)
        comment = self.comment.read_text(encoding="utf-8")
        self.assertIn("dispatch_error: provider quota exhausted", comment)

    def test_dispatch_returns_nonzero_stdout_error(self):
        self.env["FAKE_WORKER_OUTPUT"] = "stdout transport failed"
        self.env["FAKE_WORKER_RC"] = "3"
        result = self.run_dispatch("--profile", "frontend-test", "--tier", "high")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("stdout transport failed", result.stderr)
        self.assertIn("dispatch_error: stdout transport failed", self.comment.read_text(encoding="utf-8"))

    def test_profile_dispatch_requires_claude_worker(self):
        self.write_config()
        data = json.loads(self.config.read_text(encoding="utf-8"))
        data["workers"]["frontend-test/claude@machine"]["client"] = "opencode"
        self.config.write_text(json.dumps(data), encoding="utf-8")
        result = self.run_dispatch("--profile", "frontend-test", "--tier", "high")
        self.assertEqual(result.returncode, 1)
        self.assertIn("must use a Claude client", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
