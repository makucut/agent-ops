#!/usr/bin/env bash
# Isolated wrapper tests for actor-free reads, claim/release, and SSH routing.
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
WRAPPER="$ROOT/scripts/agentops_bd.sh"
REAL_PYTHON=$(command -v python3)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/agentops-cli.XXXXXX")
TMP=$(cd "$TMP" && pwd)
BIN="$TMP/bin"
AUTH="$TMP/authority"
CLIENT="$TMP/client"
PASS=0
FAIL=0
FALLBACK_ACTOR="agent@$(hostname -s)"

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

run_rc() { # command...
  "$@" >"$TMP/output" 2>&1
  printf '%s' "$?"
}

mkdir -p "$BIN" "$AUTH/scripts" "$AUTH/config" "$AUTH/.beads" \
  "$CLIENT/scripts" "$CLIENT/config"
cp "$WRAPPER" "$AUTH/scripts/agentops_bd.sh"
cp "$WRAPPER" "$CLIENT/scripts/agentops_bd.sh"
cp "$ROOT/scripts/agentops_notify.py" "$AUTH/scripts/agentops_notify.py"
cp "$ROOT/scripts/agentops_notify.py" "$CLIENT/scripts/agentops_notify.py"
cp "$ROOT/scripts/agentops_message.py" "$AUTH/scripts/agentops_message.py"
cp "$ROOT/scripts/agentops_message.py" "$CLIENT/scripts/agentops_message.py"
cp "$ROOT/scripts/agentops_inherit.py" "$AUTH/scripts/agentops_inherit.py"
cp "$ROOT/scripts/agentops_project.py" "$AUTH/scripts/agentops_project.py"
cp "$ROOT/scripts/agentops_project.py" "$CLIENT/scripts/agentops_project.py"
cp "$ROOT/scripts/agentops_workers.py" "$AUTH/scripts/agentops_workers.py"
cp "$ROOT/scripts/agentops_workers.py" "$CLIENT/scripts/agentops_workers.py"
cp "$ROOT/scripts/agentops_worker_tiers.py" "$AUTH/scripts/agentops_worker_tiers.py"
cp "$ROOT/scripts/agentops_worker_tiers.py" "$CLIENT/scripts/agentops_worker_tiers.py"
cp "$ROOT/scripts/agentops_route_vault.py" "$AUTH/scripts/agentops_route_vault.py"
cp "$ROOT/scripts/agentops_route_vault.py" "$CLIENT/scripts/agentops_route_vault.py"
cp "$ROOT/scripts/agentops_web.py" "$AUTH/scripts/agentops_web.py"
cp "$ROOT/scripts/agentops_web.py" "$CLIENT/scripts/agentops_web.py"
cp "$ROOT/scripts/agentops_web_access.py" "$AUTH/scripts/agentops_web_access.py"
cp "$ROOT/scripts/agentops_web_access.py" "$CLIENT/scripts/agentops_web_access.py"
cp "$ROOT/scripts/agentops_web_client.py" "$AUTH/scripts/agentops_web_client.py"
cp "$ROOT/scripts/agentops_web_client.py" "$CLIENT/scripts/agentops_web_client.py"
cp "$ROOT/scripts/agentops_show.py" "$AUTH/scripts/agentops_show.py"
cp "$ROOT/scripts/agentops_show.py" "$CLIENT/scripts/agentops_show.py"

cat >"$AUTH/config/agentops.conf" <<'EOF'
role=authority
EOF

cat >"$CLIENT/config/agentops.conf" <<'EOF'
role=client
ssh_host=agent-ops-server.local
remote_repo=/srv/agent-ops
EOF

cat >"$BIN/bd" <<'SH'
#!/bin/sh
set -u
if [ "${1:-}" = --readonly ]; then
  shift
fi
actor=none
if [ "${1:-}" = --actor ]; then
  actor=$2
  shift 2
fi
printf 'actor=%s %s\n' "$actor" "$*" >>"$FAKE_BD_LOG"
case "${1:-}" in
  show)
    cat "$FAKE_STATE"
    ;;
  children)
    cat "$FAKE_CHILDREN"
    ;;
  list)
    cat "$FAKE_LIST"
    ;;
  comments)
    cat "${FAKE_COMMENTS:-/dev/null}"
    ;;
  comment)
    cat >"$FAKE_COMMENT"
    ;;
  unclaim)
    "$REAL_PYTHON" - "$FAKE_STATE" <<'PY'
