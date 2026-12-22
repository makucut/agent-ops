#!/usr/bin/env python3
"""Close an Agent Ops issue with a visible audit trail.

The owner or a human decides whether a task should close. Any write-capable
actor may execute that decision. The handoff checker is diagnostic, so
identity mismatches and checker failures never prevent closure.

Usage:
    python3 scripts/handoff_close.py <issue-id> --notes "evidence and conclusion"

Exit codes:
    0 closed
    2 bad arguments, missing actor, or unreadable issue
    4 close failed
"""

import argparse
import json
import os
import subprocess
import sys

import agentops_route_vault as route_vault

for _path in ("/opt/homebrew/bin", "/usr/local/bin"):
    if _path not in os.environ.get("PATH", "").split(":"):
        os.environ["PATH"] = _path + ":" + os.environ.get("PATH", "")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(SCRIPT_DIR)
CHECKER = os.path.join(SCRIPT_DIR, "handoff_check.py")
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")


def run(cmd, input_text=None):
    return subprocess.run(
        cmd,
        cwd=ROOT,
        input=input_text,
        capture_output=True,
        text=True,
    )


def bd_json(issue):
    process = run([BD, "show", issue, "--json"])
    if process.returncode != 0:
        return None, process
    try:
        data = json.loads(process.stdout)
    except json.JSONDecodeError:
        return None, process
    if isinstance(data, list):
        data = data[0] if data else None
    return data, process


def actor_from_env():
    actor = (
        os.environ.get("AGENTOPS_ACTOR")
        or os.environ.get("BEADS_ACTOR")
        or ""
    ).strip()
    if not actor:
        print("actor: missing AGENTOPS_ACTOR", file=sys.stderr)
        return ""
    return actor


def identity_warnings(issue, actor):
    metadata = issue.get("metadata") or {}
    owner = str(metadata.get("owner") or "").strip()
    owner_actor = str(metadata.get("owner_actor") or "").strip()
    warnings = []

    if not owner:
        warnings.append("metadata.owner missing; closure remains allowed")
    if owner_actor and actor != owner_actor:
        warnings.append(
            "metadata.owner_actor is %s, not %s; closure remains allowed"
            % (owner_actor, actor)
        )
    return owner or "unknown", owner_actor, warnings


def checker_summary(issue):
    if not os.path.isfile(CHECKER):
        return "unavailable", ["handoff-check unavailable; closing without diagnostics"]

    process = run([sys.executable, CHECKER, issue])
    output = (process.stdout + process.stderr).strip()
    if process.returncode == 0:
        return "rc=0", []

    messages = ["handoff-check rc=%d; closing anyway" % process.returncode]
    if output:
        messages.append(output)
    return "rc=%d" % process.returncode, messages


def close_comment(issue, actor, owner, worker, notes, checker):
    reason = " ".join(notes.split())
    body = "\n".join([
        "```handoff close",
        "task: %s" % issue,
        "close-actuator: %s" % actor,
        "owner: %s" % (owner or "unknown"),
        "worker: %s" % (worker or "unknown"),
        "checker: %s" % checker,
        "why: %s" % reason,
        "```",
        "",
    ])
    return run([BD, "--actor", actor, "comment", issue, "--stdin"], input_text=body)


def force_close(issue, actor, notes, **_ignored):
    """Close an issue and return a process-style exit code.

    Extra keyword arguments are accepted for compatibility with older internal
    callers. Closing is deliberately not gated on owner, assignee, or checker
    identity.
    """
    data, process = bd_json(issue)
    if not data:
        sys.stderr.write(
            (process.stderr or process.stdout or "bd show returned no issue")[:500]
        )
        print("bd: error", file=sys.stderr)
        return 2

    owner, _owner_actor, warnings = identity_warnings(data, actor)
    checker, checker_messages = checker_summary(issue)
    for message in warnings + checker_messages:
        print("warning: %s" % message, file=sys.stderr)

    metadata = data.get("metadata") or {}
    worker = str(metadata.get("worker") or "").strip()
    reason = " ".join(notes.split())

    comment = close_comment(issue, actor, owner, worker, reason, checker)
    if comment.returncode != 0:
        print(
            "close comment failed; task remains open: %s"
            % ((comment.stderr or comment.stdout).strip()[:500]),
            file=sys.stderr,
        )
        return 4

    closed = run([
        BD,
        "--actor",
        actor,
        "close",
        issue,
        "--reason",
        reason,
        "--force",
    ])
    if closed.returncode == 0:
        try:
            route_vault.revoke_task(issue, actor)
        except route_vault.VaultError as exc:
            print("warning: route revoke failed: %s" % exc, file=sys.stderr)
        revoke_metadata = run([
            BD,
            "--actor",
            actor,
            "update",
            issue,
            "--set-metadata",
            "channel_state=closed",
            "--set-metadata",
            "route_revoked=yes",
            "--force",
        ])
        if revoke_metadata.returncode != 0:
            print("warning: close route metadata update failed", file=sys.stderr)
        print(closed.stdout.strip() or ("closed %s" % issue))
        return 0

    first_error = closed.stderr or closed.stdout
    fallback = run([
        BD,
        "--actor",
        actor,
        "update",
        issue,
        "--status",
        "closed",
        "--force",
    ])
    if fallback.returncode == 0:
        try:
            route_vault.revoke_task(issue, actor)
        except route_vault.VaultError as exc:
            print("warning: route revoke failed: %s" % exc, file=sys.stderr)
        print("warning: bd close failed; closed through bd update", file=sys.stderr)
        print(fallback.stdout.strip() or ("closed %s" % issue))
        return 0

    sys.stderr.write(first_error)
    sys.stderr.write(fallback.stderr or fallback.stdout)
    return 4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("issue")
    parser.add_argument("--notes", required=True, help="evidence and conclusion")
    args = parser.parse_args()

    if not args.notes.strip():
        print("notes: missing", file=sys.stderr)
        return 2

    actor = actor_from_env()
    if not actor:
        return 2
    return force_close(args.issue, actor, args.notes)


if __name__ == "__main__":
    sys.exit(main())
