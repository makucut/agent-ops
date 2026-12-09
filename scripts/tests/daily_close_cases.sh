#!/usr/bin/env bash
# Isolated checks for the once-a-day RESULT + PASS close-only job.
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/agentops-daily-close.XXXXXX")
FIXTURE="$TMP/repo"
BIN="$TMP/bin"
DATA="$TMP/data"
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

mkdir -p "$FIXTURE/scripts" "$BIN" "$DATA"
cp "$ROOT/scripts/close_verified.py" "$FIXTURE/scripts/close_verified.py"
cp "$ROOT/scripts/handoff_close.py" "$FIXTURE/scripts/handoff_close.py"
cp "$ROOT/scripts/agentops_route_vault.py" "$FIXTURE/scripts/agentops_route_vault.py"

cat >"$BIN/bd" <<'SH'
#!/bin/sh
set -u
if [ "${1:-}" = --actor ]; then
  shift 2
fi
printf '%s\n' "$*" >>"$FAKE_BD_LOG"
case "${1:-}" in
  list)
    cat "$FAKE_ISSUES"
    ;;
  comments)
    cat "$FAKE_DATA/$2.comments.json"
    ;;
  show)
    cat "$FAKE_DATA/$2.issue.json"
    ;;
  comment)
    cat >>"$FAKE_COMMENT_LOG"
    ;;
  close)
    exit 0
    ;;
  update)
    exit 0
    ;;
  *)
    exit 98
    ;;
esac
SH
chmod +x "$BIN/bd"

cat >"$TMP/issues.json" <<'JSON'
[
  {"id":"ao-d1","status":"in_progress","metadata":{"owner":"human","worker":"worker-1"}},
  {"id":"ao-d2","status":"in_progress","metadata":{"owner":"human","worker":"worker-2"}},
  {"id":"ao-d3","status":"in_progress","metadata":{"owner":"human","worker":"worker-3"}},
  {"id":"ao-d4","status":"in_progress","metadata":{"owner":"human","worker":"worker-4"}},
  {"id":"ao-d5","status":"closed","metadata":{"owner":"human","worker":"worker-5"}},
  {"id":"ao-d6","status":"in_progress","metadata":{"owner":"human","worker":"worker-6"}},
  {"id":"ao-d7","status":"in_progress","metadata":{"kind":"private","owner":"deepseek-flash/codex@server.local","worker":"deepseek-flash/codex@server.local"}}
]
JSON

for id in ao-d1 ao-d2 ao-d3 ao-d4 ao-d5 ao-d6 ao-d7; do
  printf '%s\n' "{\"id\":\"$id\",\"status\":\"in_progress\",\"assignee\":\"worker-$id\",\"metadata\":{\"owner\":\"human\",\"worker\":\"worker-$id\"}}" \
    >"$DATA/$id.issue.json"
done
printf '%s\n' \
  '{"id":"ao-d7","status":"in_progress","assignee":"private-actor","metadata":{"kind":"private","owner":"deepseek-flash/codex@server.local","worker":"deepseek-flash/codex@server.local"}}' \
  >"$DATA/ao-d7.issue.json"

cat >"$DATA/ao-d1.comments.json" <<'JSON'
[
  {"author":"worker-1","created_at":"2026-12-07T10:00:00Z","text":"```handoff result\ntask: ao-d1\nactor: worker-1\nstatus: ok\nfiles: scripts/x.sh (+)\ncmd: true | rc=0\nnotes: done\n```"},
  {"author":"worker-1","created_at":"2026-12-07T10:05:00Z","text":"```handoff verdict\ntask: ao-d1\nverdict: PASS\nreviewer: worker-1\nbasis: self review accepted\n```"}
]
JSON

cat >"$DATA/ao-d2.comments.json" <<'JSON'
[
  {"author":"worker-2","created_at":"2026-12-07T09:00:00Z","text":"```handoff result\ntask: ao-d2\nactor: worker-2\nstatus: ok\nfiles: scripts/x.sh (+)\ncmd: true | rc=0\nnotes: first pass\n```"},
  {"author":"reviewer-2","created_at":"2026-12-07T09:05:00Z","text":"```handoff verdict\ntask: ao-d2\nverdict: PASS\nreviewer: reviewer-2\nbasis: first pass verified\n```"},
  {"author":"worker-2","created_at":"2026-12-07T10:00:00Z","text":"```handoff result\ntask: ao-d2\nactor: worker-2\nstatus: ok\nfiles: scripts/y.sh (+)\ncmd: true | rc=0\nnotes: revised after the old PASS\n```"}
]
JSON

cat >"$DATA/ao-d3.comments.json" <<'JSON'
[
  {"author":"reviewer-3","created_at":"2026-12-07T10:00:00Z","text":"```handoff verdict\ntask: ao-d3\nverdict: PASS\nreviewer: reviewer-3\nbasis: no result exists\n```"}
]
JSON

cat >"$DATA/ao-d4.comments.json" <<'JSON'
[
  {"author":"worker-4","created_at":"2026-12-07T10:00:00Z","text":"```handoff result\ntask: ao-d4\nactor: worker-4\nstatus: fail\nfiles: scripts/x.sh (+)\ncmd: false | rc=1\nnotes: failed\n```"},
  {"author":"reviewer-4","created_at":"2026-12-07T10:05:00Z","text":"```handoff verdict\ntask: ao-d4\nverdict: PASS\nreviewer: reviewer-4\nbasis: invalid because result was not ok\n```"}
]
JSON