import json
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as handle:
    data = json.load(handle)
data["assignee"] = None
data["status"] = "open"
with open(path, "w", encoding="utf-8") as handle:
    json.dump(data, handle)
PY
    ;;
  update|close)
    ;;
  create|new)
    case "$*" in
      *--parent*--id*|*--id*--parent*|*--parent=*--id=*|*--id=*--parent=*)
        exit 22
        ;;
      *--parent*|*--parent=*)
        printf '%s\n' 'bd-test1.1'
        ;;
      *)
        printf '%s\n' 'bd-test1'
        ;;
    esac
    ;;
  *)
    exit 98
    ;;
esac
SH
chmod +x "$BIN/bd"

cat >"$TMP/handoff-main.json" <<'JSON'
{
  "id": "ao-main",
  "status": "open",
  "metadata": {
    "kind": "main",
    "owner": "human",
    "coordinator": "gpt-5/codex@old-machine",
    "coordinator_actor": "old-actor",
    "coordinator_session": "old-session",
    "coordinator_client": "codex",
    "coordinator_machine": "old-machine"
  }
}
JSON

cat >"$TMP/handoff-children.json" <<'JSON'
[
  {
    "id": "ao-main.1",
    "status": "open",
    "metadata": {
      "kind": "subtask",
      "parent": "ao-main",
      "owner": "gpt-5/codex@old-machine",
      "coordinator_actor": "old-actor",
      "coordinator_session": "old-session"
    }
  },
  {
    "id": "ao-main.2",
    "status": "closed",
    "metadata": {
      "kind": "subtask",
      "parent": "ao-main",
      "owner": "gpt-5/codex@old-machine",
      "coordinator_session": "old-session"
    }
  }
]
JSON

cat >"$BIN/python" <<SH
#!/bin/sh
if [ "\${1:-}" = "$AUTH/scripts/agentops_task_view.py" ]; then
  printf '%s\n' "\$*" >>"\$FAKE_BOARD_LOG"
  printf '%s\n' "BOARD OUTPUT"
  exit 0
fi
exec "$REAL_PYTHON" "\$@"
SH
chmod +x "$BIN/python"

AUTH_WRAPPER="$AUTH/scripts/agentops_bd.sh"
CLIENT_WRAPPER="$CLIENT/scripts/agentops_bd.sh"
BD_LOG="$TMP/bd.log"
BOARD_LOG="$TMP/board.log"
COMMENT="$TMP/comment.txt"
STATE="$TMP/state.json"
LIST="$TMP/projects.json"
SSH_ARGS="$TMP/ssh-args"
export REAL_PYTHON

reset_authority() {
  : >"$BD_LOG"
  : >"$BOARD_LOG"
  : >"$COMMENT"
  printf '%s\n' \
    '{"id":"ao-cli","status":"in_progress","assignee":"claim-actor","metadata":{}}' \
    >"$STATE"
  printf '%s\n' \
    '[{"id":"ao-project","title":"project anchor","status":"open","metadata":{"kind":"main","owner":"human","project":"demo","project_root":"'"$AUTH"'","project_status":"active","coordinator":"gpt-5/codex@server.local","coordinator_actor":"coordinator-actor","coordinator_route_id":"rt_demo"}}]' \
    >"$LIST"
}

auth_env() {
  local unset_actor=0
  if [ "${1:-}" = "-u" ] && [ "${2:-}" = "AGENTOPS_ACTOR" ]; then
    unset_actor=1
    shift 2
  fi
  if [ "$unset_actor" -eq 1 ]; then
    env -u AGENTOPS_ACTOR \
      HOME="$AUTH" \
      AGENTOPS_BD_BIN="$BIN/bd" \
      AGENTOPS_PYTHON_BIN="$BIN/python" \
      AGENTOPS_REDACT_SESSIONS=0 \
      AGENTOPS_ROUTE_VAULT="$TMP/route-vault.json" \
      FAKE_BD_LOG="$BD_LOG" \
      FAKE_BOARD_LOG="$BOARD_LOG" \
      FAKE_COMMENT="$COMMENT" \
      FAKE_STATE="$STATE" \
      FAKE_LIST="$LIST" \
      FAKE_CHILDREN="$TMP/handoff-children.json" \
      "$@"
  else
    env \
      HOME="$AUTH" \
      AGENTOPS_BD_BIN="$BIN/bd" \
      AGENTOPS_PYTHON_BIN="$BIN/python" \
      AGENTOPS_REDACT_SESSIONS=0 \
      AGENTOPS_ROUTE_VAULT="$TMP/route-vault.json" \
      FAKE_BD_LOG="$BD_LOG" \
      FAKE_BOARD_LOG="$BOARD_LOG" \
      FAKE_COMMENT="$COMMENT" \
      FAKE_STATE="$STATE" \
      FAKE_LIST="$LIST" \
      FAKE_CHILDREN="$TMP/handoff-children.json" \
      "$@"
  fi
}

