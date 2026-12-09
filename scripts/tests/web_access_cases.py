#!/usr/bin/env python3
"""Offline tests for registered external work passwords."""

import json
import os
import pathlib
import sys
import tempfile
import textwrap
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agentops_web_access as access


class WorkAccessCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.vault_path = self.root / "vault.json"
        self.issues_path = self.root / "issues.json"
        self.bd = self.root / "bd"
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
        self.issues_path.write_text(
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
        self.env = os.environ.copy()
        self.env.update(
            {
                "AGENTOPS_ROUTE_VAULT": str(self.vault_path),
                "AGENTOPS_BD_BIN": str(self.bd),
                "AGENTOPS_ACTOR": "test-actor",
                "AGENTOPS_NOW": "2026-12-10T00:00:00Z",
                "FAKE_ISSUES": str(self.issues_path),
            }
        )
        self.old_env = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.env)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old_env)
        self.temp.cleanup()

    def register(self, password="shared password", expires="1h"):
        return access.register("partner", ["demo"], expires, password, "test-actor")

    def test_empty_password_is_rejected(self):
        with self.assertRaises(access.AccessError):
            self.register(password="")

    def test_register_list_and_authenticate(self):
        password = "x" * 300
        row = self.register(password=password, expires=None)
        self.assertTrue(row["access_id"].startswith("wa_"))
        self.assertEqual(row["capabilities"], ["read", "claim", "comment"])
        raw = self.vault_path.read_text(encoding="utf-8")
        self.assertNotIn(password, raw)
        self.assertIn("work_accesses", raw)
        listed = access.list_accesses()
        self.assertEqual(len(listed), 1)
        self.assertNotIn("digest", listed[0])
        authenticated = access.authenticate(password)
        self.assertEqual(authenticated["access_id"], row["access_id"])
        self.assertIsNone(access.authenticate(password + "x"))

    def test_duplicate_active_password_is_rejected(self):
        self.register(password="duplicate")
        with self.assertRaises(access.AccessError):
            self.register(password="duplicate")
        self.assertEqual(len(access.list_accesses()), 1)

    def test_revoke_requires_exact_password(self):
        password = "revoke-me"
        row = self.register(password=password, expires=None)
        with self.assertRaises(access.AccessError):
            access.revoke("wrong", "test-actor")
        self.assertIsNotNone(access.authenticate(password))
        revoked = access.revoke(password, "test-actor", reason="finished")
        self.assertEqual(revoked["access_id"], row["access_id"])
        self.assertIsNotNone(revoked["revoked_at"])
        self.assertEqual(revoked["revoke_reason"], "finished")
        self.assertIsNone(access.authenticate(password))

    def test_expiry_and_unknown_project_fail_closed(self):
        row = self.register(password="expires", expires="1h")
        self.assertTrue(row["active"])
        os.environ["AGENTOPS_NOW"] = "2026-12-10T02:00:00Z"
        self.assertIsNone(access.authenticate("expires"))
        self.assertFalse(access.list_accesses()[0]["active"])
        with self.assertRaises(access.AccessError):
            access.register("unknown", ["missing"], None, "password", "test-actor")


if __name__ == "__main__":
    unittest.main(verbosity=2)
