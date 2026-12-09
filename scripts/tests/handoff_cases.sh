#!/usr/bin/env bash
# Isolated close-diagnostic cases. Uses fake bd/checker commands and no real DB.
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/agentops-handoff.XXXXXX")
FIXTURE="$TMP/repo"
BIN="$TMP/bin"
PASS=0
FAIL=0

cleanup() {
  rm -rf "$TMP"
}
trap cleanup EXIT

ok() {
  PASS=$((PASS + 1))
  printf '  ok   %s\n' "$1"
}

fail() {
  FAIL=$((FAIL + 1))
  printf '  FAIL %s\n' "$1"
  if [ -s "$TMP/output" ]; then
    sed 's/^/       /' "$TMP/output"
  fi
}

expect_rc() { # want got label
  if [ "$2" = "$1" ]; then
    ok "$3 (rc=$2)"
  else
    fail "$3 (want rc=$1, got rc=$2)"
  fi
}

mkdir -p "$FIXTURE/scripts" "$BIN"
cp "$ROOT/scripts/handoff_close.py" "$FIXTURE/scripts/handoff_close.py"
cp "$ROOT/scripts/agentops_route_vault.py" "$FIXTURE/scripts/agentops_route_vault.py"

cat >"$FIXTURE/scripts/handoff_check.py" <<'PY'
#!/usr/bin/env python3
import os
import sys

print(os.environ.get("FAKE_CHECKER_OUTPUT", ""))
sys.exit(int(os.environ.get("FAKE_CHECKER_RC", "0")))
PY
chmod +x "$FIXTURE/scripts/handoff_check.py"

cat >"$BIN/bd" <<'SH'
#!/bin/sh
set -u
if [ "${1:-}" = --actor ]; then
  shift 2
fi
printf '%s\n' "$*" >>"$FAKE_BD_LOG"
case "${1:-}" in
  show)
    printf '%s\n' "$FAKE_ISSUE_JSON"
    ;;
  comment)
    if [ "${FAKE_COMMENT_RC:-0}" -ne 0 ]; then
      exit "$FAKE_COMMENT_RC"
    fi
    cat >>"$FAKE_COMMENT_LOG"
    ;;
  close)
    exit "${FAKE_CLOSE_RC:-0}"
    ;;
  update)
    exit "${FAKE_UPDATE_RC:-0}"
    ;;
  *)
    exit 98
    ;;
esac
SH
chmod +x "$BIN/bd"

CLOSE="$FIXTURE/scripts/handoff_close.py"
BD_LOG="$TMP/bd.log"
COMMENT_LOG="$TMP/comment.log"

run_close() {
  : >"$BD_LOG"
  : >"$COMMENT_LOG"
  "$@" >"$TMP/output" 2>&1
  printf '%s' "$?"
}

echo "== A: human owner closes without result or verdict =="
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=coordinator \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_CHECKER_RC=1 \
  FAKE_CHECKER_OUTPUT='result: missing; verdict: missing' \
  FAKE_ISSUE_JSON='{"id":"ao-h1","status":"in_progress","assignee":"executor","metadata":{"owner":"human","worker":"deepseek-flash/codex@client-a.local"}}' \
  python3 "$CLOSE" ao-h1 --notes "human requested closure")
expect_rc 0 "$RC" "human owner can close without verdict"
if grep -q -- '^close ao-h1 --reason human requested closure --force$' "$BD_LOG" &&
   grep -q 'warning: handoff-check rc=1; closing anyway' "$TMP/output"; then
  ok "human close uses force path and prints checker warning"
else
  fail "human close did not force-close with a visible warning"
fi
if grep -q 'close-actuator: coordinator' "$COMMENT_LOG" &&
   grep -q 'owner: human' "$COMMENT_LOG" &&
   grep -q 'worker: deepseek-flash/codex@client-a.local' "$COMMENT_LOG" &&
   grep -q 'why: human requested closure' "$COMMENT_LOG"; then
  ok "close comment records actuator, owner, worker and reason"
else
  fail "close comment audit fields are incomplete"
fi

echo "== B: owner agent and self-review do not block closure =="
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=owner-agent \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_CHECKER_RC=3 \
  FAKE_CHECKER_OUTPUT='verdict.reviewer: same as executor' \
  FAKE_ISSUE_JSON='{"id":"ao-h2","status":"in_progress","assignee":"owner-agent","metadata":{"owner":"gpt-5/codex@server.local","owner_actor":"owner-agent","worker":"gpt-5/codex@server.local"}}' \
  python3 "$CLOSE" ao-h2 --notes "self review accepted")
expect_rc 0 "$RC" "self-review diagnostic does not block owner closure"
if grep -q 'verdict.reviewer: same as executor' "$TMP/output"; then
  ok "self-review checker output is retained as a warning"
else
  fail "self-review warning was hidden"
fi