echo "== A: help and actor-free reads =="
RC=$(run_rc env -u AGENTOPS_ACTOR "$WRAPPER" --help)
expect_rc 0 "$RC" "--help works without actor"
if grep -q 'board' "$TMP/output" &&
   grep -q 'claim <issue-id> --worker' "$TMP/output" &&
   grep -q 'private <issue-id> --owner' "$TMP/output" &&
   grep -q 'register-coordinator <main-id>' "$TMP/output" &&
   grep -q 'dispatch <issue-id>' "$TMP/output" &&
   grep -q 'project register|current|list|inherit' "$TMP/output" &&
   grep -q 'message <project>' "$TMP/output" &&
   grep -q 'web access register' "$TMP/output" &&
   grep -q 'web serve|connect|status|board|claim|comment' "$TMP/output" &&
   grep -q 'handoff-inherit <main-id>' "$TMP/output" &&
   grep -q 'release <issue-id> --reason' "$TMP/output" &&
   grep -q 'heartbeat-safe' "$TMP/output" &&
   ! grep -q 'role-route' "$TMP/output" &&
   ! grep -q 'makucutagent' "$TMP/output"; then
  ok "help lists board, claim, dispatch, project, message, release and heartbeat-safe"
else
  fail "help is missing a new command"
fi

reset_authority
cp "$TMP/handoff-main.json" "$STATE"
RC=$(run_rc auth_env AGENTOPS_ACTOR=new-actor "$AUTH_WRAPPER" \
  handoff-inherit ao-main --session new-session \
  --signature gpt-6/codex@new-machine --dry-run --json)
expect_rc 0 "$RC" "handoff-inherit dry-run works through authority wrapper"
if grep -q '"task": "ao-main"' "$TMP/output" &&
   grep -q '"new_actor": "new-actor"' "$TMP/output" &&
   grep -q '"dry_run": true' "$TMP/output" &&
   ! grep -q '^.* update ' "$BD_LOG" &&
   ! grep -q '^.* comment ' "$BD_LOG"; then
  ok "handoff-inherit dry-run reads the main and children without writes"
else
  fail "handoff-inherit dry-run routing or write boundary is wrong"
fi

echo "== A: create flag constraints =="
reset_authority
RC=$(run_rc env \
  AGENTOPS_ACTOR=creator \
  "$AUTH_WRAPPER" create --id test-child --parent test-parent --title test)
expect_rc 2 "$RC" "create rejects --id with --parent"
if grep -Eq 'auto-assigns|Remove --id' "$TMP/output"; then
  ok "create conflict explains parent auto-assignment"
else
  fail "create conflict message is unclear"
fi
if [ ! -s "$BD_LOG" ]; then
  ok "create conflict is rejected before bd"
else
  fail "create conflict reached bd"
fi

reset_authority
RC=$(run_rc auth_env AGENTOPS_ACTOR=creator \
  "$AUTH_WRAPPER" create --id bd-test1 --title test)
expect_rc 0 "$RC" "create allows --id without --parent"
if grep -q '^actor=creator create --id bd-test1 --title test$' "$BD_LOG" &&
   [ "$(cat "$TMP/output")" = 'bd-test1' ] &&
   ! grep -q 'Child task created' "$TMP/output"; then
  ok "standalone explicit ID is forwarded without a child hint"
else
  fail "standalone explicit ID forwarding changed"
fi

reset_authority
RC=$(run_rc auth_env AGENTOPS_ACTOR=creator \
  "$AUTH_WRAPPER" create --parent bd-test1 --title test)
expect_rc 0 "$RC" "create allows --parent without --id"
if grep -q '^actor=creator create --parent bd-test1 --title test$' "$BD_LOG" &&
   grep -Fq '✓ Child task created: bd-test1.1' "$TMP/output"; then
  ok "parent mode forwards and reports the auto-assigned ID"
