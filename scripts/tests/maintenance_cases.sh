#!/bin/sh
# Isolated maintenance checks. The wrapper is stubbed so no real beads DB is used.
set -u
cd "$(dirname "$0")/../.." || exit 2

PASS=0
FAIL=0
TMP=$(mktemp -d "${TMPDIR:-/tmp}/agentops-maintenance.XXXXXX") || exit 2
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

pass() {
  PASS=$((PASS + 1))
  printf '  ok   %s\n' "$1"
}

fail() {
  FAIL=$((FAIL + 1))
  printf '  FAIL %s\n' "$1"
  if [ -s "$TMP/run/output" ]; then
    sed 's/^/       /' "$TMP/run/output"
  fi
}

REPO="$TMP/repo"
HOME_DIR="$TMP/home"
DATA="$TMP/data"
CALLS="$TMP/calls"
mkdir -p "$REPO/scripts" "$HOME_DIR/Library/Logs" "$DATA" "$TMP/run"
cp scripts/bd_maintenance.sh "$REPO/scripts/bd_maintenance.sh"

cat >"$REPO/scripts/agentops_bd.sh" <<'STUB'
#!/bin/sh
set -u
[ "${1:-}" = --authority ] || exit 99
shift
case "${1:-}" in
  role)
    printf '%s\n' authority
    ;;
  recompute-blocked)
    printf '%s\n' "recompute ok"
    ;;
  list)
    printf '%s\n' "${FAKE_LIST_JSON:-[]}"
    ;;
  show)
    cat "$FAKE_DATA/$2.issue.json"
    ;;
  comments)
    cat "$FAKE_DATA/$2.comments.json"
    ;;
  comment)
    cat >"$FAKE_DATA/$2.close-comment"
    printf '%s\n' "comment $2" >>"$FAKE_CALLS"
    ;;
  update)
    shift
    printf '%s\n' "update $*" >>"$FAKE_CALLS"
    ;;
  *)
    printf 'unexpected wrapper args: %s\n' "$*" >&2
    exit 98
    ;;
esac
STUB
chmod +x "$REPO/scripts/agentops_bd.sh"

write_case() { # id issue-json comments-json
  printf '%s\n' "$2" >"$DATA/$1.issue.json"
  printf '%s\n' "$3" >"$DATA/$1.comments.json"
}

run_case() { # id now
  : >"$CALLS"
  rm -f "$DATA/$1.close-comment"
  HOME="$HOME_DIR" \
  TZ=Asia/Shanghai \
  AGENTOPS_NOW="$2" \
  FAKE_DATA="$DATA" \
  FAKE_CALLS="$CALLS" \
  FAKE_LIST_JSON="[{\"id\":\"$1\"}]" \
    sh "$REPO/scripts/bd_maintenance.sh" >"$TMP/run/output" 2>&1
}

echo "== maintenance age and activity signals =="

write_case ao-m1 \
  '{"id":"ao-m1","status":"in_progress","assignee":"worker-1","updated_at":"2026-12-07T11:55:00Z","metadata":{"work_started_at":"2026-12-07T10:00:00Z"}}' \
  '[]'
if run_case ao-m1 2026-12-07T12:00:00Z; then
  pass "expired claim maintenance exits 0"
else
  fail "expired claim maintenance exits nonzero"
fi
if grep -Fxq 'update ao-m1 --status blocked --force' "$CALLS"; then
  pass "over one hour without heartbeat/result/release becomes blocked"
else
  fail "expired claim was not force-blocked"
fi
if grep -q '^update ao-m1 ' "$CALLS" && ! grep -q -- '--assignee' "$CALLS"; then
  pass "blocking keeps the assignee untouched"
else
  fail "blocking changed or cleared the assignee"
fi
if grep -q 'task: ao-m1' "$DATA/ao-m1.close-comment" &&
   grep -q 'action: blocked' "$DATA/ao-m1.close-comment"; then
  pass "blocking writes an explanatory comment"
else
  fail "blocking comment is missing"
fi
if ! grep -qE '(^| )(reclaim|unclaim)( |$)' "$CALLS"; then
  pass "maintenance never reclaims or unclaims work"
else
  fail "maintenance still calls reclaim/unclaim"
fi

write_case ao-m1-empty \
  '{"id":"ao-m1-empty","status":"in_progress","assignee":"worker-1","updated_at":"2026-12-07T11:59:00Z","metadata":{"work_started_at":"2026-12-07T11:30:00Z"}}' \
  '[]'
