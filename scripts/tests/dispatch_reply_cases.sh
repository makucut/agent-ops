#!/usr/bin/env bash
# Offline behavior tests for the worker registry, registry dispatch, and reply channel.
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
WRAPPER="$ROOT/scripts/agentops_bd.sh"
HELPER="$ROOT/scripts/agentops_workers.py"
REAL_PYTHON=$(command -v python3)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/agentops-dispatch.XXXXXX")
TMP=$(cd "$TMP" && pwd)
BIN="$TMP/bin"
AUTH="$TMP/authority"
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

run_rc() { # command...
  "$@" >"$TMP/output" 2>&1
  printf '%s' "$?"
}

contains() { # file label fixed-string
  if grep -Fq -- "$3" "$1"; then
    ok "$2"
  else
    fail "$2 (missing: $3)"
    sed 's/^/       /' "$1" | tail -20
  fi
}

mkdir -p "$BIN" "$AUTH/scripts" "$AUTH/config" "$AUTH/.beads"
cp "$WRAPPER" "$AUTH/scripts/agentops_bd.sh"
cp "$HELPER" "$AUTH/scripts/agentops_workers.py"
cp "$ROOT/scripts/agentops_worker_tiers.py" "$AUTH/scripts/agentops_worker_tiers.py"
cp "$ROOT/scripts/agentops_route_vault.py" "$AUTH/scripts/agentops_route_vault.py"
cp "$ROOT/scripts/agentops_show.py" "$AUTH/scripts/agentops_show.py"
cp "$ROOT/scripts/handoff_submit_check.py" "$AUTH/scripts/handoff_submit_check.py"
chmod +x "$AUTH/scripts/agentops_bd.sh" "$AUTH/scripts/agentops_workers.py"

cat >"$AUTH/config/agentops.conf" <<'EOF'
role=authority
EOF

cat >"$BIN/bd" <<'FAKE_BD_EOF'
#!/usr/bin/env bash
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
  update)
    ;;
  comment)
    {
      printf -- '---COMMENT---\n'
      cat
    } >>"$FAKE_COMMENTS"
    ;;
  *)
    exit 98
    ;;
esac
FAKE_BD_EOF
chmod +x "$BIN/bd"

cat >"$BIN/python" <<FAKE_PYTHON_EOF
#!/bin/sh
if [ "\${1:-}" = "$AUTH/scripts/agentops_task_view.py" ]; then
  exit 0
fi
exec "$REAL_PYTHON" "\$@"
FAKE_PYTHON_EOF
chmod +x "$BIN/python"

cat >"$BIN/mock-worker" <<'MOCK_WORKER_EOF'
#!/bin/sh
printf 'args=' >>"$WORKER_LOG"
printf '%s\n' "$*" >>"$WORKER_LOG"
echo ack
MOCK_WORKER_EOF
chmod +x "$BIN/mock-worker"

cat >"$BIN/mock-slow-worker" <<MOCK_SLOW_WORKER_EOF
#!/bin/sh
exec "$REAL_PYTHON" -c 'import time; time.sleep(1)'
MOCK_SLOW_WORKER_EOF
chmod +x "$BIN/mock-slow-worker"

cat >"$BIN/mock-async-worker" <<MOCK_ASYNC_WORKER_EOF
#!/bin/sh
printf 'async-started\n' >>"\$WORKER_LOG"
exec "$REAL_PYTHON" -c 'import time; time.sleep(2)'
MOCK_ASYNC_WORKER_EOF
chmod +x "$BIN/mock-async-worker"

cat >"$BIN/mock-opencode" <<'MOCK_OPENCODE_EOF'
#!/bin/sh
printf '%s\n' "$*" >>"$OPENCODE_LOG"
echo opencode-ack
MOCK_OPENCODE_EOF
chmod +x "$BIN/mock-opencode"

cat >"$BIN/mock-codex" <<'MOCK_CODEX_EOF'
#!/bin/sh
printf '%s\n' "$*" >>"$CODEX_LOG"
echo codex-ack
MOCK_CODEX_EOF
chmod +x "$BIN/mock-codex"

cat >"$BIN/ssh" <<'MOCK_SSH_EOF'
#!/bin/sh
exit "${AGENTOPS_TEST_SSH_RC:-0}"
MOCK_SSH_EOF
chmod +x "$BIN/ssh"

