#!/usr/bin/env python3
"""Isolated checks for advisory handoff result formatting."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STANDARD = """```handoff result
task: ao-test
actor: test-worker
status: ok
sha: 4109679
files: scripts/x.sh (+)
cmd: true | rc=0
notes: done
```"""
BARE_NONSTANDARD = """handoff result
task: ao-test
actor: test-worker
status: done
sha: 4109679 extra context
files: scripts/x.sh (+)
command: true | rc=0
notes: done"""
PROSE_NONSTANDARD = """handoff result: work completed with tests and no push.
baseline and commands are recorded in artifacts."""
FENCED_MISSING_FIELD = """```handoff result
task: ao-test
actor: test-worker
status: ok
sha: 4109679
files: scripts/x.sh (+)
notes: done
```"""
FENCED_HYPHEN = """```handoff-result
task: ao-test
actor: test-worker
status: ok
sha: 4109679
files: scripts/x.sh (+)
cmd: true | rc=0
notes: done
```"""
ORDINARY = "ordinary progress update"


class HandoffSubmitCheckCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        repo = Path(self.temp.name) / "repo"
        self.repo = repo
        (repo / "scripts").mkdir(parents=True)
        (repo / ".beads").mkdir()
        shutil.copy2(ROOT / "scripts" / "agentops_bd.sh", repo / "scripts" / "agentops_bd.sh")
        shutil.copy2(
            ROOT / "scripts" / "handoff_submit_check.py",
            repo / "scripts" / "handoff_submit_check.py",
        )
        self.calls = Path(self.temp.name) / "calls"
        self.call_count = Path(self.temp.name) / "call-count"
        self.fake_bd = Path(self.temp.name) / "fake-bd"
        self.fake_bd.write_text(
            "#!/bin/sh\n"
            "if printf '%s\\n' \"$@\" | grep -qx role; then\n"
            "  printf '%s\\n' authority\n"
            "  exit 0\n"
            "fi\n"
            "count=$(cat \"" + str(self.call_count) + "\" 2>/dev/null || printf '0\\n')\n"
            "printf '%s\\n' \"$((count + 1))\" >\"" + str(self.call_count) + "\"\n"
            "cat >\"" + str(self.calls) + "\"\n"
            "if [ \"${FAKE_BD_RC:-0}\" -ne 0 ]; then\n"
            "  printf '%s\\n' 'authority write failed' >&2\n"
            "  exit \"${FAKE_BD_RC:-0}\"\n"
            "fi\n"
            "printf '%s\\n' 'comment stored'\n",
            encoding="utf-8",
        )
        self.fake_bd.chmod(0o755)

    def tearDown(self):
        self.temp.cleanup()

    def submit(self, text: str, bd_rc: int = 0, force: bool = False) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment.update(
            {
                "AGENTOPS_ACTOR": "test-actor",
                "AGENTOPS_BD_BIN": str(self.fake_bd),
                "AGENTOPS_ROLE": "authority",
                "FAKE_BD_RC": str(bd_rc),
            }
        )
        command = [
                str(self.repo / "scripts" / "agentops_bd.sh"),
                "--authority",
                "comment",
                "ao-test",
                "--stdin",
            ]
        if force:
            command.append("--force")
        return subprocess.run(
            command,
            input=text,
            capture_output=True,
            text=True,
            cwd=self.repo,
            env=environment,
            check=False,
        )

    def assert_one_unchanged_write(self, text: str) -> None:
        self.assertEqual(self.calls.read_text(encoding="utf-8"), text)
        self.assertEqual(self.call_count.read_text(encoding="utf-8").strip(), "1")

    def test_text_and_force(self):
        env = dict(os.environ, AGENTOPS_ROLE="authority", AGENTOPS_ACTOR="probe",
                   AGENTOPS_BD_BIN=str(self.fake_bd), FAKE_BD_RC="77")
        for i, flags in enumerate(([], ["--force"]), 1):
            process = subprocess.run([str(self.repo / "scripts/agentops_bd.sh"), "task", "comment",
                                      "ao-x", "--text", BARE_NONSTANDARD, *flags],
                                     env=env, capture_output=True, text=True)
            self.assertEqual(process.returncode, 77)
            self.assertEqual(process.stderr.count("diagnostic"), int(not flags))
            self.assertIn("authority write failed", process.stderr)
            self.assertEqual(int(self.call_count.read_text()), i)

    def test_standard_result_is_forwarded_unchanged_without_diagnostic(self):
        process = self.submit(STANDARD)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assert_one_unchanged_write(STANDARD)
        self.assertEqual(process.stdout.strip(), "comment stored")
        self.assertNotIn("handoff result diagnostic", process.stderr)

    def test_ordinary_message_is_forwarded_without_diagnostic(self):
        process = self.submit(ORDINARY)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assert_one_unchanged_write(ORDINARY)
        self.assertNotIn("handoff result diagnostic", process.stderr)

    def test_bare_nonstandard_result_is_submitted_once_with_diagnostics(self):
        process = self.submit(BARE_NONSTANDARD)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assert_one_unchanged_write(BARE_NONSTANDARD)
        self.assertIn("fenced handoff result block", process.stderr)
        self.assertIn("status must be ok", process.stderr)
        self.assertIn("use cmd, not command", process.stderr)
        self.assertIn("pure 7-64 character hash", process.stderr)
        self.assertIn("does not mark acceptance or success", process.stderr)
        self.assertNotIn("PASS", process.stderr)
        self.assertNotIn("accepted", process.stderr)
        self.assertIn("--force", process.stderr)

    def test_force_bypasses_advisory_and_still_writes_unchanged(self):
        process = self.submit(BARE_NONSTANDARD, force=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assert_one_unchanged_write(BARE_NONSTANDARD)
        self.assertIn("bypassed (--force)", process.stderr)
        self.assertNotIn("handoff result diagnostic", process.stderr)

    def test_prose_result_is_submitted_once_with_diagnostics(self):
        process = self.submit(PROSE_NONSTANDARD)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assert_one_unchanged_write(PROSE_NONSTANDARD)
        self.assertIn("fenced handoff result block", process.stderr)
        self.assertIn("does not mark acceptance or success", process.stderr)

    def test_fenced_missing_field_is_submitted_once_with_diagnostics(self):
        process = self.submit(FENCED_MISSING_FIELD)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assert_one_unchanged_write(FENCED_MISSING_FIELD)
        self.assertIn("missing fields: cmd", process.stderr)
        self.assertIn("does not mark acceptance or success", process.stderr)

    def test_hyphen_heading_is_submitted_once_with_diagnostics(self):
        process = self.submit(FENCED_HYPHEN)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assert_one_unchanged_write(FENCED_HYPHEN)
        self.assertIn("use spaces between handoff and result", process.stderr)
        self.assertIn("does not mark acceptance or success", process.stderr)

    def test_real_write_failure_is_returned_once_without_retry(self):
        process = self.submit(BARE_NONSTANDARD, bd_rc=77)
        self.assertEqual(process.returncode, 77)
        self.assert_one_unchanged_write(BARE_NONSTANDARD)
        self.assertIn("handoff result diagnostic", process.stderr)
        self.assertNotIn("comment stored", process.stdout)


if __name__ == "__main__":
    unittest.main()