cat >"$DATA/ao-d5.comments.json" <<'JSON'
[
  {"author":"worker-5","created_at":"2026-12-07T10:00:00Z","text":"```handoff result\ntask: ao-d5\nactor: worker-5\nstatus: ok\nfiles: scripts/x.sh (+)\ncmd: true | rc=0\nnotes: done\n```"},
  {"author":"reviewer-5","created_at":"2026-12-07T10:05:00Z","text":"```handoff verdict\ntask: ao-d5\nverdict: PASS\nreviewer: reviewer-5\nbasis: verified\n```"}
]
JSON

cat >"$DATA/ao-d6.comments.json" <<'JSON'
[
  {"author":"worker-6","created_at":"2026-12-07T10:00:00Z","text":"```handoff result\ntask: ao-d6\nactor: worker-6\nstatus: ok\nfiles: scripts/x.sh (+)\ncmd: true | rc=0\nnotes: done\n```"},
  {"author":"reviewer-6","created_at":"2026-12-07T10:05:00Z","text":"```handoff verdict\ntask: ao-other\nverdict: PASS\nreviewer: reviewer-6\nbasis: different task\n```"}
]
JSON

cat >"$DATA/ao-d7.comments.json" <<'JSON'
[
  {"author":"private-actor","created_at":"2026-12-07T10:00:00Z","text":"```handoff result\ntask: ao-d7\nactor: private-actor\nstatus: ok\nfiles: scripts/private.sh (+)\ncmd: true | rc=0\nnotes: private work complete\n```"},
  {"author":"private-actor","created_at":"2026-12-07T10:05:00Z","text":"```handoff verdict\ntask: ao-d7\nverdict: PASS\nreviewer: private-actor\nbasis: owner verified the private record\n```"}
]
JSON

BD_LOG="$TMP/bd.log"
COMMENT_LOG="$TMP/comments.log"
DAILY="$FIXTURE/scripts/close_verified.py"

run_daily() { # arguments...
  : >"$BD_LOG"
  : >"$COMMENT_LOG"
  env \
    PATH="$BIN:$PATH" \
    AGENTOPS_BD_BIN="$BIN/bd" \
    AGENTOPS_ACTOR=daily-close-test \
    FAKE_BD_LOG="$BD_LOG" \
    FAKE_COMMENT_LOG="$COMMENT_LOG" \
    FAKE_ISSUES="$TMP/issues.json" \
    FAKE_DATA="$DATA" \
    python3 "$DAILY" "$@" >"$TMP/output" 2>&1
}

echo "== A: only latest RESULT followed by PASS closes =="
if run_daily; then
  ok "daily close run exits 0"
else
  fail "daily close run exits nonzero"
fi
if grep -q '^close ao-d1 ' "$BD_LOG" &&
   ! grep -q '^close ao-d2 ' "$BD_LOG" &&
   ! grep -q '^close ao-d3 ' "$BD_LOG" &&
   ! grep -q '^close ao-d4 ' "$BD_LOG" &&
   ! grep -q '^close ao-d5 ' "$BD_LOG" &&
   ! grep -q '^close ao-d6 ' "$BD_LOG" &&
   ! grep -q '^close ao-d7 ' "$BD_LOG"; then
  ok "only final RESULT + current same-task PASS is closed"
else
  fail "daily close selected the wrong issues"
fi
if ! grep -q '^close ao-d7 ' "$BD_LOG"; then
  ok "verified private task remains owner-controlled"
else
  fail "daily close changed a private task"
fi
if grep -q 'self review accepted' "$DATA/ao-d1.comments.json" &&
   ! grep -q 'reviewer: same as executor' "$BD_LOG"; then
  ok "self-review does not prevent the verified close"
else
  fail "self-review handling is incorrect"
fi
if grep -q 'daily-verified-close: result=2026-12-07T10:00:00Z, PASS=2026-12-07T10:05:00Z' "$COMMENT_LOG"; then
  ok "close comment explains daily-verified-close basis"
else
  fail "daily-verified-close comment basis is missing"
fi
if grep -q 'daily-verified-close: candidates=1 failed=0' "$TMP/output"; then
  ok "daily summary reports one candidate"
else
  fail "daily summary is incorrect"
fi

echo "== B: dry-run performs no writes =="
if run_daily --dry-run; then
  ok "dry-run exits 0"
else
  fail "dry-run exits nonzero"
fi
if ! grep -Eq '^(comment|close|update) ' "$BD_LOG" && [ ! -s "$COMMENT_LOG" ]; then
  ok "dry-run writes no comments or status changes"
else
  fail "dry-run performed a write"
fi
if grep -q 'ao-d1.*daily-verified-close' "$TMP/output" &&
   grep -q 'candidates=1 failed=0 dry-run' "$TMP/output"; then
  ok "dry-run lists the candidate without closing it"
else
  fail "dry-run candidate output is missing"
fi

printf '\ndaily_close_cases: PASS=%s FAIL=%s\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