AUTH_WRAPPER="$AUTH/scripts/agentops_bd.sh"
STATE="$TMP/state.json"
BD_LOG="$TMP/bd.log"
COMMENTS="$TMP/comments.txt"
WORKER_LOG="$TMP/worker.log"
OPENCODE_LOG="$TMP/opencode.log"
CODEX_LOG="$TMP/codex.log"
WORKERS_HOME="$TMP/worker-home"
WORKERS_CONFIG="$WORKERS_HOME/.config/agent-ops/agentops-workers.json"
SETUP_CONF="$WORKERS_HOME/.config/agent-ops/agentops.conf"
export REAL_PYTHON

reset_fixtures() { # status assignee metadata-json
  mkdir -p "$WORKERS_HOME/.config/agent-ops"
  : >"$BD_LOG"
  : >"$COMMENTS"
  : >"$WORKER_LOG"
  : >"$OPENCODE_LOG"
  : >"$CODEX_LOG"
  : >"$WORKERS_CONFIG"
  "$REAL_PYTHON" - "$STATE" "$1" "$2" "$3" <<'STATE_PY_EOF'
import json
import sys

path, status, assignee, metadata = sys.argv[1:]
with open(path, "w", encoding="utf-8") as handle:
    json.dump(
        {
            "id": "ao-x",
            "status": status,
            "assignee": assignee,
            "metadata": json.loads(metadata),
        },
        handle,
    )
STATE_PY_EOF
}

noauth_env() {
  env -u AGENTOPS_ACTOR \
    AGENTOPS_CONFIG= \
    AGENTOPS_CONFIG= \
    AGENTOPS_BD_BIN="$BIN/bd" \
    AGENTOPS_PYTHON_BIN="$BIN/python" \
    AGENTOPS_REDACT_SESSIONS=0 \
    AGENTOPS_ROUTE_VAULT="$TMP/route-vault.json" \
    AGENTOPS_WORKERS_CONFIG="$WORKERS_CONFIG" \
    FAKE_BD_LOG="$BD_LOG" \
    FAKE_COMMENTS="$COMMENTS" \
    FAKE_STATE="$STATE" \
    PATH="$BIN:/usr/bin:/bin:/usr/sbin:/sbin" \
    "$@"
}

auth_env() {
  env \
    HOME="$WORKERS_HOME" \
    AGENTOPS_ACTOR="${AGENTOPS_ACTOR:-coord-actor}" \
    AGENTOPS_BD_BIN="$BIN/bd" \
    AGENTOPS_PYTHON_BIN="$BIN/python" \
    AGENTOPS_REDACT_SESSIONS=0 \
    AGENTOPS_ROUTE_VAULT="$TMP/route-vault.json" \
    AGENTOPS_WORKERS_CONFIG="$WORKERS_CONFIG" \
    AGENTOPS_OPENCODE_BIN="$BIN/mock-opencode" \
    AGENTOPS_CODEX_BIN="$BIN/mock-codex" \
    AGENTOPS_SESSION="${AGENTOPS_SESSION:-}" \
    FAKE_BD_LOG="$BD_LOG" \
    FAKE_COMMENTS="$COMMENTS" \
    FAKE_STATE="$STATE" \
    WORKER_LOG="$WORKER_LOG" \
    OPENCODE_LOG="$OPENCODE_LOG" \
    CODEX_LOG="$CODEX_LOG" \
    PATH="$BIN:/usr/bin:/bin:/usr/sbin:/sbin" \
    "$@"
}

echo "== workers registry =="
reset_fixtures open "" '{}'
RC=$(run_rc noauth_env "$AUTH_WRAPPER" workers list)
expect_rc 0 "$RC" "empty registry lists without an actor"
if [ "$(cat "$TMP/output")" = "no workers configured" ]; then
  ok "empty registry reports no workers configured"
else
  fail "empty registry output is wrong"
fi

RC=$(run_rc auth_env "$AUTH_WRAPPER" workers add \
  test/deepseek-flash@test.local \
  --command "$BIN/mock-worker" \
  --model test/deepseek-flash \
  --client deepseek-flash \
  --machine test.local)
expect_rc 0 "$RC" "workers add writes the registry"
if "$REAL_PYTHON" - "$WORKERS_CONFIG" <<'REGISTRY_PY_EOF'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    row = json.load(handle)["workers"]["test/deepseek-flash@test.local"]
raise SystemExit(0 if row["enabled"] is True and row["command"].endswith("mock-worker") else 1)
REGISTRY_PY_EOF
then
  ok "added worker is enabled and stores the command"
