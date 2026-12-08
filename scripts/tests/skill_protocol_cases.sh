#!/usr/bin/env bash
# Verify universal, coordinator, and worker skill boundaries.
set -euo pipefail

ROOT=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd)
AGENTS="$ROOT/AGENTS.md"
BASE_SKILL="$ROOT/SKILL.md"
DISPATCH_SKILL="$ROOT/deploy/skills/agent-dispatch/SKILL.md"
WORKER_SKILL="$ROOT/deploy/skills/agent-worker/SKILL.md"
INSTALLER="$ROOT/deploy/install.sh"

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  exit 1
}

contains() { # file phrase label
  grep -Fq "$2" "$1" || fail "$3"
}

excludes() { # file phrase label
  if grep -Fq "$2" "$1"; then
    fail "$3"
  fi
}

# Universal skill: entry point only, not role behavior.
[ -f "$BASE_SKILL" ] || fail "agent-ops SKILL.md is missing"
contains "$BASE_SKILL" 'AGENTS.md' 'agent-ops does not reference AGENTS.md'
for heading in '## Coordinator Role Boundary' '## Role Detection'; do
  excludes "$BASE_SKILL" "$heading" "agent-ops duplicates protocol heading: $heading"
done
if [ "$(wc -l < "$BASE_SKILL")" -gt 80 ]; then
  fail "agent-ops SKILL.md is too long"
fi

# Coordinator skill owns project and dispatch boundaries.
[ -f "$DISPATCH_SKILL" ] || fail "agent-dispatch SKILL.md is missing"
if ! grep -Eq 'project boundary|cross-project' "$DISPATCH_SKILL"; then
  fail 'agent-dispatch does not describe project boundaries'
fi
contains "$DISPATCH_SKILL" 'human authorization' \
  'agent-dispatch does not require human authorization'
contains "$DISPATCH_SKILL" '## Correct example' \
  'agent-dispatch lacks a correct example'
contains "$DISPATCH_SKILL" '## Incorrect examples' \
  'agent-dispatch lacks incorrect examples'
excludes "$DISPATCH_SKILL" 'ao claim' \
  'agent-dispatch contains the worker-only command ao claim'
if [ "$(wc -l < "$DISPATCH_SKILL")" -gt 120 ]; then
  fail 'agent-dispatch SKILL.md is too long'
fi

# Worker skill owns claim/execute/report boundaries.
[ -f "$WORKER_SKILL" ] || fail 'agent-worker SKILL.md is missing'
contains "$WORKER_SKILL" 'ao claim' 'agent-worker lacks ao claim'
contains "$WORKER_SKILL" 'handoff result' 'agent-worker lacks handoff result'
contains "$WORKER_SKILL" 'do NOT' 'agent-worker lacks explicit prohibitions'
excludes "$WORKER_SKILL" 'ao create' \
  'agent-worker contains the coordinator-only command ao create'
if [ "$(wc -l < "$WORKER_SKILL")" -gt 90 ]; then
  fail 'agent-worker SKILL.md is too long'
fi

# Shared protocol remains command/evidence authority and stays free of dead CLI.
for command in 'ao notify' 'ao route' 'ao register-coordinator' 'ao private ' \
  'ao dispatch '; do
  excludes "$AGENTS" "$command" "dead command remains in AGENTS.md: $command"
done
contains "$AGENTS" '```handoff dispatch' 'AGENTS.md lacks dispatch template'
contains "$AGENTS" '```handoff result' 'AGENTS.md lacks result template'

# Installer selects the required skill set.
grep -Fq -- '--role' "$INSTALLER" || fail 'installer lacks --role flag'
for value in 'coordinator' 'worker' 'both'; do
  grep -Fq "$value" "$INSTALLER" || fail "installer lacks role value: $value"
done
grep -Fq 'deploy/skills/agent-dispatch/SKILL.md' "$INSTALLER" ||
  fail 'installer lacks dispatch skill source'
grep -Fq 'deploy/skills/agent-worker/SKILL.md' "$INSTALLER" ||
  fail 'installer lacks worker skill source'

printf '%s\n' 'PASS: skill protocol documentation cases'
