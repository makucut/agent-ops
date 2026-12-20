#!/usr/bin/env python3
"""Verify the explicit ao install launcher and backup behavior."""

import json
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


class InstallCommandCases(unittest.TestCase):
    def run_install(self, home, *args):
        env = os.environ.copy()
        env["HOME"] = str(home)
        return subprocess.run(
            ["node", str(ROOT / "bin/ao.js"), "install", *args],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_install_writes_versioned_launcher(self):
        with tempfile.TemporaryDirectory() as temp:
            home = pathlib.Path(temp)
            result = self.run_install(home)
            self.assertEqual(result.returncode, 0, result.stderr)
            launcher = home / ".local/bin/ao"
            self.assertTrue(launcher.is_file())
            package = json.loads((ROOT / "package.json").read_text())
            launcher_text = launcher.read_text()
            self.assertIn(
                f"npm exec --prefix", launcher_text,
            )
            self.assertIn(
                f"--package={package['name']}@{package['version']}", launcher_text,
            )
            self.assertEqual(launcher.stat().st_mode & 0o111, 0o111)

    def test_install_backs_up_an_existing_launcher(self):
        with tempfile.TemporaryDirectory() as temp:
            home = pathlib.Path(temp)
            launcher = home / ".local/bin/ao"
            launcher.parent.mkdir(parents=True)
            launcher.write_text("#!/bin/sh\necho old\n")
            result = self.run_install(home)
            self.assertEqual(result.returncode, 0, result.stderr)
            backups = list((home / ".local/state/agent-ops/backups").glob("*-ao"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(), "#!/bin/sh\necho old\n")

    def test_install_help_is_actor_free(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.run_install(pathlib.Path(temp), "--help")
            self.assertEqual(result.returncode, 0)
            self.assertIn("Usage: ao install", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