else
  fail "added worker data is wrong"
fi
if [ -f "$WORKERS_CONFIG" ] && [ ! -e "$AUTH/config/agentops-workers.json" ]; then
  ok "worker registry resolves from the XDG directory"
else
  fail "worker registry did not use the XDG directory"
fi

RC=$(run_rc auth_env "$AUTH_WRAPPER" workers list)
expect_rc 0 "$RC" "workers list succeeds after add"
contains "$TMP/output" "worker list shows an enabled worker" "✓ test/deepseek-flash@test.local"

RC=$(run_rc auth_env "$AUTH_WRAPPER" workers disable \
  test/deepseek-flash@test.local --reason 'quota exceeded')
expect_rc 0 "$RC" "workers disable succeeds"
RC=$(run_rc auth_env "$AUTH_WRAPPER" workers list)
expect_rc 0 "$RC" "workers list succeeds after disable"
contains "$TMP/output" "disabled worker shows its reason" \
  "✗ test/deepseek-flash@test.local  (disabled: quota exceeded)"

RC=$(run_rc auth_env "$AUTH_WRAPPER" workers enable test/deepseek-flash@test.local)
expect_rc 0 "$RC" "workers enable succeeds"
RC=$(run_rc auth_env "$AUTH_WRAPPER" workers list)
expect_rc 0 "$RC" "workers list succeeds after enable"
contains "$TMP/output" "enabled worker returns to the enabled list" \
  "✓ test/deepseek-flash@test.local"

echo "== dispatch classifications =="
reset_fixtures open "private-actor" \
  '{"kind":"private","owner":"private-agent","worker":"private-agent"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=private-actor \
  "$AUTH_WRAPPER" dispatch ao-x --worker test/deepseek-flash@test.local)
expect_rc 0 "$RC" "private dispatch is an informational refusal"
contains "$TMP/output" "private refusal message is clear" \
  "private task is your own business, can't auto dispatch to another agent"
if [ ! -s "$COMMENTS" ] && [ ! -s "$WORKER_LOG" ]; then
  ok "private dispatch writes no comment and runs no worker"
else
  fail "private dispatch produced an automation side effect"
fi

reset_fixtures open "owner-actor" '{"kind":"task","owner":"owner-agent"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=owner-actor \
  "$AUTH_WRAPPER" dispatch ao-x --worker test/deepseek-flash@test.local)
expect_rc 0 "$RC" "standalone dispatch is an informational refusal"
contains "$TMP/output" "standalone refusal message is clear" \
  "standalone task cannot be auto dispatched; create a main task and subtask first"
if [ ! -s "$COMMENTS" ] && [ ! -s "$WORKER_LOG" ]; then
  ok "standalone dispatch writes no comment and runs no worker"
else
  fail "standalone dispatch produced an automation side effect"
fi

reset_fixtures open "coord-actor" \
  '{"kind":"subtask","owner":"coord/deepseek-flash@test.local","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor","project":"demo","allow":"scripts/","accept":"true | rc=0"}'
auth_env "$AUTH_WRAPPER" workers add \
  test/deepseek-flash@test.local \
  --command "$BIN/mock-worker" >/dev/null
RC=$(run_rc auth_env AGENTOPS_SESSION=coord-session \
  "$AUTH_WRAPPER" dispatch ao-x \
  --worker test/deepseek-flash@test.local \
  --session worker-session)
expect_rc 0 "$RC" "subtask dispatch runs the enabled worker"
contains "$WORKER_LOG" "worker receives task ID and instruction" \
  "Task ID: ao-x. Read the dispatch comment and execute."
contains "$WORKER_LOG" "worker receives the registry session" "--session worker-session"
contains "$COMMENTS" "dispatch comment records the worker" "worker: test/deepseek-flash@test.local"
contains "$COMMENTS" "dispatch audit records success" "dispatch_rc: 0"
if grep -q 'worker_route_id=rt_' "$BD_LOG" &&
   grep -q 'coordinator_route_id=rt_' "$BD_LOG" &&
   ! grep -q 'worker_session=worker-session' "$BD_LOG" &&
   ! grep -q 'coordinator_session=coord-session' "$BD_LOG"; then
  ok "dispatch stores worker and coordinator routes separately"
