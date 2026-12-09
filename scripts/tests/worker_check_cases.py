#!/usr/bin/env python3
"""Offline tests for model probes and the worker health cache."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts" / "agentops_workers.py"


class WorkerCheckCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.config = self.root / "workers.json"
        self.health = self.root / "health.json"
        self.log = self.root / "claude.log"
        self.claude = self.root / "claude"
        self.claude.write_text(
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >>\"$FAKE_CLAUDE_LOG\"\n"
            "case \"$FAKE_PROBE_MODE\" in\n"
            "  unrecognized) echo '[claude-code:unrecognized_model]' >&2; "
            "echo '{\"result\":\"fallback\"}'; exit 0 ;;\n"
            "  rate) echo 'HTTP 429 rate limited' >&2; exit 1 ;;\n"
            "  method) echo 'HTTP 405 method not allowed' >&2; exit 1 ;;\n"
            "esac\n"
            "echo '{\"type\":\"result\",\"result\":\"pong\",\"is_error\":false}'\n",
            encoding="utf-8",
        )
        self.claude.chmod(0o700)
        self.env = os.environ.copy()
        self.env.update(
            {
                "AGENTOPS_WORKERS_CONFIG": str(self.config),
                "AGENTOPS_WORKER_HEALTH": str(self.health),
                "AGENTOPS_CLAUDE_BIN": str(self.claude),
                "AGENTOPS_WORKER_CHECK_INTERVAL": "0",
                "FAKE_CLAUDE_LOG": str(self.log),
            }
        )
        self.write_config(
            {
                "low": ["glm-5"],
                "high": ["deepseek-v4.1-flash", "glm-5.3-flash"],
                "max": ["glm-5.4"],
            }
        )

    def tearDown(self):
        self.temp.cleanup()

    def write_config(self, tiers):
        self.config.write_text(
            json.dumps({"tiers": tiers, "workers": {}}),
            encoding="utf-8",
        )

    def run_check(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(HELPER), "workers", "check", *args],
            cwd=ROOT,
            env=env or self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_successful_probe_is_cached_for_ten_minutes(self):
        first = self.run_check("--tier", "high", "--json")
        self.assertEqual(first.returncode, 0, first.stderr)
        payload = json.loads(first.stdout)
        self.assertTrue(payload["tiers"]["high"]["ok"])
        lines = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("--model deepseek-v4.1-flash", lines[0])
        self.assertIn("--effort high", lines[0])
        self.assertIn("--output-format json", lines[0])
        self.assertIn("--mcp-config", lines[0])
        self.assertIn("--strict-mcp-config", lines[0])

        second = self.run_check("--tier", "high", "--json")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(len(self.log.read_text(encoding="utf-8").splitlines()), 2)
        second_payload = json.loads(second.stdout)
        self.assertTrue(
            all(row["cached"] for row in second_payload["tiers"]["high"]["models"])
        )

        forced = self.run_check("--tier", "high", "--json", "--no-cache")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertEqual(len(self.log.read_text(encoding="utf-8").splitlines()), 4)

    def test_unrecognized_model_is_a_usable_warning_when_it_replies(self):
        env = self.env.copy()
        env["FAKE_PROBE_MODE"] = "unrecognized"
        result = self.run_check("--tier", "low", "--json", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("unrecognized_model_warning", result.stdout)
        self.assertIn('"recognized": false', result.stdout)

    def test_http_failures_are_classified(self):
        for mode, reason in (("rate", "rate_limited"), ("method", "provider_request_failed")):
            self.log.unlink(missing_ok=True)
            self.health.unlink(missing_ok=True)
            env = self.env.copy()
            env["FAKE_PROBE_MODE"] = mode
            result = self.run_check("--tier", "high", "--json", env=env)
            self.assertEqual(result.returncode, 1)
            self.assertIn(reason, result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