run_case ao-m1-empty 2026-12-07T12:00:00Z
if [ ! -s "$CALLS" ]; then
  pass "claim younger than one hour remains in_progress"
else
  fail "fresh claim was modified"
fi

write_case ao-m1-boundary \
  '{"id":"ao-m1-boundary","status":"in_progress","assignee":"worker-1","updated_at":"2026-12-07T11:00:00Z","metadata":{"work_started_at":"2026-12-07T11:00:00Z"}}' \
  '[]'
run_case ao-m1-boundary 2026-12-07T12:00:00Z
if [ ! -s "$CALLS" ]; then
  pass "exactly one hour remains in_progress"
else
  fail "exact one-hour boundary was blocked"
fi

write_case ao-m2 \
  '{"id":"ao-m2","status":"in_progress","assignee":"worker-2","updated_at":"2026-12-07T09:05:00Z","metadata":{"work_started_at":"2026-12-07T08:00:00Z","last_heartbeat_at":"2026-12-07T11:30:00Z"}}' \
  '[]'
if run_case ao-m2 2026-12-07T12:00:00Z && [ ! -s "$CALLS" ]; then
  pass "fresh heartbeat prevents blocking and maintenance exits 0"
else
  fail "fresh heartbeat was ignored or maintenance exited nonzero"
fi

# shellcheck disable=SC2016
write_case ao-m3 \
  '{"id":"ao-m3","status":"in_progress","assignee":"worker-3","updated_at":"2026-12-07T11:55:00Z","metadata":{"work_started_at":"2026-12-07T09:00:00Z"}}' \
  '[{"text":"```handoff result\ntask: ao-m3\nactor: worker-3\nstatus: ok\nfiles: scripts/x.sh (+)\ncmd: true | rc=0\nnotes: done\n```","created_at":"2026-12-07T10:00:00Z","author":"worker-3"}]'
if run_case ao-m3 2026-12-07T12:00:00Z && [ ! -s "$CALLS" ]; then
  pass "valid result prevents blocking and maintenance exits 0"
else
  fail "valid result was ignored or maintenance exited nonzero"
fi

# shellcheck disable=SC2016
write_case ao-m4 \
  '{"id":"ao-m4","status":"in_progress","assignee":"worker-4","updated_at":"2026-12-07T09:05:00Z","metadata":{"work_started_at":"2026-12-07T09:00:00Z"}}' \
  '[{"text":"```handoff release\ntask: ao-m4\nactor: worker-4\nstatus: open\nreason: paused\n```","created_at":"2026-12-07T09:10:00Z","author":"worker-4"}]'
if run_case ao-m4 2026-12-07T12:00:00Z && [ ! -s "$CALLS" ]; then
  pass "release comment prevents blocking and maintenance exits 0"
else
  fail "release comment was ignored or maintenance exited nonzero"
fi

write_case ao-private \
  '{"id":"ao-private","status":"in_progress","assignee":"private-actor","updated_at":"2026-12-07T09:00:00Z","metadata":{"kind":"private","owner":"deepseek-flash/codex@this-machine","worker":"deepseek-flash/codex@this-machine","work_started_at":"2026-12-07T08:00:00Z"}}' \
  '[]'
if run_case ao-private 2026-12-07T12:00:00Z && [ ! -s "$CALLS" ]; then
  pass "private task remains owner-controlled even after its work window"
else
  fail "private task was changed by maintenance"
fi

write_case ao-communication \
  '{"id":"ao-communication","status":"in_progress","assignee":"worker-1","updated_at":"2026-12-07T09:00:00Z","metadata":{"communication_only":true,"work_started_at":"2026-12-07T08:00:00Z"}}' \
  '[]'
if run_case ao-communication 2026-12-07T12:00:00Z && [ ! -s "$CALLS" ]; then
  pass "communication-only thread remains exempt after lease expiry"
else
  fail "communication-only thread was stale-blocked"
fi

write_case ao-m5 \
  '{"id":"ao-m5","status":"in_progress","assignee":"legacy-worker","updated_at":"2026-12-07T09:00:00Z","metadata":{}}' \
  '[]'