else
  fail "dispatch route metadata is incomplete"
fi

reset_fixtures open "coord-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor"}'
auth_env "$AUTH_WRAPPER" workers add \
  test/deepseek-flash@test.local \
  --command "$BIN/mock-worker" >/dev/null
auth_env "$AUTH_WRAPPER" workers disable \
  test/deepseek-flash@test.local --reason 'quota exceeded' >/dev/null
RC=$(run_rc auth_env "$AUTH_WRAPPER" dispatch ao-x \
  --worker test/deepseek-flash@test.local)
expect_rc 1 "$RC" "disabled worker dispatch fails"
contains "$TMP/output" "disabled dispatch exposes the reason" "worker disabled: quota exceeded"
if [ ! -s "$COMMENTS" ] && [ ! -s "$WORKER_LOG" ]; then
  ok "disabled dispatch writes no comment and runs no worker"
else
  fail "disabled dispatch produced an automation side effect"
fi

echo "== dispatch timeout and async mode =="
if "$REAL_PYTHON" - "$HELPER" <<'DISPATCH_DEFAULT_PY_EOF'
import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(sys.argv[1]))
spec = importlib.util.spec_from_file_location("agentops_workers", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
args = module.build_parser().parse_args(
    ["dispatch", "ao-x", "--worker", "test/model@machine"]
)
assert args.timeout is None
assert module.DEFAULT_DISPATCH_TIMEOUT == 300.0
DISPATCH_DEFAULT_PY_EOF
then
  ok "dispatch default timeout is 300 seconds"
else
  fail "dispatch default timeout is not 300 seconds"
fi

reset_fixtures open "coord-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor"}'
RC=$(run_rc auth_env "$AUTH_WRAPPER" dispatch ao-x \
  --worker test/deepseek-flash@test.local \
  --timeout 0)
expect_rc 1 "$RC" "dispatch rejects a zero timeout"
contains "$TMP/output" "zero timeout is rejected" \
  "--timeout must be greater than zero"
if [ ! -s "$COMMENTS" ]; then
  ok "zero timeout writes no dispatch comment"
else
  fail "zero timeout produced a dispatch comment"
fi

reset_fixtures open "coord-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor"}'
auth_env "$AUTH_WRAPPER" workers add \
  test/deepseek-flash@test.local \
  --command "$BIN/mock-slow-worker" >/dev/null
RC=$(run_rc auth_env "$AUTH_WRAPPER" dispatch ao-x \
  --worker test/deepseek-flash@test.local \
  --timeout 0.01)
expect_rc 1 "$RC" "custom timeout stops a slow worker"
contains "$TMP/output" "slow worker timeout is reported" "worker command timed out"
contains "$COMMENTS" "timeout audit records rc 124" "dispatch_rc: 124"

reset_fixtures open "coord-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor"}'
auth_env "$AUTH_WRAPPER" workers add \
  test/deepseek-flash@test.local \
  --command "$BIN/mock-async-worker" >/dev/null
START=$("$REAL_PYTHON" -c 'import time; print(time.monotonic())')
RC=$(run_rc auth_env "$AUTH_WRAPPER" dispatch ao-x \
  --worker test/deepseek-flash@test.local \
  --async)
END=$("$REAL_PYTHON" -c 'import time; print(time.monotonic())')
ELAPSED=$("$REAL_PYTHON" - "$START" "$END" <<'ELAPSED_PY_EOF'
import sys
print(float(sys.argv[2]) - float(sys.argv[1]))
ELAPSED_PY_EOF
)
expect_rc 0 "$RC" "async dispatch returns immediately"
if "$REAL_PYTHON" - "$ELAPSED" <<'ELAPSED_ASSERT_PY_EOF'
import sys
raise SystemExit(0 if float(sys.argv[1]) < 1 else 1)
ELAPSED_ASSERT_PY_EOF
then
  ok "async dispatch does not wait for a two-second worker"
else
  fail "async dispatch waited for the worker (elapsed=$ELAPSED)"
fi
attempt=0
while ! grep -Fq 'async-started' "$WORKER_LOG" && [ "$attempt" -lt 20 ]; do
  sleep 0.05
  attempt=$((attempt + 1))
done
if grep -Fq 'async-started' "$WORKER_LOG"; then
  ok "async worker was started"
else
  fail "async worker was not started"
fi
if ! grep -Fq 'dispatch_rc:' "$COMMENTS"; then
  ok "async dispatch writes no completion audit"
