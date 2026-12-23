#!/bin/sh
# Agent Ops maintenance: recompute native dependencies only.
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

{
  printf '%s\n' "--- $(date -u '+%Y-%m-%dT%H:%M:%SZ') recompute_rc=$recompute_rc ---"
  printf '%s\n' "$recompute_out" | tail -2
} >> "$LOG" 2>&1

if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 524288 ]; then
  mv "$LOG" "$LOG.1"
fi

exit "$recompute_rc"
