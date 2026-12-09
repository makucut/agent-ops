#!/usr/bin/env bash
# Verify that installation links one skill and one command to the checkout.
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
tmp_base=${TMPDIR:-/tmp}
tmp_base=${tmp_base%/}
TMP=$(mktemp -d "$tmp_base/agentops-install.XXXXXX")
HOME_DIR="$TMP/home"
FIXTURE="$TMP/checkout"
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
}

expect_link() { # path expected label
  if [ -L "$1" ] && [ "$(readlink "$1")" = "$2" ]; then
    ok "$3"
  else
    fail "$3"
  fi
}

mkdir -p "$FIXTURE/config" "$HOME_DIR/.codex/skills/agent-ops" "$BIN"
cp "$ROOT/AGENTS.md" "$ROOT/INSTALL.md" "$ROOT/FIRST_RUN.md" "$FIXTURE/"
cp "$ROOT/config/agentops.conf.example" "$FIXTURE/config/"
cp -R "$ROOT/scripts" "$ROOT/deploy" "$FIXTURE/"
mkdir -p "$FIXTURE/skills"
cp -R "$ROOT/skills/." "$FIXTURE/skills/"

cat >"$BIN/uname" <<'SH'
#!/bin/sh
printf '%s\n' Linux
SH
chmod +x "$BIN/uname"

printf '%s\n' stale >"$HOME_DIR/.codex/skills/agent-ops/SKILL.md"
printf '%s\n' custom-global >"$HOME_DIR/.codex/AGENTS.md"

run_install() {
  skill_selection=${1:-both}
  HOME="$HOME_DIR" \
  PATH="$BIN:$PATH" \
  AGENTOPS_CONFIG= \
  AGENTOPS_SKILLS_DIR="$HOME_DIR/.codex/skills" \
    sh "$FIXTURE/deploy/install.sh" \
      --role "$skill_selection" \
      --client --ssh-host agent-ops-server >"$TMP/install.out" 2>&1
}

run_authority_install() {
  HOME="$HOME_DIR" \
  PATH="$BIN:$PATH" \
  AGENTOPS_CONFIG= \
  AGENTOPS_BD_BIN="$BIN/bd" \
  AGENTOPS_SKILLS_DIR="$HOME_DIR/.codex/skills" \
    sh "$FIXTURE/deploy/install.sh" \
      --authority >"$TMP/authority-install.out" 2>&1
}

if run_install; then
  ok "client install exits 0"
else
  fail "client install exits nonzero"
  sed 's/^/       /' "$TMP/install.out"
fi

if grep -Fq 'FIRST_RUN.md' "$TMP/install.out"; then
  ok "client install points the agent to the first-run guide"
else
  fail "client install does not mention FIRST_RUN.md"
fi

expect_link "$HOME_DIR/.codex/skills/agent-ops" "$FIXTURE/skills/agent-ops/SKILL.md" \
  "universal skill links to its checkout source"
expect_link "$HOME_DIR/.codex/skills/agent-dispatch" \
  "$FIXTURE/skills/agent-dispatch/SKILL.md" \
  "default install links dispatch skill"
expect_link "$HOME_DIR/.codex/skills/agent-worker" \
  "$FIXTURE/skills/agent-worker/SKILL.md" \
  "default install links worker skill"
expect_link "$HOME_DIR/.local/bin/ao" "$FIXTURE/scripts/agentops_bd.sh" \
  "ao links directly to the checkout wrapper"
if [ ! -e "$HOME_DIR/.codex/skills/beads" ] &&
   [ ! -L "$HOME_DIR/.codex/skills/beads" ]; then
  ok "installer does not create a second beads skill"
else
  fail "installer created a second beads skill"
fi

if [ -f "$HOME_DIR/.codex/AGENTS.md" ] &&
   [ "$(cat "$HOME_DIR/.codex/AGENTS.md")" = custom-global ]; then
  ok "existing personal rules remain unchanged"
else
  fail "existing personal rules were overwritten"
fi

XDG_CONF="$HOME_DIR/.config/agent-ops/agentops.conf"
if [ -f "$XDG_CONF" ] &&
   grep -Fxq 'role=client' "$XDG_CONF" &&
   grep -Fxq 'ssh_host=agent-ops-server' "$XDG_CONF" &&
   [ ! -e "$FIXTURE/config/agentops.conf" ]; then
  ok "installer writes machine-local client configuration under XDG"
