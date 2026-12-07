#!/usr/bin/env python3
"""Offline regression cases for executor sha and reviewer revision binding."""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import handoff_check  # noqa: E402


ISSUE = {
    "id": "ao-r1",
    "assignee": "worker-1",
    "labels": [],
    "metadata": {"owner": "human"},
}


def comment(author, created_at, kind, fields):
    body = "\n".join("%s: %s" % item for item in fields)
    return {
        "author": author,
        "created_at": created_at,
        "text": "```handoff %s\n%s\n```" % (kind, body),
    }


class HandoffCheckCases(unittest.TestCase):
    def run_check(self, result_fields, verdict_fields, verdict_at="2026-12-07T10:10:00Z"):
        comments = [
            comment("coordinator", "2026-12-07T10:00:00Z", "dispatch", [
                ("task", "ao-r1"),
                ("owner", "human"),
                ("worker", "worker-1"),
                ("coordinator", "coordinator"),
                ("allow", "scripts/"),
                ("accept", "python3 scripts/tests.py | rc=0"),
            ]),
            comment("worker-1", "2026-12-07T10:05:00Z", "result", result_fields),
            comment("reviewer-1", verdict_at, "verdict", verdict_fields),
        ]

        def fake_bd(*args):
            if args == ("show", "ao-r1", "--json"):
                return json.dumps([ISSUE])
            if args == ("comments", "ao-r1", "--json"):
                return json.dumps(comments)
            raise AssertionError("unexpected bd call: %r" % (args,))

        output = io.StringIO()
        with mock.patch.object(handoff_check, "bd", side_effect=fake_bd), \
                mock.patch.object(sys, "argv", ["handoff_check.py", "ao-r1", "--json"]), \
                redirect_stdout(output):
            rc = handoff_check.main()
        return rc, json.loads(output.getvalue())

    @staticmethod
    def result_fields(sha=None):
        fields = [
            ("task", "ao-r1"),
            ("actor", "worker-1"),
            ("status", "ok"),
        ]
        if sha is not None:
            fields.append(("sha", sha))
        fields.extend([
            ("files", "scripts/handoff_check.py (+)"),
            ("cmd", "python3 -m unittest scripts/tests/handoff_check_cases.py | rc=0"),
            ("notes", "done"),
        ])
        return fields

    @staticmethod
    def verdict_fields(revision_sha=None, revision_basis=None):
        fields = [
            ("task", "ao-r1"),
            ("verdict", "PASS"),
            ("reviewer", "reviewer-1"),
            ("basis", "reviewed"),
        ]
        if revision_sha is not None:
            fields.append(("revision_sha", revision_sha))
        if revision_basis is not None:
            fields.append(("revision_basis", revision_basis))
        return fields

    def test_plain_result_and_verdict_remain_compatible(self):
        rc, data = self.run_check(
            self.result_fields(),
            self.verdict_fields(),
        )
        self.assertEqual(0, rc)
        self.assertEqual(0, data["rc"])

    def test_revised_verdict_binds_original_and_revision_sha(self):
        rc, data = self.run_check(
            self.result_fields("41b0ac7"),
            self.verdict_fields(
                "4fbe01b",
                "python3 -m unittest scripts/tests/handoff_check_cases.py | rc=0",
            ),
        )
        self.assertEqual(0, rc)
        self.assertEqual(0, data["rc"])

    def test_revision_sha_requires_basis(self):
        rc, data = self.run_check(
            self.result_fields("41b0ac7"),
            self.verdict_fields(revision_sha="4fbe01b"),
        )
        self.assertEqual(2, rc)
        self.assertIn("verdict.revision_basis: missing", data["format"])

    def test_revision_basis_requires_sha(self):
        rc, data = self.run_check(
            self.result_fields("41b0ac7"),
            self.verdict_fields(revision_basis="tests | rc=0"),
        )
        self.assertEqual(2, rc)
        self.assertIn("verdict.revision_sha: missing", data["format"])

    def test_revision_requires_result_sha(self):
        rc, data = self.run_check(
            self.result_fields(),
            self.verdict_fields("4fbe01b", "tests | rc=0"),
        )
        self.assertEqual(2, rc)
        self.assertIn("result.sha: missing for revision", data["format"])

    def test_revision_sha_must_be_git_like(self):
        rc, data = self.run_check(
            self.result_fields("41b0ac7"),
            self.verdict_fields("not-a-sha", "tests | rc=0"),
        )
        self.assertEqual(3, rc)
        self.assertIn("verdict.revision_sha: invalid", data["violations"])

    def test_revision_sha_cannot_match_result_sha(self):
        rc, data = self.run_check(
            self.result_fields("41b0ac7"),
            self.verdict_fields("41b0ac7", "tests | rc=0"),
        )
        self.assertEqual(3, rc)
        self.assertIn("verdict.revision_sha: same as result", data["violations"])

    def test_abbreviated_result_sha_matches_full_revision_sha(self):
        rc, data = self.run_check(
            self.result_fields("41b0ac7"),
            self.verdict_fields("41b0ac7deadbeef", "tests | rc=0"),
        )
        self.assertEqual(3, rc)
        self.assertIn("verdict.revision_sha: same as result", data["violations"])

    def test_revision_basis_needs_command_evidence(self):
        rc, data = self.run_check(
            self.result_fields("41b0ac7"),
            self.verdict_fields("4fbe01b", "reviewed the change"),
        )
        self.assertEqual(2, rc)
        self.assertIn("verdict.revision_basis: evidence missing", data["format"])

    def test_verdict_must_still_follow_result(self):
        rc, data = self.run_check(
            self.result_fields("41b0ac7"),
            self.verdict_fields("4fbe01b", "tests | rc=0"),
            verdict_at="2026-12-07T10:00:00Z",
        )
        self.assertEqual(3, rc)
        self.assertIn("verdict.created_at: not after result", data["violations"])

    def test_self_review_is_allowed(self):
        rc, data = self.run_check(
            self.result_fields(),
            self.verdict_fields(),
        )
        self.assertEqual(0, rc)
        self.assertFalse(data["warnings"])

    def test_missing_assignee_and_out_of_allow_are_only_warnings(self):
        issue = dict(ISSUE)
        issue["assignee"] = None
        comments = [
            comment("coordinator", "2026-12-07T10:00:00Z", "dispatch", [
                ("task", "ao-r1"),
                ("owner", "human"),
                ("worker", "worker-1"),
                ("coordinator", "coordinator"),
                ("allow", "scripts/"),
                ("accept", "python3 scripts/tests.py | rc=0"),
            ]),
            comment("worker-1", "2026-12-07T10:05:00Z", "result", [
                ("task", "ao-r1"),
                ("actor", "worker-1"),
                ("status", "ok"),
                ("files", "reports/result.md (+)"),
                ("cmd", "true | rc=0"),
                ("notes", "done"),
            ]),
        ]

        def fake_bd(*args):
            if args == ("show", "ao-r1", "--json"):
                return json.dumps([issue])
            if args == ("comments", "ao-r1", "--json"):
                return json.dumps(comments)
            raise AssertionError("unexpected bd call: %r" % (args,))

        output = io.StringIO()
        with mock.patch.object(handoff_check, "bd", side_effect=fake_bd), \
                mock.patch.object(sys, "argv", ["handoff_check.py", "ao-r1", "--json"]), \
                redirect_stdout(output):
            rc = handoff_check.main()
        data = json.loads(output.getvalue())
        self.assertEqual(0, rc)
        self.assertTrue(any("assignee" in item for item in data["warnings"]))
        self.assertTrue(any("outside allow" in item for item in data["warnings"]))


if __name__ == "__main__":
    unittest.main()
