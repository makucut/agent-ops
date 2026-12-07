#!/usr/bin/env python3
"""Inspect handoff comments and report useful diagnostics.

This command is not a closure gate. Owner and human decisions take precedence.

Usage:
    python3 scripts/handoff_check.py <issue-id> [--json]

Exit codes:
    0  no blocking diagnostic
    1  result is not ok, or an explicit verdict is not PASS
    2  required handoff structure is missing
    3  a machine-checkable contradiction was found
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
ROOT = os.path.dirname(SCRIPT_DIR)
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")

BLOCK_RE = re.compile(
    r"```handoff[ \t]+(dispatch|result|release|verdict)[ \t]*\n(.*?)```",
    re.S,
)
BARE_RE = re.compile(
    r"^[ \t]*handoff[ \t]+(dispatch|result|release|verdict)[ \t]*$",
    re.M,
)
RC_RE = re.compile(r"\brc=(\d+)\b")
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")

REQUIRED = {
    "dispatch": ("task", "owner", "worker", "coordinator", "allow", "accept"),
    "result": ("task", "actor", "status", "files", "cmd", "notes"),
    "release": ("task", "worker", "status", "reason"),
    "verdict": ("task", "verdict", "reviewer", "basis"),
}


def bd(*args):
    process = subprocess.run(
        [BD, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise RuntimeError(
            "bd %s failed: %s"
            % (" ".join(args), (process.stderr or process.stdout)[:300])
        )
    return process.stdout


def parse_block(text):
    fields = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            fields.setdefault("_invalid", []).append(line)
            continue
        key, value = line.split(":", 1)
        fields.setdefault(key.strip().lower(), []).append(value.strip())
    return fields


def one(fields, key):
    values = fields.get(key) or []
    return values[-1] if values else ""


def collect(comments):
    """Use the latest block of each type and remember malformed block headers."""
    result = {}
    for comment in comments:
        text = comment.get("text") or ""
        for kind, body in BLOCK_RE.findall(text):
            result[kind] = {
                "fields": parse_block(body),
                "author": comment.get("author") or "",
                "at": comment.get("created_at") or "",
            }
        for kind in BARE_RE.findall(text):
            result.setdefault("_malformed", {})[kind] = comment.get("created_at") or ""
    return result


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


def require_fields(kind, block, output):
    for field in REQUIRED[kind]:
        if not block["fields"].get(field):
            output.append("%s.%s: missing" % (kind, field))


def check(issue_id):
    issue = json.loads(bd("show", issue_id, "--json"))
    if isinstance(issue, list):
        issue = issue[0] if issue else {}
    comments = json.loads(bd("comments", issue_id, "--json") or "[]")
    labels = [str(label).lower() for label in (issue.get("labels") or [])]

    format_diagnostics = []
    warnings = []
    violations = []
    blockers = []
    blocks = collect(comments)

    assignee = str(issue.get("assignee") or "").strip()
    if not assignee:
        warnings.append("assignee: missing (diagnostic only)")

    # Review labels are retained for compatibility. Review is advisory only.
    review_required = "review:required" in labels

    malformed = blocks.get("_malformed") or {}
    for kind, timestamp in malformed.items():
        current = blocks.get(kind)
        if not current or (timestamp and timestamp > (current.get("at") or "")):
            format_diagnostics.append("%s.block: malformed" % kind)

    dispatch = blocks.get("dispatch")
    if not dispatch:
        format_diagnostics.append(
            "dispatch: malformed" if "dispatch" in malformed else "dispatch: missing"
        )
        allows = []
    else:
        require_fields("dispatch", dispatch, format_diagnostics)
        task = one(dispatch["fields"], "task")
        if task and norm(task) != norm(issue_id):
            violations.append("dispatch.task: mismatch")
        allows = [item for item in one(dispatch["fields"], "allow").split(",") if item.strip()]

    release = blocks.get("release")
    if release:
        require_fields("release", release, format_diagnostics)
        task = one(release["fields"], "task")
        if task and norm(task) != norm(issue_id):
            violations.append("release.task: mismatch")

    result = blocks.get("result")
    if not result:
        format_diagnostics.append(
            "result: malformed" if "result" in malformed else "result: missing"
        )
    else:
        require_fields("result", result, format_diagnostics)
        fields = result["fields"]
        task = one(fields, "task")
        if task and norm(task) != norm(issue_id):
            violations.append("result.task: mismatch")

        result_sha = one(fields, "sha")
        if result_sha and not valid_sha(result_sha):
            violations.append("result.sha: invalid")

        commands = fields.get("cmd") or []
        for index, command in enumerate(commands):
            if not RC_RE.search(command):
                format_diagnostics.append("result.cmd[%d].rc: missing" % index)

        files = [
            item.strip()
            for item in one(fields, "files").replace(";", ",").split(",")
            if item.strip()
        ]
        for item in files:
            path = re.sub(r"\s*\([+~-]\)\s*$", "", item)
            if allows and not in_allow(path, allows):
                warnings.append("result.files: outside allow hint: %s" % path)

        status = one(fields, "status").lower()
        if status and status != "ok":
            blockers.append("result.status: %s" % status)

    verdict = blocks.get("verdict")
    if verdict:
        require_fields("verdict", verdict, format_diagnostics)
        fields = verdict["fields"]
        task = one(fields, "task")
        if task and norm(task) != norm(issue_id):
            violations.append("verdict.task: mismatch")

        if result and verdict.get("at") and result.get("at"):
            if verdict["at"] <= result["at"]:
                violations.append("verdict.created_at: not after result")

        verdict_value = one(fields, "verdict").upper()
        if verdict_value and verdict_value != "PASS":
            blockers.append("verdict.verdict: %s" % (verdict_value or "?"))

        revision_present = any(
            key in fields for key in ("revision_sha", "revision_basis")
        )
        if revision_present:
            revision_sha = one(fields, "revision_sha")
            revision_basis = one(fields, "revision_basis")
            result_sha = one(result["fields"], "sha") if result else ""

            if not revision_sha:
                format_diagnostics.append("verdict.revision_sha: missing")
            if not revision_basis:
                format_diagnostics.append("verdict.revision_basis: missing")
            if not result_sha:
                format_diagnostics.append("result.sha: missing for revision")
            if revision_sha and not valid_sha(revision_sha):
                violations.append("verdict.revision_sha: invalid")
            if result_sha and revision_sha and same_sha(result_sha, revision_sha):
                violations.append("verdict.revision_sha: same as result")
            if revision_basis and not RC_RE.search(revision_basis):
                format_diagnostics.append("verdict.revision_basis: evidence missing")

    return (
        format_diagnostics,
        warnings,
        violations,
        blockers,
        review_required,
    )


def main():
    if len(sys.argv) < 2:
        print("usage: handoff_check.py <issue-id> [--json]", file=sys.stderr)
        return 2
    issue_id = sys.argv[1]
    as_json = "--json" in sys.argv[2:]

    try:
        format_diagnostics, warnings, violations, blockers, review_required = check(
            issue_id
        )
    except Exception as exc:
        print("bd: error %s" % str(exc)[:200], file=sys.stderr)
        return 2

    if violations:
        rc = 3
    elif format_diagnostics:
        rc = 2
    elif blockers:
        rc = 1
    else:
        rc = 0

    if as_json:
        print(
            json.dumps(
                {
                    "task": issue_id,
                    "rc": rc,
                    "review_required": review_required,
                    "format": format_diagnostics,
                    "warnings": warnings,
                    "violations": violations,
                    "blockers": blockers,
                },
                ensure_ascii=False,
            )
        )
    else:
        for diagnostic in violations + format_diagnostics + blockers + warnings:
            print(diagnostic)
        print("rc=%d" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
