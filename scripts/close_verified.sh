#!/bin/sh
# Daily-only administrative close for issues with a current RESULT + PASS.
set -eu

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")/.." || exit 1

"$PWD/scripts/agentops_bd.sh" --authority role >/dev/null || exit $?
export AGENTOPS_ACTOR="${AGENTOPS_ACTOR:-agentops-daily-close}"
exec python3 scripts/close_verified.py "$@"
