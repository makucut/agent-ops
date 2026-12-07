#!/usr/bin/env python3
"""Close only issues with a current RESULT followed by a PASS verdict.

This is the once-a-day maintenance action. It deliberately does not dispatch,
reopen, reclaim, or judge work quality. A PASS may be self-authored; the
handoff rules treat review as optional.
"""

import argparse
import json
import os
import re
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")
BLOCK_RE = re.compile(
    r"```handoff[ \t]+(dispatch|result|verdict|release)[ \t]*\n(.*?)```",
    re.S,
)


def run(cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)


def parse_fields(body):
    fields = {}
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip().lower()] = value.strip()
    return fields


def events(comments):
    out = []
    for seq, comment in enumerate(comments):
        text = comment.get("text") or ""
        for kind, body in BLOCK_RE.findall(text):
            out.append({
                "kind": kind,
                "fields": parse_fields(body),
                "author": comment.get("author") or "",
                "at": comment.get("created_at") or "",
                "seq": seq,
            })
    out.sort(key=lambda item: (item["at"], item["seq"]))
    return out


def candidate(issue_id, comments):
    latest_result = None
    for event in events(comments):
        if (event["kind"] == "result"
                and event["fields"].get("task", "").strip() == issue_id):
            latest_result = event
    if not latest_result:
        return None
    if (latest_result["fields"].get("status") or "").lower() != "ok":
        return None

    result_key = (latest_result["at"], latest_result["seq"])
    latest_verdict = None
    for event in events(comments):
        if event["kind"] != "verdict":
            continue
        if event["fields"].get("task", "").strip() != issue_id:
            continue
        if (event["at"], event["seq"]) <= result_key:
            continue
        latest_verdict = event
    if not latest_verdict:
        return None
    if (latest_verdict["fields"].get("verdict") or "").upper() != "PASS":
        return None
    return latest_result, latest_verdict


def load_issues():
    p = run([BD, "list", "--all", "--json", "--limit", "0"])
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "bd list failed").strip())
    data = json.loads(p.stdout)
    return data if isinstance(data, list) else []


def load_comments(issue_id):
    p = run([BD, "comments", issue_id, "--json"])
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "bd comments failed").strip())
    data = json.loads(p.stdout or "[]")
    return data if isinstance(data, list) else []


def metadata_of(issue):
    metadata = issue.get("metadata") or {}
    if isinstance(metadata, dict):
        return metadata
    if isinstance(metadata, str):
        try:
            parsed = json.loads(metadata)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def actor_from_env():
    actor = (os.environ.get("AGENTOPS_ACTOR") or os.environ.get("BEADS_ACTOR") or "").strip()
    return actor


def close_candidate(issue_id, result, verdict, actor, dry_run):
    notes = (
        "daily-verified-close: result=%s, PASS=%s; "
        "latest result is ok and the PASS follows it"
        % (result["at"] or "unknown", verdict["at"] or "unknown")
    )
    if dry_run:
        print("%s\t%s" % (issue_id, notes))
        return 0

    try:
        from handoff_close import force_close
    except ImportError as exc:
        print("handoff_close import failed: %s" % exc, file=sys.stderr)
        return 1

    return force_close(issue_id, actor, notes)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    actor = actor_from_env()
    if not args.dry_run and not actor:
        print("actor: missing AGENTOPS_ACTOR", file=sys.stderr)
        return 2

    try:
        issues = load_issues()
    except (RuntimeError, json.JSONDecodeError) as exc:
        print("daily close: %s" % exc, file=sys.stderr)
        return 2

    total = 0
    failed = 0
    for issue in issues:
        if issue.get("status") == "closed":
            continue
        if str(metadata_of(issue).get("kind") or "").strip().lower() == "private":
            continue
        issue_id = issue.get("id") or ""
        if not issue_id:
            continue
        try:
            comments = load_comments(issue_id)
        except (RuntimeError, json.JSONDecodeError) as exc:
            print("%s: skipped (%s)" % (issue_id, exc), file=sys.stderr)
            failed += 1
            continue
        found = candidate(issue_id, comments)
        if not found:
            continue
        total += 1
        result, verdict = found
        rc = close_candidate(issue_id, result, verdict, actor, args.dry_run)
        if rc != 0:
            failed += 1

    print("daily-verified-close: candidates=%d failed=%d%s" % (
        total,
        failed,
        " dry-run" if args.dry_run else "",
    ))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