else
  fail "parent mode forwarding or child hint failed"
fi

RC=$(run_rc env \
  -u AGENTOPS_ACTOR \
  -u AGENTOPS_CONFIG \
  HOME="$AUTH" \
  "$AUTH_WRAPPER" role)
expect_rc 0 "$RC" "role works without actor"
if [ "$(cat "$TMP/output")" = "authority" ]; then
  ok "role reports the configured authority role"
else
  fail "role returned an unexpected value"
fi

reset_authority
RC=$(run_rc auth_env -u AGENTOPS_ACTOR "$AUTH_WRAPPER" --readonly show ao-cli --json)
expect_rc 0 "$RC" "authority --readonly show works without actor"
if grep -q '^actor=none show ao-cli --json$' "$BD_LOG"; then
  ok "read-only command is forwarded without actor"
else
  fail "read-only routing injected or lost arguments"
fi

reset_authority
RC=$(run_rc auth_env -u AGENTOPS_ACTOR "$AUTH_WRAPPER" board)
expect_rc 0 "$RC" "authority board works without actor"
if [ "$(cat "$TMP/output")" = "BOARD OUTPUT" ] &&
   [ "$(cat "$BOARD_LOG")" = "$AUTH/scripts/agentops_task_view.py board" ]; then
  ok "authority board uses the task view"
else
  fail "authority board routing is incorrect"
fi

reset_authority
RC=$(run_rc auth_env -u AGENTOPS_ACTOR "$AUTH_WRAPPER" \
  project list --active --json)
expect_rc 0 "$RC" "authority project list works without actor"
if grep -q '"project": "demo"' "$TMP/output" &&
   grep -q '^actor=none list --all --json --limit 0$' "$BD_LOG"; then
  ok "authority project list reads the registry without actor"
else
  fail "authority project list routing is incorrect"
fi

reset_authority
RC=$(run_rc auth_env -u AGENTOPS_ACTOR "$AUTH_WRAPPER" \
  project register demo --root "$AUTH" --main ao-project)
expect_rc 2 "$RC" "project register validates with derived actor"
if grep -q 'not a human main task' "$TMP/output"; then
  ok "project register reached validation with the derived actor"
else
  fail "project register was blocked before validation"
fi

reset_authority
RC=$(run_rc auth_env -u AGENTOPS_ACTOR "$AUTH_WRAPPER" \
  message show pm_missing --json)
expect_rc 1 "$RC" "authority message show works without actor"
if grep -q 'project message not found' "$TMP/output"; then
  ok "authority message show reaches the message store without actor"
else
  fail "authority message show was blocked before the message store"
fi

reset_authority
RC=$(run_rc auth_env -u AGENTOPS_ACTOR "$AUTH_WRAPPER" \
  message target --text hello)
expect_rc 1 "$RC" "message send derives the configured role actor"
if grep -q 'project is not registered: target' "$TMP/output"; then
  ok "message send reached project validation with the derived actor"
else
  fail "message send was blocked before project validation"
fi

reset_authority
RC=$(run_rc auth_env -u AGENTOPS_ACTOR "$AUTH_WRAPPER" update ao-cli --claim)
expect_rc 0 "$RC" "write command derives the configured role actor"
if grep -q "^actor=$FALLBACK_ACTOR update ao-cli --claim$" "$BD_LOG"; then
  ok "write command forwards the derived role actor"
else
  fail "write command did not forward the derived actor"
fi

echo "== B: authority claim and release =="
reset_authority
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=claim-actor \
  AGENTOPS_NOW=2026-12-07T12:00:00Z \
  "$AUTH_WRAPPER" claim ao-cli --worker 'gpt-5/codex@server.local')
expect_rc 0 "$RC" "claim with visible worker succeeds"
if grep -Fq 'actor=claim-actor update ao-cli --claim' "$BD_LOG" &&
   grep -Fq 'worker=gpt-5/codex@server.local' "$BD_LOG" &&
   grep -Fq 'worker_actor=claim-actor' "$BD_LOG" &&
   grep -Fq -- '--unset-metadata worker_session' "$BD_LOG"; then
  ok "claim records identity and timestamps in one write"
else
  fail "claim was not a single write with metadata"
fi