echo "== C: complete field diagnostics remain warnings =="
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=owner-agent \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_CHECKER_RC=2 \
  FAKE_CHECKER_OUTPUT='result.cmd[0].rc: missing' \
  FAKE_ISSUE_JSON='{"id":"ao-h3","status":"in_progress","assignee":"worker-3","metadata":{"owner":"human","worker":"worker-3"}}' \
  python3 "$CLOSE" ao-h3 --notes "evidence accepted despite incomplete template")
expect_rc 0 "$RC" "incomplete handoff fields do not prevent closure"
if grep -q 'result.cmd\[0\].rc: missing' "$TMP/output"; then
  ok "field diagnostics are printed"
else
  fail "field diagnostics were suppressed"
fi

echo "== D: assignee differs from closing actor =="
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=coordinator \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_CHECKER_RC=0 \
  FAKE_ISSUE_JSON='{"id":"ao-h4","status":"in_progress","assignee":"executor-4","metadata":{"owner":"team/agent@host","owner_actor":"coordinator"}}' \
  python3 "$CLOSE" ao-h4 --notes "cross-assignee close verified")
expect_rc 0 "$RC" "force close works across assignee"
if grep -q -- '^close ao-h4 .* --force$' "$BD_LOG"; then
  ok "cross-assignee close uses force"
else
  fail "cross-assignee close did not use force"
fi

echo "== E: missing owner is warned but still compatible =="
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=legacy-closer \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_CHECKER_RC=0 \
  FAKE_ISSUE_JSON='{"id":"ao-h5","status":"open","assignee":null,"metadata":{}}' \
  python3 "$CLOSE" ao-h5 --notes "legacy task closed by human request")
expect_rc 0 "$RC" "owner-less legacy task remains closable"
if grep -q 'warning: metadata.owner missing; closure remains allowed' "$TMP/output"; then
  ok "missing owner emits a visible warning"
else
  fail "missing owner warning was suppressed"
fi

echo "== F: unavailable checker remains a warning =="
mv "$FIXTURE/scripts/handoff_check.py" "$FIXTURE/scripts/handoff_check.py.off"
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=coordinator \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_ISSUE_JSON='{"id":"ao-h6","status":"in_progress","assignee":"executor-6","metadata":{"owner":"human"}}' \
  python3 "$CLOSE" ao-h6 --notes "checker unavailable but owner requested close")
mv "$FIXTURE/scripts/handoff_check.py.off" "$FIXTURE/scripts/handoff_check.py"
expect_rc 0 "$RC" "missing checker command does not block closure"
if grep -q 'warning: handoff-check unavailable; closing without diagnostics' "$TMP/output"; then
  ok "missing checker is announced"
else
  fail "missing checker warning was suppressed"
fi

echo "== G: notes are mandatory =="
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=coordinator \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_ISSUE_JSON='{"id":"ao-h7","status":"open","assignee":null,"metadata":{"owner":"human"}}' \
  python3 "$CLOSE" ao-h7)
expect_rc 2 "$RC" "close without --notes is rejected"
if [ ! -s "$BD_LOG" ]; then
  ok "missing notes performs no bd writes"
else
  fail "missing notes still touched bd"
fi

echo "== H: owner actor mismatch is advisory =="
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=other-actor \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_CHECKER_RC=0 \
  FAKE_ISSUE_JSON='{"id":"ao-h8","status":"in_progress","assignee":"executor","metadata":{"owner":"gpt-5/codex@server.local","owner_actor":"owner-actor"}}' \
  python3 "$CLOSE" ao-h8 --notes "owner requested delegated close")
expect_rc 0 "$RC" "owner actor mismatch does not block closure"
if grep -q 'metadata.owner_actor is owner-actor, not other-actor' "$TMP/output" &&
   grep -q '^close ao-h8 .* --force$' "$BD_LOG"; then
  ok "owner mismatch is visible and close still completes"
else
  fail "owner mismatch warning or close action is missing"
fi

echo "== I: closure requires a written audit record =="
RC=$(run_close env \
  PATH="$BIN:$PATH" \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_ACTOR=delegated-closer \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENT_LOG="$COMMENT_LOG" \
  FAKE_COMMENT_RC=1 \
  FAKE_CHECKER_RC=0 \
  FAKE_ISSUE_JSON='{"id":"ao-h9","status":"in_progress","assignee":"executor","metadata":{"owner":"human","worker":"gpt-5/codex@server.local"}}' \
  python3 "$CLOSE" ao-h9 --notes "human requested closure with evidence")
expect_rc 4 "$RC" "audit-comment failure leaves the task open"
if grep -q 'close comment failed; task remains open' "$TMP/output" &&
   ! grep -q '^close ' "$BD_LOG" &&
   ! grep -q '^update ' "$BD_LOG"; then
  ok "task state is unchanged when the close record cannot be written"
else
  fail "close continued without an audit record"
fi

printf '\nhandoff_cases: PASS=%s FAIL=%s\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
