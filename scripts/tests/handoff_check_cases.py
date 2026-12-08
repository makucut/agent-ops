#!/usr/bin/env python3
"""Offline regression cases for Agent Ops handoff checking."""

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

DISPATCH_FIELDS = [
    ("task", "ao-r1"),
    ("owner", "human"),
    ("worker", "worker-1"),
    ("coordinator", "coordinator"),
    ("allow", "scripts/"),
    ("accept", "python3 scripts/tests.py | rc=0"),
]


def block(kind, fields):
    body = "\n".join("%s: %s" % item for item in fields)
    return "```handoff %s\n%s\n```" % (kind, body)


def bare_block(kind, fields):
    body = "\n".join("%s: %s" % item for item in fields)
    return "handoff %s\n%s" % (kind, body)


def comment(author, created_at, text):
    return {
        "author": author,
        "created_at": created_at,
        "text": text,
    }


def dispatch_fields(task="ao-r1", allow="scripts/"):
    fields = [item for item in DISPATCH_FIELDS]
    fields[0] = ("task", task)
    fields[4] = ("allow", allow)
    return fields


def result_fields(
    sha=None,
    task="ao-r1",
    actor="worker-1",
    status="ok",
    files="scripts/handoff_check.py (+)",
    cmd="python3 -m unittest scripts/tests/handoff_check_cases.py | rc=0",
):
    fields = [
        ("task", task),
        ("actor", actor),
        ("status", status),
    ]
    if sha is not None:
        fields.append(("sha", sha))
    fields.extend([
        ("files", files),
        ("cmd", cmd),
        ("notes", "done"),
    ])
    return fields


def verdict_fields(
    task="ao-r1",
    verdict="PASS",
    reviewer="reviewer-1",
    revision_sha=None,
    revision_basis=None,
):
    fields = [
        ("task", task),
        ("verdict", verdict),
        ("reviewer", reviewer),
        ("basis", "reviewed"),
    ]
    if revision_sha is not None:
        fields.append(("revision_sha", revision_sha))
    if revision_basis is not None:
        fields.append(("revision_basis", revision_basis))
    return fields


def standard_comments(result, verdict=None, dispatch=None):
    comments = [
        comment(
            "coordinator",
            "2026-12-07T10:00:00Z",
            block("dispatch", dispatch or DISPATCH_FIELDS),
        ),
        comment("worker-1", "2026-12-07T10:05:00Z", block("result", result)),
    ]
    if verdict is not None:
        comments.append(
            comment("reviewer-1", "2026-12-07T10:10:00Z", block("verdict", verdict))
        )
    return comments


