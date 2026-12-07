#!/bin/sh
# Refresh a lease only while the issue still belongs to this session.
set -eu

script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)

usage() {
    cat <<'EOF'
Usage: agentops_heartbeat.sh <issue-id>

Refresh the issue lease only when its assignee equals AGENTOPS_ACTOR.
If the issue has no assignee, belongs to another actor, or changes owner
before the heartbeat, the command stops with a non-zero exit status.
Ownership mismatch exits 75. This is an optional safety aid, not a gate:
claims and heartbeats remain fresh for one hour; invoke this command around
long-running steps so maintenance can distinguish active work from an idle
claim.
EOF
}

case "${1:-}" in
    -h|--help|help)
        usage
        exit 0 ;;
esac

if [ "$#" -ne 1 ]; then
    usage >&2
    exit 2
fi

issue_id=$1
case "$issue_id" in
    ''|*[!a-zA-Z0-9._-]*)
        echo "Agent Ops heartbeat: invalid issue ID: $issue_id" >&2
        exit 2 ;;
esac

actor=${AGENTOPS_ACTOR:-}
case "$actor" in
    ''|*[!a-zA-Z0-9._-]*)
        echo "Agent Ops heartbeat: set AGENTOPS_ACTOR to the current session ID" >&2
        exit 2 ;;
esac

if ! issue_json=$("$script_dir/agentops_bd.sh" --readonly show "$issue_id" --json); then
    echo "Agent Ops heartbeat: could not read $issue_id; lease unchanged" >&2
    exit 1
fi

if ! assignee=$(
    printf '%s\n' "$issue_json" |
        python3 -c '
import json
import sys

data = json.load(sys.stdin)
if isinstance(data, list):
    data = data[0] if data else {}
assignee = data.get("assignee") or ""
print(assignee)
'
); then
    echo "Agent Ops heartbeat: malformed issue data for $issue_id; lease unchanged" >&2
    exit 69
fi

if [ -z "$assignee" ]; then
    echo "Agent Ops heartbeat: $issue_id has no assignee; stop instead of polling" >&2
    exit 75
fi

if [ "$assignee" != "$actor" ]; then
    echo "Agent Ops heartbeat: $issue_id belongs to $assignee, not $actor; stop instead of polling" >&2
    exit 75
fi

# The server-side heartbeat remains atomic, so an ownership change between the
# read above and this write cannot extend someone else's lease.
if "$script_dir/agentops_bd.sh" heartbeat "$issue_id"; then
    :
else
    rc=$?
    exit "$rc"
fi

# Native bd heartbeat does not advance updated_at or metadata. Record an
# explicit freshness signal so maintenance can distinguish heartbeat from an
# unrelated comment or edit.
heartbeat_at=${AGENTOPS_NOW:-$(date -u '+%Y-%m-%dT%H:%M:%SZ')}
if ! "$script_dir/agentops_bd.sh" update "$issue_id" \
    --set-metadata "last_heartbeat_at=$heartbeat_at"; then
    echo "Agent Ops heartbeat: lease refreshed but last_heartbeat_at update failed" >&2
    exit 1
fi