reset_authority
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=claim-actor \
  AGENTOPS_NOW=2026-12-07T12:00:30Z \
  "$AUTH_WRAPPER" claim ao-cli \
  --worker 'gpt-5/codex@server.local' \
  --session claim-session)
expect_rc 0 "$RC" "claim with session succeeds"
if grep -q 'worker_actor=claim-actor' "$BD_LOG" &&
   grep -q 'worker_route_id=rt_' "$BD_LOG" &&
   ! grep -q 'worker_session=claim-session' "$BD_LOG"; then
  ok "claim with session records worker actor and route"
else
  fail "claim session metadata is incomplete"
fi

reset_authority
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=claim-actor \
  AO_WORKER='deepseek-flash/codex@client-a.local' \
  AGENTOPS_NOW=2026-12-07T12:01:00Z \
  "$AUTH_WRAPPER" claim ao-cli)
expect_rc 0 "$RC" "claim accepts AO_WORKER"
if grep -q 'worker=deepseek-flash/codex@client-a.local' "$BD_LOG"; then
  ok "AO_WORKER is used when --worker is omitted"
else
  fail "AO_WORKER fallback was not recorded"
fi

reset_authority
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=other-actor \
  "$AUTH_WRAPPER" claim ao-cli --worker 'gpt-5/codex@server.local')
expect_rc 1 "$RC" "claim by another actor refuses with hint"
if grep -q '当前任务已被 claim-actor 认领' "$TMP/output" &&
   grep -q '租约状态未知' "$TMP/output" &&
   grep -q -- '--force' "$TMP/output" &&
   ! grep -q 'update ao-cli --claim' "$BD_LOG"; then
  ok "claimed hint names assignee, lease and --force without writes"
else
  fail "claimed hint or write boundary is wrong"
fi

reset_authority
printf '%s\n' \
  '{"id":"ao-cli","status":"in_progress","assignee":"claim-actor","metadata":{"last_heartbeat_at":"2026-12-07T10:00:00Z"}}' \
  >"$STATE"
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=other-actor \
  AGENTOPS_NOW=2026-12-07T12:00:00Z \
  "$AUTH_WRAPPER" claim ao-cli --worker 'gpt-5/codex@server.local')
expect_rc 1 "$RC" "expired lease is reported"
if grep -q '租约已过期' "$TMP/output"; then
  ok "expired lease stated in refusal hint"
else
  fail "expired lease not stated"
fi

reset_authority
printf '%s\n' \
  '{"id":"ao-cli","status":"open","assignee":null,"metadata":{}}' \
  >"$STATE"
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=fresh-actor \
  "$AUTH_WRAPPER" claim ao-cli --worker 'gpt-5/codex@server.local')
expect_rc 0 "$RC" "unclaimed claim succeeds"
if grep -Fq 'actor=fresh-actor update ao-cli --claim' "$BD_LOG" &&
   ! grep -q -- '--force' "$BD_LOG"; then
  ok "unclaimed claim stays a plain single write"
else
  fail "unclaimed claim was not a plain write"
fi

reset_authority
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=other-actor \
  "$AUTH_WRAPPER" claim ao-cli --worker 'gpt-5/codex@server.local' --force)
expect_rc 0 "$RC" "forced claim takes over"
if grep -Fq 'update ao-cli --claim --force' "$BD_LOG" &&
   grep -Fq 'from_assignee: claim-actor' "$COMMENT" &&
   grep -Fq 'to_worker: gpt-5/codex@server.local' "$COMMENT" &&
   grep -Fq 'handoff takeover' "$COMMENT"; then
  ok "forced takeover writes audit comment naming both sides"
else
  fail "forced takeover lacked update or audit comment"
fi

reset_authority
printf '%s\n' \
  '{"id":"ao-cli","status":"in_progress","assignee":"private-actor","metadata":{}}' \
  >"$STATE"
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=private-actor \
  AGENTOPS_NOW=2026-12-07T12:03:00Z \
  "$AUTH_WRAPPER" private ao-cli \
  --owner 'deepseek-flash/codex@server.local' \
  --session private-session)
expect_rc 0 "$RC" "private authority claim records visible identity"
if grep -Fq 'actor=private-actor update ao-cli' "$BD_LOG" &&
   grep -Fq 'kind=private' "$BD_LOG" &&
   grep -Fq 'owner=deepseek-flash/codex@server.local' "$BD_LOG" &&
   grep -Fq 'worker_route_id=rt_' "$BD_LOG" &&
   grep -Fq -- '--unset-metadata worker_session' "$BD_LOG"; then
  ok "private metadata includes owner, worker, time and optional session"
