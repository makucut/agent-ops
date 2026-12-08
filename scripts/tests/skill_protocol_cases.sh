#!/usr/bin/env bash
# Verify protocol documentation structure and skill entrypoint boundaries.
set -euo pipefail

ROOT=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd)
AGENTS="$ROOT/AGENTS.md"
SKILL="$ROOT/SKILL.md"

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  exit 1
}

grep -Fq '## Coordinator Role Boundary' "$AGENTS" ||
  fail "Coordinator Role Boundary heading is missing"
grep -Fq '## Role Detection' "$AGENTS" ||
  fail "Role Detection heading is missing"

for phrase in 'project scope' 'human authorization' 'handoff dispatch' 'handoff result'; do
  grep -Fq "$phrase" "$AGENTS" || fail "required phrase is missing: $phrase"
done

for command in 'ao notify' 'ao route' 'ao register-coordinator' 'ao private ' 'ao dispatch '; do
  if grep -Fq "$command" "$AGENTS"; then
    fail "dead command remains in AGENTS.md: $command"
  fi
done

grep -Fq 'AGENTS.md' "$SKILL" ||
  fail "SKILL.md does not reference the protocol document"
if [ "$(wc -l < "$SKILL")" -gt 60 ]; then
  fail "SKILL.md duplicates too much of the protocol"
fi
for section in '## Handoff templates' '## Coordinator Role Boundary' '## Role Detection'; do
  if grep -Fq "$section" "$SKILL"; then
    fail "SKILL.md duplicates protocol section: $section"
  fi
done

printf '%s\n' 'PASS: skill protocol documentation cases'
