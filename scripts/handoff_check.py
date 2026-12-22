#!/usr/bin/env python3
"""Inspect handoff comments and report protocol diagnostics.

This checker is advisory. The owner or human still decides whether to close.

Usage:
    python3 scripts/handoff_check.py <issue-id> [--json]

Exit codes:
    0  no blockers; diagnostics and warnings may be present
    1  internal error or missing/invalid task input
    2  actionable blocker (task mismatch, missing evidence, etc.)
    3  evidence contradiction that prevents reliable validation
"""

import json
import os
import re
import subprocess
import sys

for _path in ("/opt/homebrew/bin", "/usr/local/bin"):
    if _path not in os.environ.get("PATH", "").split(":"):
        os.environ["PATH"] = _path + ":" + os.environ.get("PATH", "")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(SCRIPT_DIR)
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")

HANDOFF_KINDS = ("dispatch", "result", "release", "verdict")
FENCED_HEADER_RE = re.compile(
    r"^[ \t]*(`{3,})[ \t]*handoff[ \t]+([A-Za-z]+)[ \t]*\r?$"
)
BARE_HEADER_RE = re.compile(
    r"^[ \t]*handoff[ \t]+([A-Za-z]+)[ \t]*\r?$"
)
ANY_HEADER_RE = re.compile(r"^[ \t]*(?:`{3,}|handoff[ \t]+[A-Za-z]+)[ \t]*\r?$")
RC_RE = re.compile(r"\brc=(\d+)\b")
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
RESULT_STATUSES = {"ok", "released", "the end"}


class CheckerInputError(Exception):
    """Raised when bd input cannot be used to validate a task."""