else
  fail "private metadata routing is incorrect"
fi

reset_authority
RC=$(run_rc auth_env \
  AGENTOPS_ACTOR=claim-actor \
  AGENTOPS_NOW=2026-12-07T12:02:00Z \
  "$AUTH_WRAPPER" release ao-cli --reason 'paused for owner review')
expect_rc 0 "$RC" "release by current assignee succeeds"
if grep -q '^actor=claim-actor unclaim ao-cli --if-assignee claim-actor --reason paused for owner review$' "$BD_LOG" &&
   grep -q '```handoff release' "$COMMENT" &&
   grep -q 'reason: paused for owner review' "$COMMENT" &&
   grep -q '^actor=claim-actor comment ao-cli --stdin$' "$BD_LOG"; then
  ok "release performs guarded unclaim before writing the release comment"
else
  fail "release ordering or arguments are incorrect"
fi
if grep -q '"status": "open"' "$STATE" && grep -q '"assignee": null' "$STATE"; then
  ok "release finishes with open status and no assignee"
else
  fail "release final state is incorrect"
fi

reset_authority
RC=$(run_rc auth_env AGENTOPS_ACTOR=other-actor \
  "$AUTH_WRAPPER" release ao-cli --reason 'not mine')
expect_rc 75 "$RC" "release rejects a different assignee"
if [ ! -s "$COMMENT" ] && ! grep -q ' unclaim ' "$BD_LOG"; then
  ok "mismatched release writes nothing"
else
  fail "mismatched release mutated the issue"
fi

echo "== C: client SSH routing =="
cat >"$BIN/ssh" <<'SH'
#!/bin/sh
printf '%s\n' "$@" >>"$AGENTOPS_TEST_SSH_ARGS"
case "$*" in
  *"'show'"*) cat "$FAKE_STATE" ;;
esac
exit "${AGENTOPS_TEST_SSH_RC:-0}"
SH
chmod +x "$BIN/ssh"

client_env() {
  local unset_actor=0
  if [ "${1:-}" = "-u" ] && [ "${2:-}" = "AGENTOPS_ACTOR" ]; then
    unset_actor=1
    shift 2
  fi
  if [ "$unset_actor" -eq 1 ]; then
    env -u AGENTOPS_ACTOR \
      HOME="$CLIENT" \
      PATH="$BIN:$PATH" \
      AGENTOPS_TEST_SSH_ARGS="$SSH_ARGS" \
      FAKE_STATE="$STATE" \
      "$@"
  else
    env \
      HOME="$CLIENT" \
      PATH="$BIN:$PATH" \
      AGENTOPS_TEST_SSH_ARGS="$SSH_ARGS" \
      FAKE_STATE="$STATE" \
      "$@"
  fi
}

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" board)
expect_rc 0 "$RC" "client board works without actor"
if grep -Fq "'board'" "$SSH_ARGS" &&
   ! grep -Fq "AGENTOPS_ACTOR=" "$SSH_ARGS"; then
  ok "client board routes read-only without actor"
else
  fail "client board route is incorrect"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" role list)
expect_rc 0 "$RC" "client role list works without actor"
if grep -Fq "'role' 'list'" "$SSH_ARGS" &&
   ! grep -Fq "AGENTOPS_ACTOR=" "$SSH_ARGS"; then
  ok "client role list routes read-only without actor"
else
  fail "client role list routing is incorrect"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env AGENTOPS_ACTOR=declare-actor "$CLIENT_WRAPPER" role declare coordinator)
expect_rc 0 "$RC" "client role declare forwards actor"
if grep -Fq "AGENTOPS_ACTOR='declare-actor'" "$SSH_ARGS" &&
   grep -Fq "'role'" "$SSH_ARGS" &&
   grep -Fq "'declare'" "$SSH_ARGS" &&
   grep -Fq "'coordinator'" "$SSH_ARGS"; then
  ok "client role declare routes with actor"
else
  fail "client role declare routing is incorrect"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" --readonly show ao-cli --json)
expect_rc 0 "$RC" "client --readonly works without actor"
if grep -Fq "'--readonly'" "$SSH_ARGS" &&
   grep -Fq "'show'" "$SSH_ARGS" &&
   ! grep -Fq "AGENTOPS_ACTOR=" "$SSH_ARGS"; then
  ok "client read-only command routes without actor"