run_case ao-m5 2026-12-07T12:00:00Z
if grep -Fxq 'update ao-m5 --status blocked --force' "$CALLS" &&
   grep -q 'work_started_at missing; using updated_at as claim fallback' \
     "$DATA/ao-m5.close-comment"; then
  pass "missing metadata falls back to updated_at with a warning"
else
  fail "missing metadata fallback was not warned and enforced"
fi

# Ordinary progress does not count as a lifecycle result.
write_case ao-ordinary \
  '{"id":"ao-ordinary","status":"in_progress","assignee":"worker-1","updated_at":"2026-12-07T09:00:00Z","metadata":{"work_started_at":"2026-12-07T08:00:00Z"}}' \
  '[{"text":"ordinary progress update","created_at":"2026-12-07T10:00:00Z","author":"worker-1"}]'
run_case ao-ordinary 2026-12-07T12:00:00Z
if grep -Fxq 'update ao-ordinary --status blocked --force' "$CALLS"; then
  pass "ordinary message does not reset the timeout"
else
  fail "ordinary message prevented stale blocking"
fi

# A bare result with status done and command instead of cmd is not a valid
# lifecycle result. This reproduces a bare result report.
# shellcheck disable=SC2016
write_case ao-nonstandard-structured \
  '{"id":"ao-nonstandard-structured","status":"in_progress","assignee":"worker-1","updated_at":"2026-12-07T09:00:00Z","metadata":{"work_started_at":"2026-12-07T08:00:00Z"}}' \
  '[{"text":"handoff result\ntask: ao-nonstandard-structured\nactor: worker-1\nstatus: done\nsha: 4109679\nfiles: scripts/x.sh (+)\ncommand: true | rc=0\nnotes: done","created_at":"2026-12-07T10:00:00Z","author":"worker-1"}]'
run_case ao-nonstandard-structured 2026-12-07T12:00:00Z
if grep -Fxq 'update ao-nonstandard-structured --status blocked --force' "$CALLS" &&
   grep -q 'no result/release after' "$DATA/ao-nonstandard-structured.close-comment"; then
  pass "bare nonstandard result remains timeout evidence"
else
  fail "bare nonstandard result was accepted as lifecycle activity"
fi

# Prose that merely names handoff result is not structured evidence. This reproduces a prose-only report.
write_case ao-nonstandard-prose \
  '{"id":"ao-nonstandard-prose","status":"in_progress","assignee":"worker-1","updated_at":"2026-12-07T09:00:00Z","metadata":{"work_started_at":"2026-12-07T08:00:00Z"}}' \
  '[{"text":"handoff result: work completed with tests and no push.\nbaseline and commands are recorded in artifacts.","created_at":"2026-12-07T10:00:00Z","author":"worker-1"}]'
run_case ao-nonstandard-prose 2026-12-07T12:00:00Z
if grep -Fxq 'update ao-nonstandard-prose --status blocked --force' "$CALLS" &&
   grep -q 'no result/release after' "$DATA/ao-nonstandard-prose.close-comment"; then
  pass "prose-only result remains timeout evidence"
else
  fail "prose-only result was accepted as lifecycle activity"
fi

# A structurally valid result from a different role must not suppress timeout.
# shellcheck disable=SC2016
write_case ao-wrong-role \
  '{"id":"ao-wrong-role","status":"in_progress","assignee":"worker-1","updated_at":"2026-12-07T09:00:00Z","metadata":{"work_started_at":"2026-12-07T08:00:00Z"}}' \
  '[{"text":"```handoff result\ntask: ao-wrong-role\nactor: other-worker\nstatus: ok\nfiles: scripts/x.sh (+)\ncmd: true | rc=0\nnotes: forged\n```","created_at":"2026-12-07T10:00:00Z","author":"other-worker"}]'
run_case ao-wrong-role 2026-12-07T12:00:00Z
if grep -Fxq 'update ao-wrong-role --status blocked --force' "$CALLS"; then
  pass "result from another role does not reset timeout"
else
  fail "forged role result prevented stale blocking"
fi

LOG="$HOME_DIR/Library/Logs/agentops-bd-maintenance.log"
LINE=$(sed -n '1p' "$LOG" 2>/dev/null)
STAMP=$(printf '%s\n' "$LINE" | awk '{print $2}')
case "$STAMP" in
  [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z)
    pass "maintenance log uses ISO 8601 UTC with Z"
    ;;
  *)
    fail "unexpected maintenance timestamp: $STAMP"
    ;;
esac

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