else
  fail "async dispatch wrote a completion audit"
fi
contains "$TMP/output" "async dispatch reports its mode" "asynchronously"

echo "== reply channel =="
reset_fixtures open "worker-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor","coordinator_session":"coord-session","coordinator_client":"opencode","worker":"worker/deepseek-flash@test.local","worker_actor":"worker-actor","worker_session":"worker-session","worker_client":"opencode"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=worker-actor \
  "$AUTH_WRAPPER" reply ao-x --message ack)
expect_rc 0 "$RC" "participant reply succeeds"
contains "$OPENCODE_LOG" "reply is delivered to the coordinator session" \
  "run --session coord-session ao-x"
contains "$COMMENTS" "reply audit records sender and recipient" \
  "reply_from: worker"
contains "$COMMENTS" "reply audit records the message" "message: ack"
contains "$COMMENTS" "successful reply is marked delivered" "delivered: yes"

reset_fixtures open "claimed-actor" \
  '{"kind":"task","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor","coordinator_session":"coord-session","coordinator_client":"opencode","worker":"worker/deepseek-flash@test.local"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=claimed-actor \
  "$AUTH_WRAPPER" reply ao-x --message "legacy claim fallback")
expect_rc 0 "$RC" "assignee fallback fixes legacy claim without worker_actor"
contains "$COMMENTS" "legacy claim reply is from worker" "reply_from: worker"
contains "$COMMENTS" "legacy claim reply carries the message" \
  "message: legacy claim fallback"

reset_fixtures open "coord-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor","coordinator_session":"coord-session","coordinator_client":"opencode","worker":"worker/deepseek-flash@test.local","worker_actor":"worker-actor","worker_session":"worker-session","worker_client":"opencode"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=coord-actor \
  "$AUTH_WRAPPER" reply ao-x --message "coordinator priority")
expect_rc 0 "$RC" "explicit coordinator route wins over assignee fallback"
contains "$COMMENTS" "coordinator priority keeps sender coordinator" \
  "reply_from: coordinator"
contains "$OPENCODE_LOG" "coordinator priority targets the worker session" \
  "run --session worker-session ao-x"

reset_fixtures open "coord-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor","coordinator_session":"coord-session","coordinator_client":"codex","worker":"worker/deepseek-flash@test.local","worker_actor":"worker-actor","worker_session":"worker-thread","worker_client":"codex"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=coord-actor \
  "$AUTH_WRAPPER" reply ao-x --message "codex wake-up")
expect_rc 0 "$RC" "codex reply is queued"
contains "$CODEX_LOG" "codex reply queues the task ID" \
  "queue --thread worker-thread --message ao-x"
contains "$COMMENTS" "codex reply records the adapter" \
  "delivery_adapter: codex"
contains "$COMMENTS" "codex reply is marked delivered" "delivered: yes"

reset_fixtures open "worker-actor" \
  '{"kind":"subtask","coordinator":"coordinator-session-20261211-makucut","coordinator_actor":"coord-actor","coordinator_session":"coord-session","coordinator_client":"codex","worker":"antigravity/creative-engine@this-machine","worker_actor":"worker-actor","worker_client":"creative-engine","worker_session":"agy-session"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=worker-actor \
  "$AUTH_WRAPPER" reply ao-x --message "legacy antigravity signature")
expect_rc 0 "$RC" "antigravity reply infers model adapter"
contains "$CODEX_LOG" "legacy antigravity signature wakes coordinator" \
  "queue --thread coord-session --message ao-x"

reset_fixtures open "worker-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor","coordinator_session":"coord-session","coordinator_client":"codex","worker":"worker/deepseek-flash@test.local","worker_actor":"worker-actor","worker_session":"worker-thread","worker_client":"codex"}'
printf 'state: running\nissue: CI is queued\n\nnext: verify after CI\n' |
  run_rc auth_env AGENTOPS_ACTOR=worker-actor \
    "$AUTH_WRAPPER" reply ao-x --stdin
expect_rc 0 "$RC" "stdin reply preserves multiline content"
contains "$CODEX_LOG" "stdin reply sends only the task ID" \
  "queue --thread coord-session --message ao-x"
if ! grep -Fq 'CI is queued' "$CODEX_LOG"; then
  ok "stdin reply does not deliver content to the session"
else
  fail "stdin reply delivered full content to the session"