else
  fail "client read-only routing is incorrect"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" project current)
expect_rc 0 "$RC" "client project current works without actor"
if grep -Fq "'project'" "$SSH_ARGS" &&
   grep -Fq "AO_PROJECT_CWD='$PWD'" "$SSH_ARGS" &&
   ! grep -Fq "AGENTOPS_ACTOR=" "$SSH_ARGS"; then
  ok "client project current routes cwd without actor"
else
  fail "client project current routing is incorrect"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" \
  message show pm_missing --json)
expect_rc 0 "$RC" "client message show routes without actor"
if grep -Fq "'message'" "$SSH_ARGS" &&
   grep -Fq "'show'" "$SSH_ARGS" &&
   grep -Fq "AO_PROJECT_CWD='$PWD'" "$SSH_ARGS" &&
   ! grep -Fq "AGENTOPS_ACTOR=" "$SSH_ARGS"; then
  ok "client message show routes cwd without actor"
else
  fail "client message show routing is incorrect"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env \
  AGENTOPS_ACTOR=route-actor \
  "$CLIENT_WRAPPER" message target --text hello)
expect_rc 0 "$RC" "client message send routes with actor"
if grep -Fq "AGENTOPS_ACTOR='route-actor'" "$SSH_ARGS" &&
   grep -Fq "'message'" "$SSH_ARGS" &&
   grep -Fq "'target'" "$SSH_ARGS" &&
   grep -Fq "'--text'" "$SSH_ARGS" &&
   grep -Fq "AO_PROJECT_CWD='$PWD'" "$SSH_ARGS"; then
  ok "client message send forwards actor, target and cwd"
else
  fail "client message send routing is incomplete"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" \
  message target --text hello)
expect_rc 0 "$RC" "client message send derives the configured role actor"
if grep -Fq "AGENTOPS_ACTOR='$FALLBACK_ACTOR'" "$SSH_ARGS"; then
  ok "client message send forwards the derived actor"
else
  fail "client message send did not forward the derived actor"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env \
  AGENTOPS_ACTOR=route-actor \
  "$CLIENT_WRAPPER" project register demo --root . --main ao-project)
expect_rc 0 "$RC" "client project register routes with actor"
if grep -Fq "AGENTOPS_ACTOR='route-actor'" "$SSH_ARGS" &&
   grep -Fq "'project'" "$SSH_ARGS" &&
   grep -Fq "'register'" "$SSH_ARGS" &&
   grep -Fq "AO_PROJECT_CWD='$PWD'" "$SSH_ARGS"; then
  ok "client project register forwards actor and cwd"
else
  fail "client project register routing is incomplete"
fi

printf '%s\n' \
  '{"id":"ao-cli","status":"in_progress","assignee":"private-actor","metadata":{}}' \
  >"$STATE"
rm -f "$SSH_ARGS"
RC=$(run_rc client_env \
  AGENTOPS_ACTOR=route-actor \
  AO_WORKER='gpt-5/codex@server.local' \
  "$CLIENT_WRAPPER" claim ao-cli)
expect_rc 0 "$RC" "client claim routes with actor"
if grep -Fq "AGENTOPS_ACTOR='route-actor'" "$SSH_ARGS" &&
   grep -Fq "AO_WORKER='gpt-5/codex@server.local'" "$SSH_ARGS" &&
   grep -Fq "'claim'" "$SSH_ARGS"; then
  ok "client claim forwards actor and AO_WORKER"
else
  fail "client claim routing is incomplete"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env \
  AGENTOPS_ACTOR=private-actor \
  AO_OWNER='deepseek-flash/opencode@client-a.local' \
  AGENTOPS_SESSION=private-session \
  "$CLIENT_WRAPPER" private ao-cli)
expect_rc 0 "$RC" "client private routes with actor"
if grep -Fq "AGENTOPS_ACTOR='private-actor'" "$SSH_ARGS" &&
   grep -Fq "'private'" "$SSH_ARGS" &&
   grep -Fq "AO_OWNER='deepseek-flash/opencode@client-a.local'" "$SSH_ARGS" &&
   ! grep -Fq "worker_session=private-session" "$SSH_ARGS"; then
  ok "client private routes actor and metadata through SSH"