class HandoffCheckCases(unittest.TestCase):
    def check_comments(self, issue, comments):
        def fake_bd(*args):
            if args == ("show", issue["id"], "--json"):
                return json.dumps([issue])
            if args == ("comments", issue["id"], "--json"):
                return json.dumps(comments)
            raise AssertionError("unexpected bd call: %r" % (args,))

        output = io.StringIO()
        with mock.patch.object(handoff_check, "bd", side_effect=fake_bd), \
                mock.patch.object(
                    sys, "argv", ["handoff_check.py", issue["id"], "--json"]
                ), \
                redirect_stdout(output):
            rc = handoff_check.main()
        return rc, json.loads(output.getvalue())

    def run_check(
        self,
        result,
        verdict=None,
        dispatch=None,
        issue=None,
    ):
        return self.check_comments(
            issue or dict(ISSUE),
            standard_comments(result, verdict=verdict, dispatch=dispatch),
        )

    def test_plain_result_and_verdict_remain_compatible(self):
        rc, data = self.run_check(result_fields(), verdict_fields())
        self.assertEqual(0, rc)
        self.assertEqual(0, data["rc"])
        self.assertNotIn("review_required", data)

    def test_review_labels_are_not_checks(self):
        issue = dict(ISSUE)
        issue["labels"] = ["review:required"]
        rc, data = self.run_check(result_fields(), verdict_fields(), issue=issue)
        self.assertEqual(0, rc)
        self.assertNotIn("review_required", data)

    def test_no_review_label_is_valid(self):
        rc, data = self.run_check(result_fields())
        self.assertEqual(0, rc)
        self.assertEqual([], data["warnings"])
        self.assertEqual([], data["blockers"])

    def test_new_protocol_owner_self_review_is_valid(self):
        issue = {
            "id": "ao-r1",
            "assignee": "owner-agent",
            "labels": [],
            "metadata": {
                "owner": "human",
                "worker": "owner-agent",
            },
        }
        comments = [
            comment(
                "owner-agent",
                "2026-12-07T10:00:00Z",
                block("dispatch", dispatch_fields(allow="scripts/")),
            ),
            comment(
                "owner-agent",
                "2026-12-07T10:05:00Z",
                block(
                    "result",
                    result_fields(
                        actor="owner-agent",
                        files="reports/self-review.md (+)",
                    ),
                ),
            ),
            comment(
                "owner-agent",
                "2026-12-07T10:10:00Z",
                block("verdict", verdict_fields(reviewer="owner-agent")),
            ),
        ]
        rc, data = self.check_comments(issue, comments)
        self.assertEqual(0, rc)
        self.assertTrue(
            any("outside allow hint" in item for item in data["warnings"])
        )
        self.assertEqual([], data["blockers"])

    def test_allow_scope_is_warning_only(self):
        rc, data = self.run_check(
            result_fields(files="reports/result.md (+)"),
        )
        self.assertEqual(0, rc)
        self.assertTrue(
            any("outside allow hint" in item for item in data["warnings"])
        )
        self.assertEqual([], data["blockers"])

    def test_result_task_mismatch_blocks(self):
        rc, data = self.run_check(
            result_fields(task="ao-other"),
            verdict_fields(task="ao-other"),
        )
        self.assertEqual(2, rc)
        self.assertIn("result.task: mismatch", data["blockers"])
        self.assertIn("verdict.task: mismatch", data["blockers"])

    def test_dispatch_task_mismatch_blocks(self):
        rc, data = self.run_check(
            result_fields(),
            dispatch=dispatch_fields(task="ao-other"),
        )
        self.assertEqual(2, rc)
        self.assertIn("dispatch.task: mismatch", data["blockers"])

    def test_missing_command_evidence_blocks(self):
        rc, data = self.run_check(
            result_fields(cmd="python3 -m unittest scripts/tests/handoff_check_cases.py"),
        )
        self.assertEqual(2, rc)
        self.assertIn("result.cmd[0].rc: missing", data["blockers"])

    def test_missing_cmd_blocks(self):
        fields = [item for item in result_fields() if item[0] != "cmd"]
        rc, data = self.run_check(fields)
        self.assertEqual(2, rc)
        self.assertIn("result.cmd: missing", data["blockers"])

    def test_result_status_is_required(self):
        fields = [item for item in result_fields() if item[0] != "status"]
        rc, data = self.run_check(fields)
        self.assertEqual(2, rc)
        self.assertIn("result.status: missing", data["blockers"])

    def test_result_released_and_the_end_are_valid(self):
        for status in ("released", "the end"):
            rc, data = self.run_check(result_fields(status=status))
            self.assertEqual(0, rc)
            self.assertEqual([], data["blockers"])

    def test_missing_assignee_is_diagnostic_only(self):
        issue = dict(ISSUE)
        issue["assignee"] = None
        rc, data = self.run_check(result_fields(), issue=issue)
        self.assertEqual(0, rc)
        self.assertIn("assignee: missing", data["diagnostics"])
        self.assertEqual([], data["warnings"])

    def test_metadata_worker_identity_is_accepted(self):
        issue = {
            "id": "ao-r1",
            "assignee": "stale-assignee",
            "labels": [],
            "metadata": {"owner": "human", "worker": "model/codex@host"},
        }
        rc, data = self.run_check(
            result_fields(actor="model/codex@host"),
            issue=issue,
        )
        self.assertEqual(0, rc)
        self.assertNotIn(
            "result.actor: differs from metadata.worker (diagnostic only)",
            data["diagnostics"],
        )

    def test_metadata_worker_mismatch_is_diagnostic_only(self):
        issue = {
            "id": "ao-r1",
            "assignee": "worker-1",
            "labels": [],
            "metadata": {"owner": "human", "worker": "model/codex@host"},
        }
        rc, data = self.run_check(result_fields(), issue=issue)
        self.assertEqual(0, rc)
        self.assertIn(
            "result.actor: differs from metadata.worker (diagnostic only)",
            data["diagnostics"],
        )

    def test_bare_blocks_from_existing_comments_are_accepted(self):
        comments = [
            comment(
                "coordinator",
                "2026-12-07T10:00:00Z",
                bare_block("dispatch", DISPATCH_FIELDS),
            ),
            comment(
                "worker-1",
                "2026-12-07T10:05:00Z",
                bare_block("result", result_fields()),
            ),
        ]
        rc, data = self.check_comments(dict(ISSUE), comments)
        self.assertEqual(0, rc)
        self.assertEqual([], data["blockers"])

    def test_verdict_requires_preceding_result(self):
        comments = [
            comment(
                "coordinator",
                "2026-12-07T10:00:00Z",
                block("dispatch", DISPATCH_FIELDS),
            ),
            comment(
                "reviewer-1",
                "2026-12-07T10:10:00Z",
                block("verdict", verdict_fields()),
            ),
        ]
        rc, data = self.check_comments(dict(ISSUE), comments)
        self.assertEqual(2, rc)
        self.assertIn("verdict.result: missing preceding result", data["blockers"])

    def test_revised_verdict_binds_original_and_revision_sha(self):
        rc, data = self.run_check(
            result_fields("41b0ac7"),
            verdict_fields(
                revision_sha="4fbe01b",
                revision_basis=(
                    "python3 -m unittest scripts/tests/handoff_check_cases.py | rc=0"
                ),
            ),
        )
        self.assertEqual(0, rc)
        self.assertEqual(0, data["rc"])

    def test_revision_sha_requires_basis(self):
        rc, data = self.run_check(
            result_fields("41b0ac7"),
            verdict_fields(revision_sha="4fbe01b"),
        )
        self.assertEqual(2, rc)
        self.assertIn("verdict.revision_basis: missing", data["blockers"])

    def test_revision_basis_requires_sha(self):
        rc, data = self.run_check(
            result_fields("41b0ac7"),
            verdict_fields(revision_basis="tests | rc=0"),
        )
        self.assertEqual(2, rc)
        self.assertIn("verdict.revision_sha: missing", data["blockers"])

    def test_revision_requires_result_sha(self):
        rc, data = self.run_check(
            result_fields(),
            verdict_fields(
                revision_sha="4fbe01b",
                revision_basis="tests | rc=0",
            ),
        )
        self.assertEqual(2, rc)
        self.assertIn("result.sha: missing for revision", data["blockers"])

    def test_revision_sha_must_be_git_like(self):
        rc, data = self.run_check(
            result_fields("41b0ac7"),
            verdict_fields(
                revision_sha="not-a-sha",
                revision_basis="tests | rc=0",
            ),
        )
        self.assertEqual(3, rc)
        self.assertIn("verdict.revision_sha: invalid", data["violations"])

    def test_revision_sha_cannot_match_result_sha(self):
        rc, data = self.run_check(
            result_fields("41b0ac7"),
            verdict_fields(
                revision_sha="41b0ac7",
                revision_basis="tests | rc=0",
            ),
        )
        self.assertEqual(3, rc)
        self.assertIn("verdict.revision_sha: same as result", data["violations"])

    def test_abbreviated_result_sha_matches_full_revision_sha(self):
        rc, data = self.run_check(
            result_fields("41b0ac7"),
            verdict_fields(
                revision_sha="41b0ac7deadbeef",
                revision_basis="tests | rc=0",
            ),
        )
        self.assertEqual(3, rc)
        self.assertIn("verdict.revision_sha: same as result", data["violations"])

    def test_revision_basis_needs_command_evidence(self):
        rc, data = self.run_check(
            result_fields("41b0ac7"),
            verdict_fields(
                revision_sha="4fbe01b",
                revision_basis="reviewed the change",
            ),
        )
        self.assertEqual(2, rc)
        self.assertIn("verdict.revision_basis: evidence missing", data["blockers"])

    def test_verdict_must_follow_result(self):
        rc, data = self.run_check(
            result_fields("41b0ac7"),
            verdict_fields(
                revision_sha="4fbe01b",
                revision_basis="tests | rc=0",
            ),
            issue=ISSUE,
        )
        self.assertEqual(0, rc)

        issue = dict(ISSUE)
        comments = standard_comments(result_fields("41b0ac7"))
        comments[1] = comment(
            "worker-1",
            "2026-12-07T10:10:00Z",
            block("result", result_fields("41b0ac7")),
        )
        comments.append(
            comment(
                "reviewer-1",
                "2026-12-07T10:10:00Z",
                block(
                    "verdict",
                    verdict_fields(
                        revision_sha="4fbe01b",
                        revision_basis="tests | rc=0",
                    ),
                ),
            )
        )
        rc, data = self.check_comments(issue, comments)
        self.assertEqual(2, rc)
        self.assertIn("verdict.created_at: not after result", data["blockers"])

    def test_self_review_is_allowed(self):
        rc, data = self.run_check(result_fields(), verdict_fields())
        self.assertEqual(0, rc)
        self.assertEqual([], data["warnings"])

    def test_nonpass_verdict_is_advisory(self):
        rc, data = self.run_check(result_fields(), verdict_fields(verdict="FAIL"))
        self.assertEqual(0, rc)
        self.assertIn("verdict.verdict: FAIL (advisory)", data["diagnostics"])

    def test_missing_issue_is_internal_error(self):
        def fake_bd(*args):
            if args == ("show", "ao-r1", "--json"):
                return json.dumps([])
            raise AssertionError("unexpected bd call: %r" % (args,))

        output = io.StringIO()
        with mock.patch.object(handoff_check, "bd", side_effect=fake_bd), \
                mock.patch.object(
                    sys, "argv", ["handoff_check.py", "ao-r1", "--json"]
                ), \
                redirect_stdout(output):
            rc = handoff_check.main()
        self.assertEqual(1, rc)

    def test_usage_error_is_internal_input_error(self):
        with mock.patch.object(sys, "argv", ["handoff_check.py"]):
            rc = handoff_check.main()
        self.assertEqual(1, rc)


if __name__ == "__main__":
    unittest.main()