fi
contains "$COMMENTS" "stdin reply records multiline content" "message: |"
contains "$COMMENTS" "stdin reply preserves content lines" \
  "  state: running"
contains "$COMMENTS" "stdin reply preserves content lines after a blank line" \
  "  next: verify after CI"
contains "$COMMENTS" "stdin reply is machine-authored" "human-decision: false"
contains "$COMMENTS" "stdin reply is delivered" "delivered: yes"

reset_fixtures open "worker-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor","coordinator_session":"coord-session","coordinator_client":"codex","worker":"worker/deepseek-flash@test.local","worker_actor":"worker-actor","worker_session":"worker-thread","worker_client":"codex"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=worker-actor \
  "$AUTH_WRAPPER" reply ao-x --stdin </dev/null)
expect_rc 2 "$RC" "empty stdin reply is rejected"
if [ ! -s "$COMMENTS" ] && [ ! -s "$CODEX_LOG" ]; then
  ok "empty stdin reply writes nothing"
else
  fail "empty stdin reply wrote evidence or delivered a wake-up"
fi

RC=$(run_rc auth_env AGENTOPS_ACTOR=worker-actor \
  "$AUTH_WRAPPER" reply ao-x --message ack --stdin)
expect_rc 2 "$RC" "message and stdin are mutually exclusive"
if [ ! -s "$COMMENTS" ] && [ ! -s "$CODEX_LOG" ]; then
  ok "ambiguous reply input writes nothing"
else
  fail "ambiguous reply input wrote evidence or delivered a wake-up"
fi

reset_fixtures open "coord-actor" \
  '{"kind":"subtask","coordinator":"coord/deepseek-flash@test.local","coordinator_actor":"coord-actor","coordinator_session":"coord-session","coordinator_client":"codex","worker":"worker/deepseek-flash@test.local","worker_actor":"worker-actor","worker_client":"codex"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=coord-actor \
  "$AUTH_WRAPPER" reply ao-x --message "missing route")
expect_rc 0 "$RC" "missing reply route remains pollable"
contains "$COMMENTS" "missing reply route is actionable" \
  "delivery_note: no worker_session route"
contains "$COMMENTS" "missing reply route is not marked delivered" "delivered: no"

reset_fixtures closed "worker-actor" \
  '{"worker":"worker/deepseek-flash@test.local","worker_actor":"worker-actor"}'
RC=$(run_rc env \
  HOME="$WORKERS_HOME" \
  AGENTOPS_ACTOR=worker-actor \
  AGENTOPS_CONFIG= \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_PYTHON_BIN="$BIN/python" \
  FAKE_BD_LOG="$BD_LOG" \
  FAKE_COMMENTS="$COMMENTS" \
  FAKE_STATE="$STATE" \
  "$AUTH_WRAPPER" reply ao-x --message ack)
expect_rc 1 "$RC" "closed task reply is refused"
contains "$TMP/output" "closed task closes the channel" "channel closed (task closed)"
if [ ! -s "$COMMENTS" ]; then
  ok "closed task reply writes no comment"
else
  fail "closed task reply wrote a comment"
fi

reset_fixtures open "someone-else" \
  '{"kind":"task","coordinator":"coord/deepseek-flash@test.local","worker":"worker/deepseek-flash@test.local"}'
RC=$(run_rc auth_env AGENTOPS_ACTOR=other-actor \
  "$AUTH_WRAPPER" reply ao-x --message ack)
expect_rc 1 "$RC" "non-participant reply is refused"
contains "$TMP/output" "non-participant refusal is clear" \
  "you are not a participant on this task"
if [ ! -s "$COMMENTS" ]; then
  ok "non-participant reply writes no comment"
else
  fail "non-participant reply wrote a comment"
fi

echo "== ao config setup =="
"$REAL_PYTHON" - "$SETUP_CONF" "$WORKERS_CONFIG" <<'CLEAN_CONFIG_PY_EOF'
import os
import sys

for path in sys.argv[1:]:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
CLEAN_CONFIG_PY_EOF

RC=$(run_rc auth_env "$AUTH_WRAPPER" config \
  --role coordinator --ssh-host test-host)
expect_rc 0 "$RC" "coordinator config writes without prompts"
contains "$SETUP_CONF" "coordinator config records its role" "role=coordinator"
contains "$SETUP_CONF" "coordinator config records the SSH host" "ssh_host=test-host"
contains "$SETUP_CONF" "coordinator config records the default repository" \
  "remote_repo=~/agent-ops"