else
  fail "client private routing is incomplete"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env \
  AGENTOPS_ACTOR=route-actor \
  "$CLIENT_WRAPPER" release ao-cli --reason 'release from client')
expect_rc 0 "$RC" "client release routes with actor"
if grep -Fq "AGENTOPS_ACTOR='route-actor'" "$SSH_ARGS" &&
   grep -Fq "'release'" "$SSH_ARGS" &&
   grep -Fq "'--reason'" "$SSH_ARGS"; then
  ok "client release forwards command and reason"
else
  fail "client release routing is incomplete"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" web status --json)
expect_rc 2 "$RC" "local web status does not require actor"
if [ ! -e "$SSH_ARGS" ] && grep -q 'no local access profile' "$TMP/output"; then
  ok "local web command stays on the client"
else
  fail "local web command did not stay on the client"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" \
  web serve --read-listen 127.0.0.1:8787 --write-listen 127.0.0.1:8788)
expect_rc 0 "$RC" "client web serve routes to authority"
if grep -Fq "'web'" "$SSH_ARGS" &&
   grep -Fq "'serve'" "$SSH_ARGS" &&
   ! grep -Fq "AGENTOPS_ACTOR=" "$SSH_ARGS"; then
  ok "client web serve routes without actor"
else
  fail "client web serve routing is incorrect"
fi

rm -f "$SSH_ARGS"
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" update ao-cli --claim)
expect_rc 0 "$RC" "client write derives the configured role actor"
if grep -Fq "AGENTOPS_ACTOR='$FALLBACK_ACTOR'" "$SSH_ARGS"; then
  ok "client write forwards the derived actor"
else
  fail "client write did not forward the derived actor"
fi

echo "== D: XDG and fallback config resolution =="
RC=$(run_rc client_env -u AGENTOPS_ACTOR "$CLIENT_WRAPPER" \
  authority-route authority.example)
expect_rc 0 "$RC" "authority-route works without actor"
if [ "$(sed -n 's/^ssh_host=//p' "$CLIENT/config/agentops.conf")" = authority.example ] &&
   grep -Fq 'role=client' "$CLIENT/config/agentops.conf" &&
   grep -Fq 'remote_repo=/srv/agent-ops' "$CLIENT/config/agentops.conf"; then
  ok "authority-route changes only ssh_host"
else
  fail "authority-route did not update only ssh_host"
fi

XDG_HOME="$TMP/xdg-home"
mkdir -p "$XDG_HOME/scripts" "$XDG_HOME/.config/agent-ops"
cp "$WRAPPER" "$XDG_HOME/scripts/agentops_bd.sh"
cat >"$XDG_HOME/.config/agent-ops/agentops.conf" <<'EOF'
role=authority
EOF
RC=$(run_rc env -u AGENTOPS_ACTOR -u AGENTOPS_CONFIG \
  HOME="$XDG_HOME" "$XDG_HOME/scripts/agentops_bd.sh" role)
expect_rc 0 "$RC" "wrapper reads the XDG config"
if [ "$(cat "$TMP/output")" = authority ]; then
  ok "XDG config supplies authority role"
else
  fail "XDG config was not selected"
fi

cat >"$TMP/env-config" <<'EOF'
role=authority
EOF
RC=$(run_rc env -u AGENTOPS_ACTOR \
  HOME="$XDG_HOME" \
  AGENTOPS_CONFIG="$TMP/env-config" \
  "$XDG_HOME/scripts/agentops_bd.sh" role)
expect_rc 0 "$RC" "env override works"
if [ "$(cat "$TMP/output")" = authority ]; then
  ok "environment config wins over XDG"
else
  fail "environment config did not override XDG"
fi

AUTO_HOME="$TMP/auto-home"
mkdir -p "$AUTO_HOME/scripts"
cp "$WRAPPER" "$AUTO_HOME/scripts/agentops_bd.sh"
RC=$(run_rc env -u AGENTOPS_ACTOR -u AGENTOPS_CONFIG \
  HOME="$AUTO_HOME" "$AUTO_HOME/scripts/agentops_bd.sh" role)
expect_rc 0 "$RC" "no-config auto-detection works"
if [ "$(cat "$TMP/output")" = client ]; then
  ok "missing config and database defaults to client"
else
  fail "missing config did not default to client"
fi

printf '\ncli_cases: PASS=%s FAIL=%s\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
