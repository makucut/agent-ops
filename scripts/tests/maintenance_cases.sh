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
    echo recompute-blocked >>"$FAKE_CALLS"
    exit "${RECOMPUTE_RC:-0}"
    ;;
  list)
    echo list >>"$FAKE_CALLS"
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

for status in in_progress blocked; do
  write_case ao-m1 "{\"id\":\"ao-m1\",\"status\":\"$status\",\"assignee\":\"worker\",\"metadata\":{\"work_started_at\":\"2026-12-07T10:00:00Z\"}}" '[]'
  for now in 2026-12-07T11:00:00Z 2026-12-07T11:00:01Z 2026-12-08T10:00:00Z; do
    if run_case ao-m1 "$now" && [ "$(cat "$CALLS")" = recompute-blocked ]; then
      pass "$status at $now only recomputes native dependencies"
    else
      fail "$status at $now unexpected calls: $(cat "$CALLS")"
    fi
  done
done
RECOMPUTE_RC=42
export RECOMPUTE_RC
run_case ao-m1 2026-12-08T10:00:00Z
if [ "$?" -eq 42 ]; then
  pass "propagates recompute error"
else
  fail "lost recompute error"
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
