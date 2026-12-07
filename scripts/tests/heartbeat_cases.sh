#!/usr/bin/env bash
# Isolated cases for heartbeat ownership checks.
# Usage: bash scripts/tests/heartbeat_cases.sh
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/agentops-heartbeat.XXXXXX")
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

FIXTURE="$TMP/repo"
mkdir -p "$FIXTURE/scripts"
cp "$ROOT/scripts/agentops_heartbeat.sh" "$FIXTURE/scripts/agentops_heartbeat.sh"
cat >"$FIXTURE/scripts/agentops_bd.sh" <<'EOF'
#!/bin/sh
case "${1:-}" in
    --readonly)
        printf '%s\n' "${FAKE_SHOW_JSON:-[]}"
        exit "${FAKE_SHOW_RC:-0}" ;;
    heartbeat)
        printf '%s\n' "$*" >> "$FAKE_HEARTBEAT_LOG"
        exit "${FAKE_HEARTBEAT_RC:-0}" ;;
    update)
        printf '%s\n' "$*" >> "$FAKE_HEARTBEAT_LOG"
        exit "${FAKE_UPDATE_RC:-0}" ;;
    *)
        exit 64 ;;
esac
EOF
chmod +x "$FIXTURE/scripts/agentops_bd.sh" "$FIXTURE/scripts/agentops_heartbeat.sh"

HEARTBEAT="$FIXTURE/scripts/agentops_heartbeat.sh"
LOG="$TMP/heartbeat.log"

run_rc() { # command...
  "$@" >"$TMP/output" 2>&1
  printf '%s' "$?"
}

echo "== A: 当前 assignee =="
: >"$LOG"
RC=$(run_rc env AGENTOPS_ACTOR=case-actor FAKE_SHOW_JSON='[{"assignee":"case-actor"}]' \
  AGENTOPS_NOW=2026-12-07T12:34:56Z FAKE_HEARTBEAT_LOG="$LOG" \
  "$HEARTBEAT" ao-hb01)
expect_rc 0 "$RC" "当前 assignee 正常续租"
if [ "$(sed -n '1p' "$LOG")" = "heartbeat ao-hb01" ] &&
   [ "$(sed -n '2p' "$LOG")" = \
     "update ao-hb01 --set-metadata last_heartbeat_at=2026-12-07T12:34:56Z" ] &&
   [ "$(wc -l < "$LOG" | tr -d ' ')" = 2 ]; then
  ok "归属一致后刷新租约并写 last_heartbeat_at"
else
  fail "heartbeat 或 last_heartbeat_at 调用记录不正确"
fi

echo "== B: 他人持有 =="
: >"$LOG"
RC=$(run_rc env AGENTOPS_ACTOR=case-actor FAKE_SHOW_JSON='[{"assignee":"other-actor"}]' \
  FAKE_HEARTBEAT_LOG="$LOG" "$HEARTBEAT" ao-hb02)
expect_rc 75 "$RC" "他人持有时立即退出"
if [ ! -s "$LOG" ]; then
  ok "他人持有时未尝试 heartbeat"
else
  fail "他人持有时仍尝试了 heartbeat"
fi

echo "== C: 无 assignee =="
: >"$LOG"
RC=$(run_rc env AGENTOPS_ACTOR=case-actor FAKE_SHOW_JSON='[{"assignee":null}]' \
  FAKE_HEARTBEAT_LOG="$LOG" "$HEARTBEAT" ao-hb03)
expect_rc 75 "$RC" "无 assignee 时立即退出"
if [ ! -s "$LOG" ]; then
  ok "无 assignee 时未尝试 heartbeat"
else
  fail "无 assignee 时仍尝试了 heartbeat"
fi

echo "== D: 下游心跳失败 =="
: >"$LOG"
RC=$(run_rc env AGENTOPS_ACTOR=case-actor FAKE_SHOW_JSON='[{"assignee":"case-actor"}]' \
  FAKE_HEARTBEAT_LOG="$LOG" FAKE_HEARTBEAT_RC=42 "$HEARTBEAT" ao-hb04)
expect_rc 42 "$RC" "下游 heartbeat 非零原样退出"
if [ "$(cat "$LOG")" = "heartbeat ao-hb04" ]; then
  ok "heartbeat 失败时不写 last_heartbeat_at"
else
  fail "heartbeat 失败后仍尝试写 metadata"
fi

echo "== E: metadata 更新失败 =="
: >"$LOG"
RC=$(run_rc env AGENTOPS_ACTOR=case-actor FAKE_SHOW_JSON='[{"assignee":"case-actor"}]' \
  FAKE_HEARTBEAT_LOG="$LOG" FAKE_UPDATE_RC=17 "$HEARTBEAT" ao-hb07)
expect_rc 1 "$RC" "last_heartbeat_at 写入失败时退出 1"

echo "== F: actor 与读取失败 =="
RC=$(run_rc env -u AGENTOPS_ACTOR FAKE_SHOW_JSON='[{"assignee":"case-actor"}]' \
  FAKE_HEARTBEAT_LOG="$LOG" "$HEARTBEAT" ao-hb05)
expect_rc 2 "$RC" "缺少 AGENTOPS_ACTOR 时退出"

RC=$(run_rc env AGENTOPS_ACTOR=case-actor FAKE_SHOW_RC=9 \
  FAKE_HEARTBEAT_LOG="$LOG" "$HEARTBEAT" ao-hb06)
expect_rc 1 "$RC" "读取 issue 失败时退出"

RC=$(run_rc env -u AGENTOPS_ACTOR "$HEARTBEAT" --help)
expect_rc 0 "$RC" "心跳帮助不要求 actor"

printf '\nheartbeat_cases: PASS=%s FAIL=%s\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
