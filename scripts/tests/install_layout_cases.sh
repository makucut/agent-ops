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
cp "$ROOT/SKILL.md" "$ROOT/AGENTS.md" "$ROOT/INSTALL.md" "$FIXTURE/"
cp "$ROOT/config/agentops.conf.example" "$FIXTURE/config/"
cp -R "$ROOT/scripts" "$ROOT/deploy" "$FIXTURE/"

cat >"$BIN/uname" <<'SH'
#!/bin/sh
printf '%s\n' Linux
SH
chmod +x "$BIN/uname"

printf '%s\n' stale >"$HOME_DIR/.codex/skills/agent-ops/SKILL.md"
printf '%s\n' custom-global >"$HOME_DIR/.codex/AGENTS.md"

run_install() {
  HOME="$HOME_DIR" \
  PATH="$BIN:$PATH" \
  AGENTOPS_SKILLS_DIR="$HOME_DIR/.codex/skills" \
    sh "$FIXTURE/deploy/install.sh" \
      --client --ssh-host agent-ops-server >"$TMP/install.out" 2>&1
}

if run_install; then
  ok "client install exits 0"
else
  fail "client install exits nonzero"
  sed 's/^/       /' "$TMP/install.out"
fi

expect_link "$HOME_DIR/.codex/skills/agent-ops" "$FIXTURE" \
  "skill links directly to the checkout"
expect_link "$HOME_DIR/.local/bin/ao" "$FIXTURE/scripts/agentops_bd.sh" \
  "ao links directly to the checkout wrapper"
expect_link "$HOME_DIR/.agents/AGENTS.md" "$FIXTURE/deploy/AGENTS.global.md" \
  "missing global rules link to the checkout"

if [ ! -e "$HOME_DIR/.codex/skills/beads" ] &&
   [ ! -L "$HOME_DIR/.codex/skills/beads" ]; then
  ok "installer does not create a second beads skill"
else
  fail "installer created a second beads skill"
fi

if [ -f "$HOME_DIR/.codex/AGENTS.md" ] &&
   [ "$(cat "$HOME_DIR/.codex/AGENTS.md")" = custom-global ]; then
  ok "existing global rules remain unchanged"
else
  fail "existing global rules were overwritten"
fi

if grep -Fxq 'role=client' "$FIXTURE/config/agentops.conf" &&
   grep -Fxq 'ssh_host=agent-ops-server' "$FIXTURE/config/agentops.conf"; then
  ok "installer writes machine-local client configuration"
else
  fail "client configuration is missing"
fi

printf '\nlocal-change\n' >>"$FIXTURE/AGENTS.md"
if grep -Fq 'local-change' "$HOME_DIR/.codex/skills/agent-ops/AGENTS.md"; then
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

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