def bd(*args):
    process = subprocess.run(
        [BD, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise CheckerInputError(
            "bd %s failed: %s"
            % (" ".join(args), (process.stderr or process.stdout)[:300])
        )
    return process.stdout


def parse_fields(lines):
    fields = {}
    invalid = []
    for raw_line in lines:
        line = raw_line.strip()
        line = re.sub(r"^[-*][ \t]+", "", line)
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            invalid.append(line)
            continue
        key, value = line.split(":", 1)
        fields.setdefault(key.strip().lower(), []).append(value.strip())
    return fields, invalid


def collect(comments):
    """Collect the latest dispatch, result, release, and verdict block."""
    blocks = {}
    sequence = 0

    for comment in comments or []:
        lines = (comment.get("text") or "").splitlines()
        index = 0
        while index < len(lines):
            fenced = FENCED_HEADER_RE.match(lines[index])
            bare = BARE_HEADER_RE.match(lines[index])
            kind = None
            body_start = None
            body_end = None

            if fenced:
                fence = fenced.group(1)
                kind = fenced.group(2).lower()
                body_start = index + 1
                body_end = body_start
                while body_end < len(lines):
                    if re.match(
                        r"^[ \t]*`{%d,}[ \t]*\r?$" % len(fence), lines[body_end]
                    ):
                        break
                    body_end += 1
                if body_end >= len(lines):
                    # Keep the text instead of silently consuming an unclosed block.
                    body_end += 1
                index = body_end + 1
            elif bare:
                kind = bare.group(1).lower()
                body_start = index + 1
                body_end = body_start
                while body_end < len(lines):
                    if ANY_HEADER_RE.match(lines[body_end]):
                        break
                    body_end += 1
                index = body_end
            else:
                index += 1
                continue

            if kind not in HANDOFF_KINDS:
                continue

            fields, invalid = parse_fields(lines[body_start:body_end])
            sequence += 1
            blocks[kind] = {
                "fields": fields,
                "invalid": invalid,
                "author": comment.get("author") or "",
                "at": comment.get("created_at") or "",
                "sequence": sequence,
            }

    return blocks


def one(fields, key):
    values = fields.get(key) or []
    return values[-1] if values else ""


def norm(value):
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def valid_sha(value):
    return bool(SHA_RE.fullmatch((value or "").strip()))


def same_sha(left, right):
    left = (left or "").strip().lower()
    right = (right or "").strip().lower()
    if not left or not right:
        return False
    return left == right or left.startswith(right) or right.startswith(left)


def in_allow(path, allows):
    path = path.strip().lstrip("./")
    for allowed in allows:
        allowed = allowed.strip().lstrip("./")
        if not allowed:
            continue
        if allowed.endswith("/"):
            if path.startswith(allowed):
                return True
        elif path == allowed or path.startswith(allowed + "/"):
            return True
    return False


def missing_fields(kind, block, fields_to_check):
    return [
        "%s.%s: missing" % (kind, field)
        for field in fields_to_check
        if not block["fields"].get(field)
    ]


def check_block_format(kind, block, diagnostics):
    if block["invalid"]:
        diagnostics.append(
            "%s.block: %d unparsed line(s); retained as diagnostic"
            % (kind, len(block["invalid"]))
        )


def check(issue_id):
    issue_payload = json.loads(bd("show", issue_id, "--json") or "null")
    if isinstance(issue_payload, list):
        issue = issue_payload[0] if issue_payload else {}
    elif isinstance(issue_payload, dict):
        issue = issue_payload
    else:
        issue = {}

    if not isinstance(issue, dict) or not issue.get("id"):
        raise CheckerInputError("issue not found: %s" % issue_id)
    if norm(issue.get("id")) != norm(issue_id):
        raise CheckerInputError(
            "bd returned issue %s for request %s" % (issue.get("id"), issue_id)
        )

    comments_payload = json.loads(bd("comments", issue_id, "--json") or "[]")
    if not isinstance(comments_payload, list):
        raise CheckerInputError("comments response is not a list")

    diagnostics = []
    warnings = []
    violations = []
    blockers = []
    blocks = collect(comments_payload)

    assignee = str(issue.get("assignee") or "").strip()
    if not assignee:
        diagnostics.append("assignee: missing")

    dispatch = blocks.get("dispatch")
    allows = []
    if dispatch:
        check_block_format("dispatch", dispatch, diagnostics)
        diagnostics.extend(
            missing_fields(
                "dispatch",
                dispatch,
                ("owner", "worker", "coordinator", "allow", "accept"),
            )
        )
        task = one(dispatch["fields"], "task")
        if not task:
            blockers.append("dispatch.task: missing")
        elif norm(task) != norm(issue_id):
            blockers.append("dispatch.task: mismatch")
        allows = [
            item
            for item in one(dispatch["fields"], "allow").split(",")
            if item.strip()
        ]

    release = blocks.get("release")
    if release:
        check_block_format("release", release, diagnostics)
        diagnostics.extend(
            missing_fields("release", release, ("worker", "status", "reason"))
        )
        task = one(release["fields"], "task")
        if not task:
            blockers.append("release.task: missing")
        elif norm(task) != norm(issue_id):
            blockers.append("release.task: mismatch")

    result = blocks.get("result")
    if result:
        check_block_format("result", result, diagnostics)
        diagnostics.extend(
            missing_fields("result", result, ("actor", "files", "notes"))
        )
        fields = result["fields"]

        task = one(fields, "task")
        if not task:
            blockers.append("result.task: missing")
        elif norm(task) != norm(issue_id):
            blockers.append("result.task: mismatch")

        status = one(fields, "status").lower()
        if not status:
            blockers.append("result.status: missing")
        elif status not in RESULT_STATUSES:
            blockers.append("result.status: %s" % status)

        commands = fields.get("cmd") or []
        if not commands:
            blockers.append("result.cmd: missing")
        else:
            for index, command in enumerate(commands):
                if not RC_RE.search(command):
                    blockers.append("result.cmd[%d].rc: missing" % index)

        files = [
            item.strip()
            for item in one(fields, "files").replace(";", ",").split(",")
            if item.strip()
        ]
        for item in files:
            path = re.sub(r"\s*\([+~-]\)\s*$", "", item)
            if allows and not in_allow(path, allows):
                warnings.append("result.files: outside allow hint: %s" % path)

        result_actor = one(fields, "actor")
        worker_signature = str((issue.get("metadata") or {}).get("worker") or "").strip()
        if result_actor and worker_signature and norm(result_actor) != norm(worker_signature):
            diagnostics.append(
                "result.actor: differs from metadata.worker (diagnostic only)"
            )

        result_sha = one(fields, "sha")
        if result_sha and not valid_sha(result_sha):
            violations.append("result.sha: invalid")
    else:
        diagnostics.append("result: missing")

    verdict = blocks.get("verdict")
    if verdict:
        check_block_format("verdict", verdict, diagnostics)
        diagnostics.extend(
            missing_fields("verdict", verdict, ("task", "verdict", "reviewer", "basis"))
        )

        if not result:
            blockers.append("verdict.result: missing preceding result")
        else:
            task = one(verdict["fields"], "task")
            if not task:
                blockers.append("verdict.task: missing")
            elif norm(task) != norm(issue_id):
                blockers.append("verdict.task: mismatch")

            if verdict.get("at") and result.get("at") and verdict["at"] <= result["at"]:
                blockers.append("verdict.created_at: not after result")

        verdict_value = one(verdict["fields"], "verdict").upper()
        if verdict_value and verdict_value != "PASS":
            diagnostics.append("verdict.verdict: %s (advisory)" % verdict_value)

        revision_present = any(
            key in verdict["fields"] for key in ("revision_sha", "revision_basis")
        )
        if revision_present:
            revision_sha = one(verdict["fields"], "revision_sha")
            revision_basis = one(verdict["fields"], "revision_basis")
            result_sha = one(result["fields"], "sha") if result else ""

            if not revision_sha:
                blockers.append("verdict.revision_sha: missing")
            if not revision_basis:
                blockers.append("verdict.revision_basis: missing")
            if revision_sha and revision_basis:
                if not result_sha:
                    blockers.append("result.sha: missing for revision")
                if not valid_sha(revision_sha):
                    violations.append("verdict.revision_sha: invalid")
                elif result_sha and same_sha(result_sha, revision_sha):
                    violations.append("verdict.revision_sha: same as result")
                if not RC_RE.search(revision_basis):
                    blockers.append("verdict.revision_basis: evidence missing")

    return diagnostics, warnings, violations, blockers


def main():
    if len(sys.argv) < 2:
        print("usage: handoff_check.py <issue-id> [--json]", file=sys.stderr)
        return 1

    issue_id = sys.argv[1]
    as_json = "--json" in sys.argv[2:]
    try:
        diagnostics, warnings, violations, blockers = check(issue_id)
    except Exception as exc:
        print("handoff-check: internal error: %s" % str(exc)[:300], file=sys.stderr)
        return 1

    if blockers:
        rc = 2
    elif violations:
        rc = 3
    else:
        rc = 0

    if as_json:
        print(
            json.dumps(
                {
                    "task": issue_id,
                    "rc": rc,
                    "diagnostics": diagnostics,
                    "format": diagnostics,
                    "warnings": warnings,
                    "violations": violations,
                    "blockers": blockers,
                },
                ensure_ascii=False,
            )
        )
    else:
        for message in blockers + violations + diagnostics + warnings:
            print(message)
        print("rc=%d" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
