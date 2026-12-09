#!/usr/bin/env python3
"""Test local password prompting and authority-routed work access commands."""

import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "scripts" / "agentops_bd.sh"


class WebAuthCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.authority = self.root / "authority"
        self.client = self.root / "client"
        self.bin = self.root / "bin"
        self.issues = self.root / "issues.json"
        self.ssh_log = self.root / "ssh.log"
        self.ssh_stdin = self.root / "ssh.stdin"
        for directory in (self.authority, self.client, self.bin):
            directory.mkdir()
        for repository in (self.authority, self.client):
            (repository / "scripts").mkdir()
            (repository / "config").mkdir()
            shutil.copy2(WRAPPER, repository / "scripts" / "agentops_bd.sh")
            for name in (
                "agentops_web.py",
                "agentops_web_access.py",
                "agentops_route_vault.py",
            ):
                shutil.copy2(ROOT / "scripts" / name, repository / "scripts" / name)
        (self.authority / "config" / "agentops.conf").write_text(
            "role=authority\n", encoding="utf-8"
        )
        (self.authority / ".beads").mkdir()
        (self.client / "config" / "agentops.conf").write_text(
            "role=client\nssh_host=test-authority\nremote_repo=/srv/agent-ops\n",
            encoding="utf-8",
        )
        self.issues.write_text(
            json.dumps(
                [
                    {
                        "id": "ao-main",
                        "title": "Demo",
                        "status": "open",
                        "metadata": {
                            "kind": "main",
                            "owner": "human",
                            "project": "demo",
                        },
                    }
                ]
            ),
            encoding="utf-8",
        )
        self.bd = self.bin / "bd"
        self.bd.write_text(
            textwrap.dedent(
                """\
                #!/bin/sh
                set -eu
                while [ "${1:-}" = "--actor" ]; do
                  shift 2
                done
                case "${1:-}" in
                  list) cat "$FAKE_ISSUES" ;;
                  *) exit 2 ;;
                esac
                """
            ),
            encoding="utf-8",
        )
        self.bd.chmod(0o755)
        self.ssh = self.bin / "ssh"
        self.ssh.write_text(
            textwrap.dedent(
                """\
                #!/bin/sh
                set -eu
                printf '%s\\n' "$@" >"$FAKE_SSH_LOG"
                cat >"$FAKE_SSH_STDIN"
                exit 0
                """
            ),
            encoding="utf-8",
        )
        self.ssh.chmod(0o755)
        self.env = os.environ.copy()
        self.env.pop("AGENTOPS_CONFIG", None)
        self.env.update(
            {
                "PATH": str(self.bin) + os.pathsep + self.env["PATH"],
                "AGENTOPS_BD_BIN": str(self.bd),
                "AGENTOPS_ROUTE_VAULT": str(self.root / "vault.json"),
                "AGENTOPS_NOW": "2026-12-10T00:00:00Z",
                "FAKE_ISSUES": str(self.issues),
                "FAKE_SSH_LOG": str(self.ssh_log),
                "FAKE_SSH_STDIN": str(self.ssh_stdin),
            }
        )

    def tearDown(self):
        self.temp.cleanup()

    def run_command(self, repository, args, actor="test-actor", input_bytes=None):
        env = self.env.copy()
        env["HOME"] = str(repository)
        if actor is None:
            env.pop("AGENTOPS_ACTOR", None)
        else:
            env["AGENTOPS_ACTOR"] = actor
        return subprocess.run(
            [str(repository / "scripts" / "agentops_bd.sh"), *args],
            cwd=repository,
            env=env,
            input=input_bytes,
            capture_output=True,
            text=False,
            check=False,
        )

    def test_authority_register_revoke_and_actor_free_list(self):
        password = b"authority password"
        registered = self.run_command(
            self.authority,
            [
                "web",
                "access",
                "register",
                "--name",
                "partner",
                "--project",
                "demo",
                "--stdin",
                "--json",
            ],
            input_bytes=password,
        )
        self.assertEqual(registered.returncode, 0, registered.stderr.decode())
        row = json.loads(registered.stdout)
        self.assertTrue(row["access_id"].startswith("wa_"))
        raw = (self.root / "vault.json").read_text(encoding="utf-8")
        self.assertNotIn(password.decode(), raw)

        listed = self.run_command(
            self.authority, ["web", "access", "list", "--json"], actor=None
        )
        self.assertEqual(listed.returncode, 0, listed.stderr.decode())
        self.assertEqual(json.loads(listed.stdout)[0]["name"], "partner")

        revoked = self.run_command(
            self.authority,
            ["web", "access", "revoke", "--stdin", "--json"],
            input_bytes=password,
        )
        self.assertEqual(revoked.returncode, 0, revoked.stderr.decode())
        self.assertIsNotNone(json.loads(revoked.stdout)["revoked_at"])

    def test_client_prompts_locally_and_routes_without_authority_login(self):
        for name in (self.ssh_log, self.ssh_stdin):
            name.unlink(missing_ok=True)
        password = b"local secret with spaces\n"
        result = self.run_command(
            self.client,
            [
                "web",
                "access",
                "register",
                "--name",
                "partner",
                "--project",
                "demo",
            ],
            actor="client-actor",
            input_bytes=password,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        args = self.ssh_log.read_text(encoding="utf-8")
        self.assertIn("AGENTOPS_ACTOR='client-actor'", args)
        self.assertIn("'--stdin'", args)
        self.assertNotIn("local secret", args)
        self.assertEqual(self.ssh_stdin.read_bytes(), b"local secret with spaces")

    def test_client_stdin_and_actor_free_list(self):
        for name in (self.ssh_log, self.ssh_stdin):
            name.unlink(missing_ok=True)
        password = b"stdin secret"
        result = self.run_command(
            self.client,
            ["web", "access", "revoke", "--stdin"],
            input_bytes=password,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        args = self.ssh_log.read_text(encoding="utf-8")
        self.assertIn("'--stdin'", args)
        self.assertEqual(self.ssh_stdin.read_bytes(), password)

        missing_actor = self.run_command(
            self.client,
            ["web", "access", "register", "--name", "x", "--project", "demo", "--stdin"],
            actor=None,
            input_bytes=b"unused",
        )
        self.assertEqual(missing_actor.returncode, 2)

        for name in (self.ssh_log, self.ssh_stdin):
            name.unlink(missing_ok=True)
        listed = self.run_command(
            self.client, ["web", "access", "list", "--json"], actor=None
        )
        self.assertEqual(listed.returncode, 0, listed.stderr.decode())
        args = self.ssh_log.read_text(encoding="utf-8")
        self.assertNotIn("AGENTOPS_ACTOR=", args)


if __name__ == "__main__":
    unittest.main(verbosity=2)
