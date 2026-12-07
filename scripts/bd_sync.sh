#!/bin/sh
# Synchronize the authority database with its configured Dolt replica.
# launchd runs this every 10 minutes; it can also be run manually.
#
# bd sync checks Dolt's conflict table directly, retries bounded push races,
# and recomputes blocked state after synchronization.
#
# Exit codes:
#   0 success or no work
#   1 transport, authentication, or storage error
#   2 merge conflict; stopped before push
#   3 retry budget exhausted; the next run may succeed
#   4 stuck working set; operator action required
set -u
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")/.." || exit 1
BD=./scripts/agentops_bd.sh
"$BD" --authority role >/dev/null || exit $?
LOG="$HOME/Library/Logs/agentops-bd-sync.log"

OUT=$(AGENTOPS_ACTOR=agentops-bd-sync "$BD" --authority sync 2>&1)
RC=$?

{
  echo "--- $(date -u '+%Y-%m-%dT%H:%M:%SZ') rc=$RC ---"
  echo "$OUT"
} >> "$LOG" 2>&1

# Rotate the log at 512 KB.
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 524288 ]; then
  mv "$LOG" "$LOG.1"
fi

exit "$RC"
