#!/bin/sh
# Agent Ops maintenance: recompute blockers and age out in_progress work.
# It never releases a claim or moves work back to ready. Logs are UTC.
set -u

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")/.." || exit 1

BD=./scripts/agentops_bd.sh
"$BD" --authority role >/dev/null || exit $?
export AGENTOPS_ACTOR=agentops-bd-maintenance

LOG="$HOME/Library/Logs/agentops-bd-maintenance.log"
mkdir -p "$(dirname "$LOG")"

recompute_out=$("$BD" --authority recompute-blocked 2>&1)
recompute_rc=$?

list_out=$("$BD" --authority list --status in_progress --json --limit 0 2>&1)
list_rc=$?

{
  printf '%s\n' "--- $(date -u '+%Y-%m-%dT%H:%M:%SZ') recompute_rc=$recompute_rc list_rc=$list_rc ---"
  printf '%s\n' "$recompute_out" | tail -2
} >> "$LOG" 2>&1

scan_rc=0
blocked_count=0

if [ "$list_rc" -eq 0 ]; then
  issue_ids=$(
    printf '%s\n' "$list_out" |
      python3 -c '
import json
import sys

try:
    rows = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
if not isinstance(rows, list):
    raise SystemExit(1)
for row in rows:
    issue_id = row.get("id") if isinstance(row, dict) else ""
    if issue_id:
        print(issue_id)
'
  )
  ids_rc=$?
  [ "$ids_rc" -eq 0 ] || scan_rc=1

  if [ "$ids_rc" -eq 0 ]; then
    while IFS= read -r issue_id; do
      [ -n "$issue_id" ] || continue

      issue_json=$("$BD" --authority show "$issue_id" --json 2>&1)
      show_rc=$?
      comments_json=$("$BD" --authority comments "$issue_id" --json 2>&1)
      comments_rc=$?
      if [ "$show_rc" -ne 0 ] || [ "$comments_rc" -ne 0 ]; then
        scan_rc=1
        printf '%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ') skip $issue_id show_rc=$show_rc comments_rc=$comments_rc" >> "$LOG"
        continue
      fi

      decision=$(
        python3 - "$issue_id" "$issue_json" "$comments_json" <<'PY'
import json
import os
import re
import sys
from datetime import datetime, timezone

issue_id, issue_raw, comments_raw = sys.argv[1:4]
now_raw = os.environ.get("AGENTOPS_NOW", "").strip()


def parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


if now_raw:
    now = parse_time(now_raw)
    if now is None:
        raise SystemExit("invalid AGENTOPS_NOW")
else:
    now = datetime.now(timezone.utc)

try:
    issue = json.loads(issue_raw)
except Exception:
    raise SystemExit("invalid issue JSON")
if isinstance(issue, list):
    issue = issue[0] if issue else {}
if not isinstance(issue, dict):
    raise SystemExit("invalid issue JSON")

try:
    comments = json.loads(comments_raw or "[]")
except Exception:
    raise SystemExit("invalid comments JSON")
if not isinstance(comments, list):
    raise SystemExit("invalid comments JSON")

if issue.get("status") != "in_progress":
    print("keep|not in_progress")
    raise SystemExit(0)

metadata = issue.get("metadata") or {}
if isinstance(metadata, str):
    try:
        metadata = json.loads(metadata)
    except Exception:
        metadata = {}
if not isinstance(metadata, dict):
    metadata = {}

if str(metadata.get("kind") or "").strip().lower() == "private":
    print("keep|private task is owner-controlled")
    raise SystemExit(0)
if str(metadata.get("communication_only") or "").strip().lower() in ("1", "true"):
    print("keep|communication-only thread is exempt from stale-claim blocking")
    raise SystemExit(0)

start = parse_time(metadata.get("work_started_at"))
warning = ""
if start is None:
    start = parse_time(issue.get("updated_at"))
    warning = "work_started_at missing; using updated_at as claim fallback; "
if start is None:
    print("keep|no usable activity timestamp")
    raise SystemExit(0)

signals = [start]
heartbeat = parse_time(metadata.get("last_heartbeat_at"))
if heartbeat is not None:
    signals.append(heartbeat)

block_re = re.compile(
    r"```handoff[ \t]+(result|release)[ \t]*\n(.*?)```",
    re.S,
)
lifecycle_events = []
for comment in comments:
    text = comment.get("text") or ""
    author = str(comment.get("author") or "").strip()
    at = parse_time(comment.get("created_at"))
    for kind, body in block_re.findall(text):
        if author != str(issue.get("assignee") or "").strip():
            continue
        fields = {}
        for line in body.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            key, value = line.split(":", 1)
            fields[key.strip().lower()] = value.strip()
        if fields.get("task", "").strip() != issue_id:
            continue
        if kind == "result" and fields.get("status", "").lower() != "ok":
            continue
        if kind == "release" and not (fields.get("reason") or fields.get("status")):
            continue
        if at is not None and at >= start:
            lifecycle_events.append((at, kind))

if lifecycle_events:
    latest_at, latest_kind = max(lifecycle_events, key=lambda item: item[0])
    print("keep|%s activity at %s" % (latest_kind, latest_at.isoformat().replace("+00:00", "Z")))
    raise SystemExit(0)

latest = max(signals)
age = (now - latest).total_seconds()
if age <= 3600:
    print("keep|last claim/heartbeat %ss ago" % int(age))
    raise SystemExit(0)

oldest = latest.isoformat().replace("+00:00", "Z")
print("block|%sno result/release after %s; idle %ss" % (warning, oldest, int(age)))
PY
      )
      decision_rc=$?
      if [ "$decision_rc" -ne 0 ]; then
        scan_rc=1
        printf '%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ') skip $issue_id decision_rc=$decision_rc" >> "$LOG"
        continue
      fi

      case "$decision" in
        block\|*)
          reason=${decision#block|}
          comment_body=$(printf '%s\n' \
            '```handoff maintenance' \
            "task: $issue_id" \
            'action: blocked' \
            "reason: $reason" \
            '```')
          if ! printf '%s\n' "$comment_body" | "$BD" --authority comment "$issue_id" --stdin >/dev/null 2>&1; then
            scan_rc=1
            printf '%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ') skip $issue_id comment_failed=1" >> "$LOG"
            continue
          fi
          if ! "$BD" --authority update "$issue_id" --status blocked --force >/dev/null 2>&1; then
            scan_rc=1
            printf '%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ') skip $issue_id block_failed=1" >> "$LOG"
            continue
          fi
          blocked_count=$((blocked_count + 1))
          printf '%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ') blocked $issue_id: $reason" >> "$LOG"
          ;;
      esac
    done <<EOF
$issue_ids
EOF
  fi
else
  scan_rc=1
  printf '%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ') list_failed rc=$list_rc" >> "$LOG"
fi

printf '%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ') summary blocked=$blocked_count scan_rc=$scan_rc" >> "$LOG"

if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 524288 ]; then
  mv "$LOG" "$LOG.1"
fi

[ "$recompute_rc" -eq 0 ] || exit "$recompute_rc"
[ "$scan_rc" -eq 0 ] || exit 1
exit 0