if "$REAL_PYTHON" - "$WORKERS_CONFIG" <<'EMPTY_REGISTRY_PY_EOF'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)
raise SystemExit(0 if data == {"workers": {}} else 1)
EMPTY_REGISTRY_PY_EOF
then
  ok "coordinator config writes an empty worker registry"
else
  fail "coordinator config worker registry is wrong"
fi

RC=$(run_rc auth_env "$AUTH_WRAPPER" config \
  --role worker --overwrite)
expect_rc 0 "$RC" "worker config writes without SSH prompts"
contains "$SETUP_CONF" "worker config records its role" "role=worker"
if ! grep -q '^ssh_host=' "$SETUP_CONF" &&
   ! grep -q '^remote_repo=' "$SETUP_CONF"; then
  ok "worker config omits authority connection fields"
else
  fail "worker config includes authority-only fields"
fi

RC=$(run_rc auth_env "$AUTH_WRAPPER" config \
  --role worker --overwrite \
  --workers 'opencode/test-model@machine')
expect_rc 0 "$RC" "opencode worker command is generated"
if "$REAL_PYTHON" - "$WORKERS_CONFIG" <<'OPENCODE_REGISTRY_PY_EOF'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    row = json.load(handle)["workers"]["opencode/test-model@machine"]
raise SystemExit(
    0 if row["command"] == "opencode run --model alibaba-cn/test-model" else 1
)
OPENCODE_REGISTRY_PY_EOF
then
  ok "opencode setup auto-generates its CLI command"
else
  fail "opencode worker command was not generated"
fi

RC=$(run_rc auth_env "$AUTH_WRAPPER" config \
  --role worker --overwrite \
  --workers 'test/model@machine' \
  --command 'custom worker command')
expect_rc 0 "$RC" "custom worker command is accepted"
if "$REAL_PYTHON" - "$WORKERS_CONFIG" <<'CUSTOM_REGISTRY_PY_EOF'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    row = json.load(handle)["workers"]["test/model@machine"]
raise SystemExit(0 if row["command"] == "custom worker command" else 1)
CUSTOM_REGISTRY_PY_EOF
then
  ok "custom worker command is stored in the registry"
else
  fail "custom worker command was not stored"
fi

RC=$(run_rc auth_env "$AUTH_WRAPPER" config \
  --role coordinator --overwrite)
expect_rc 1 "$RC" "coordinator setup rejects a missing SSH host"
contains "$TMP/output" "missing SSH host is rejected" \
  "coordinator setup requires --ssh-host"

RC=$(run_rc auth_env "$AUTH_WRAPPER" config \
  --role worker --overwrite \
  --workers 'invalid-signature')
expect_rc 1 "$RC" "config rejects an invalid worker signature"
contains "$TMP/output" "invalid worker signature is rejected" \
  "worker signature must look like model/client@machine"

RC=$(run_rc auth_env "$AUTH_WRAPPER" config \
  --role worker --overwrite \
  --workers 'test/model@machine')
expect_rc 1 "$RC" "non-opencode worker requires a command"
contains "$TMP/output" "missing non-opencode command is rejected" \
  "needs --command or an interactive command"

run_config_rc() { # input command...
  input=$1
  shift
  printf '%b\n' "$input" | "$@" >"$TMP/output" 2>&1
  printf '%s' "$?"
}

RC=$(run_config_rc 'n' auth_env "$AUTH_WRAPPER" config)
expect_rc 0 "$RC" "overwrite prompt accepts no"
contains "$TMP/output" "overwrite prompt is shown" "overwrite? [y/N]:"
contains "$TMP/output" "declined overwrite cancels setup" "Setup cancelled."
contains "$SETUP_CONF" "declined overwrite preserves worker role" "role=worker"

RC=$(run_config_rc 'y\n1\ntest-host\n\n' \
  auth_env "$AUTH_WRAPPER" config)
expect_rc 0 "$RC" "overwrite prompt accepts yes and completes setup"
contains "$SETUP_CONF" "accepted overwrite writes coordinator role" \
  "role=coordinator"
contains "$TMP/output" "accepted overwrite completes setup" \
  'Setup complete. Run `ao workers list` to verify.'

printf '\ndispatch/reply cases: PASS=%s FAIL=%s\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