else
  fail "client configuration is missing or written to the checkout"
fi

printf '\nlocal-change\n' >>"$FIXTURE/skills/agent-ops/SKILL.md"
if grep -Fq 'local-change' "$HOME_DIR/.codex/skills/agent-ops"; then
  ok "editing the checkout updates the installed skill without copying"
else
  fail "installed skill is a stale copy"
fi

if HOME="$HOME_DIR" "$HOME_DIR/.local/bin/ao" role >"$TMP/role.out" 2>&1 &&
   [ "$(cat "$TMP/role.out")" = client ]; then
  ok "installed ao reports the configured role without an actor"
else
  fail "installed ao role check failed"
  sed 's/^/       /' "$TMP/role.out"
fi

if run_install; then
  ok "second install is idempotent"
else
  fail "second install fails"
  sed 's/^/       /' "$TMP/install.out"
fi

if find "$HOME_DIR/.local/state/agent-ops/backups" -name '*agent-ops*' |
   grep -q .; then
  ok "copied skill is backed up before migration"
else
  fail "copied skill backup was not created"
fi

cat >"$BIN/bd" <<'SH'
#!/bin/sh
set -u
printf '%s\n' "$*" >>"$FAKE_BD_LOG"
case "${1:-}" in
  init)
    mkdir -p .beads
    ;;
  --readonly)
    [ "${FAKE_BD_LIST_RC:-0}" -eq 0 ] || exit "$FAKE_BD_LIST_RC"
    printf '%s\n' '[]'
    ;;
  *)
    exit 98
    ;;
esac
SH
chmod +x "$BIN/bd"
FAKE_BD_LOG="$TMP/bd-authority.log"
export FAKE_BD_LOG
: >"$FAKE_BD_LOG"

if run_authority_install; then
  ok "authority install exits 0"
else
  fail "authority install exits nonzero"
  sed 's/^/       /' "$TMP/authority-install.out"
fi

if grep -Fxq 'init --init-if-missing --non-interactive --skip-agents --skip-hooks --prefix ao' \
    "$FAKE_BD_LOG" &&
   grep -Fxq -- '--readonly list --json' "$FAKE_BD_LOG"; then
  ok "authority install initializes and smoke-tests the task database"
else
  fail "authority install did not initialize and read the task database"
fi

if [ -d "$FIXTURE/.beads" ] &&
   grep -Fxq 'role=authority' "$XDG_CONF" &&
   [ ! -e "$FIXTURE/config/agentops.conf" ]; then
  ok "authority install leaves a usable local database and XDG configuration"
else
  fail "authority installation is incomplete"
fi

: >"$FAKE_BD_LOG"
if run_authority_install &&
   ! grep -q '^init ' "$FAKE_BD_LOG"; then
  ok "authority reinstall does not reinitialize an existing database"
else
  fail "authority reinstall attempted to reinitialize the database"
fi

: >"$FAKE_BD_LOG"
if FAKE_BD_LIST_RC=1 run_authority_install; then
  fail "authority install reports success when the smoke test fails"
else
  ok "authority install fails when the task database cannot be read"
fi

# A coordinator install replaces the default set and leaves no worker skill.
if run_install coordinator; then
  ok "coordinator install exits 0"
else
  fail "coordinator install exits nonzero"
  sed 's/^/       /' "$TMP/install.out"
fi
expect_link "$HOME_DIR/.codex/skills/agent-dispatch" \
  "$FIXTURE/skills/agent-dispatch/SKILL.md" \
  "coordinator install keeps dispatch skill"
if [ -e "$HOME_DIR/.codex/skills/agent-worker" ]; then
  fail "coordinator install leaves worker skill"
else
  ok "coordinator install removes worker skill"
fi

# A worker install replaces the coordinator set symmetrically.
if run_install worker; then
  ok "worker install exits 0"
else
  fail "worker install exits nonzero"
  sed 's/^/       /' "$TMP/install.out"
fi
expect_link "$HOME_DIR/.codex/skills/agent-worker" \
  "$FIXTURE/skills/agent-worker/SKILL.md" \
  "worker install keeps worker skill"
if [ -e "$HOME_DIR/.codex/skills/agent-dispatch" ]; then
  fail "worker install leaves dispatch skill"
else
  ok "worker install removes dispatch skill"
fi

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
