#!/usr/bin/env bash
# Verify that external skills are self-contained and internal rules stay separate.
set -euo pipefail

ROOT=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd)
AGENTS="$ROOT/AGENTS.md"
README="$ROOT/README.md"
README_ZH="$ROOT/README.zh-CN.md"
INSTALL="$ROOT/INSTALL.md"
FIRST_RUN="$ROOT/FIRST_RUN.md"
BASE_SKILL="$ROOT/skills/agent-ops/SKILL.md"
DISPATCH_SKILL="$ROOT/skills/agent-dispatch/SKILL.md"
DISPATCH_CHANGELOG="$ROOT/skills/agent-dispatch/CHANGELOG.md"
WORKER_SKILL="$ROOT/skills/agent-worker/SKILL.md"
SOUL="$ROOT/SOUL.md"
INSTALLER="$ROOT/deploy/install.sh"

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  exit 1
}

contains() { # file phrase label
  grep -Fq -- "$2" "$1" || fail "$3"
}

excludes() { # file phrase label
  if grep -Fq -- "$2" "$1"; then
    fail "$3"
  fi
}

check_size() { # file maximum label
  if [ "$(wc -l < "$1")" -gt "$2" ]; then
    fail "$3 exceeds $2 lines"
  fi
}

# Public entry stays short, installs the agent-facing skill package, and hands
# environment-specific setup to the permission-gated installation runbook.
[ -f "$README" ] || fail 'README.md is missing'
[ -f "$README_ZH" ] || fail 'README.zh-CN.md is missing'
[ -f "$INSTALL" ] || fail 'INSTALL.md is missing'
[ -f "$FIRST_RUN" ] || fail 'FIRST_RUN.md is missing'
contains "$README" 'npx skills add makucut/agent-ops' \
  'README lacks the skill installation command'
contains "$README" 'INSTALL.md' \
  'README does not hand installation to the agent guide'
contains "$README" 'FIRST_RUN.md' \
  'README does not mention the first-run guide'
contains "$README_ZH" 'npx skills add makucut/agent-ops' \
  'Chinese README lacks the skill installation command'
contains "$README_ZH" 'INSTALL.md' \
  'Chinese README does not hand installation to the agent guide'
contains "$INSTALL" 'explicit answer such as "yes, run those commands."' \
  'INSTALL lacks the explicit human confirmation gate'
contains "$INSTALL" 'ao web access register' \
  'INSTALL lacks local work-password registration'
contains "$INSTALL" 'FIRST_RUN.md' \
  'INSTALL does not link the first-run guide'
contains "$FIRST_RUN" 'Ask before running even read-only checks' \
  'FIRST_RUN lacks the read-only permission gate'
contains "$FIRST_RUN" 'human-decision: false' \
  'FIRST_RUN does not explain project-message authority'
for command in 'ao board' 'ao claim' 'ao create' 'ao message ' \
  'ao notify'; do
  excludes "$README" "$command" \
    "README contains detailed workflow command: $command"
done
check_size "$README" 80 'README.md'
check_size "$README_ZH" 80 'README.zh-CN.md'
check_size "$INSTALL" 230 'INSTALL.md'
check_size "$FIRST_RUN" 180 'FIRST_RUN.md'

# The universal skill is the self-contained external protocol.
[ -f "$BASE_SKILL" ] || fail 'agent-ops SKILL.md is missing'
contains "$BASE_SKILL" '```handoff result' 'agent-ops lacks the result template'
contains "$BASE_SKILL" 'ao board' 'agent-ops lacks board commands'
contains "$BASE_SKILL" 'AGENTOPS_ACTOR' 'agent-ops lacks the audit actor rule'
contains "$BASE_SKILL" 'ao project register|current|list' \
  'agent-ops lacks project registry commands'
contains "$BASE_SKILL" 'ao project message <project> --text' \
  'agent-ops lacks project message commands'
contains "$BASE_SKILL" '## External collaborator access' \
  'agent-ops lacks external collaborator guidance'
contains "$BASE_SKILL" 'ao web access register|list|revoke' \
  'agent-ops lacks work-password commands'
contains "$BASE_SKILL" 'channel_locked' \
  'agent-ops lacks project message lock semantics'
contains "$BASE_SKILL" '## Task structure' 'agent-ops lacks task structure'
contains "$BASE_SKILL" 'ao role declare' 'agent-ops lacks declarative role replacement'
excludes "$BASE_SKILL" 'ao handoff-inherit' 'agent-ops recommends historical inheritance'
contains "$BASE_SKILL" '### Multi-project coordination' \
  'agent-ops lacks multi-project coordination'
contains "$BASE_SKILL" 'Subtasks keep their own role routes' \
  'agent-ops lacks subtask role route guidance'
contains "$BASE_SKILL" 'Three-party session' 'agent-ops lacks the three-party session'
contains "$BASE_SKILL" 'BRIEF' 'agent-ops lacks the human briefing convention'
contains "$BASE_SKILL" '## Direct Claude executor' \
  'agent-ops lacks direct Claude executor guidance'
contains "$BASE_SKILL" 'ao executor exec <role>' \
  'agent-ops lacks direct executor command'
contains "$BASE_SKILL" 'does not pass a model or tier' \
  'agent-ops lacks no-model executor boundary'
contains "$BASE_SKILL" '| Initiator / coordinator |' \
  'agent-ops lacks three-party role mapping'
contains "$BASE_SKILL" 'never requires release' \
  'agent-ops lacks claim lease semantics'
contains "$BASE_SKILL" '`ao handoff-close` records the closure decision' \
  'agent-ops lacks end-versus-close semantics'
contains "$BASE_SKILL" 'content uses `--stdin`' \
  'agent-ops lacks multiline reply input guidance'
contains "$BASE_SKILL" 'receives only the task ID, never the full content' \
  'agent-ops lacks the reply task-ID-only boundary'
contains "$BASE_SKILL" 'text is not repeated in the wake payload' \
  'agent-ops does not explain task send text semantics'
for skill in "$BASE_SKILL" "$DISPATCH_SKILL"; do
  for rule in 'Before sending' 'current `route_id`' 'role name, directory, or recency' \
    'report undelivered' 'Queue acceptance' 'connector acceptance' \
    'target receipt' 'execution started'; do
    contains "$skill" "$rule" "missing delivery rule in $skill: $rule"
  done
done
contains "$BASE_SKILL" 'send_message_to_thread' \
  'agent-ops lacks the Codex Desktop connector fallback'
contains "$BASE_SKILL" 'Do not pass `model`, `thinking`' \
  'agent-ops lacks the connector delivery override prohibition'
contains "$BASE_SKILL" 'delivery_unverified' \
  'agent-ops lacks connector delivery verification semantics'
contains "$BASE_SKILL" 'must not silently ignore the task' \
  'agent-ops lacks the no-action wake rule'
contains "$BASE_SKILL" 'CODEX_THREAD_ID' \
  'agent-ops lacks the Codex session discovery rule'
contains "$BASE_SKILL" 'derive a session from' \
  'agent-ops permits fabricated route sessions'
contains "$BASE_SKILL" 'Do not create a placeholder session' \
  'agent-ops lacks the placeholder-session prohibition'
contains "$BASE_SKILL" 'One role has one current session' \
  'agent-ops lacks one-role-one-session guidance'
contains "$BASE_SKILL" 'latest declaration replaces' \
  'agent-ops lacks latest declaration guidance'
contains "$BASE_SKILL" 'ao task comment <task-id> --text' \
  'agent-ops lacks the minimal board comment command'
contains "$BASE_SKILL" 'without waking another session' \
  'agent-ops does not prevent reply loops'
excludes "$BASE_SKILL" 'ao task send --ping' \
  'agent-ops still advertises unsupported --ping'
excludes "$BASE_SKILL" 'pollable notification and warns' \
  'agent-ops still advertises a soft no-route notification fallback'
contains "$BASE_SKILL" 'Owner-authorized takeover' \
  'agent-ops lacks the blocked-task takeover protocol'
contains "$BASE_SKILL" '--if-assignee' \
  'agent-ops takeover lacks the guarded assignee update'
contains "$BASE_SKILL" 'not a CLI gate' \
  'agent-ops takeover incorrectly adds a hard CLI gate'
contains "$BASE_SKILL" 'ordinary `ao comment`' \
  'agent-ops lacks human participation rule'
contains "$BASE_SKILL" 'Raw session IDs belong only to the authority route vault' \
  'agent-ops lacks session route boundary'
contains "$BASE_SKILL" 'communication_only: true' \
  'agent-ops lacks communication-only exemption'
contains "$BASE_SKILL" 'ao decide' \
  'agent-ops lacks explicit human decisions'
excludes "$BASE_SKILL" 'For detailed protocol' \
  'agent-ops still delegates to a detailed protocol file'
excludes "$BASE_SKILL" 'AGENTS.md' \
  'agent-ops references internal project conventions'
excludes "$BASE_SKILL" 'then send only the task ID to the' 'lifecycle requests a reverse wake'
contains "$BASE_SKILL" 'stop without waking the owner' 'missing passive result handling'
check_size "$BASE_SKILL" 400 'agent-ops SKILL.md'

# Coordinator skill owns project and dispatch boundaries without developer rules.
[ -f "$DISPATCH_SKILL" ] || fail 'agent-dispatch SKILL.md is missing'
contains "$DISPATCH_SKILL" '## Project boundary' \
  'agent-dispatch lacks project boundary'
contains "$DISPATCH_SKILL" '## Cross-project authorization' \
  'agent-dispatch lacks cross-project authorization'
contains "$DISPATCH_SKILL" 'ao project current' \
  'agent-dispatch lacks project discovery'
contains "$DISPATCH_SKILL" 'ao project message <project> --text' \
  'agent-dispatch lacks project message guidance'
contains "$DISPATCH_SKILL" 'Project messages prove neither human' \
  'agent-dispatch implies project messages authorize work'
contains "$DISPATCH_SKILL" '## Multi-project coordination' \
  'agent-dispatch lacks multi-project coordination'
contains "$DISPATCH_SKILL" 'Each role has one current session route' \
  'agent-dispatch lacks one-role-one-session guidance'
contains "$DISPATCH_SKILL" 'External web access is optional' \
  'agent-dispatch lacks external access ownership guidance'
contains "$DISPATCH_SKILL" 'Comments on visible tasks are public' \
  'agent-dispatch lacks public-comment guidance'
contains "$DISPATCH_SKILL" '## Coordinator handoff' \
  'agent-dispatch lacks coordinator handoff'
contains "$DISPATCH_SKILL" 'ao role declare <role> --session <session>' \
  'agent-dispatch lacks declarative role replacement'
excludes "$DISPATCH_SKILL" 'ao handoff-inherit' \
  'agent-dispatch recommends historical inheritance'
contains "$DISPATCH_SKILL" '## Three-party session' \
  'agent-dispatch lacks the three-party session'
contains "$DISPATCH_SKILL" 'BRIEF' \
  'agent-dispatch lacks the human briefing convention'
contains "$DISPATCH_SKILL" '| Initiator / coordinator |' \
  'agent-dispatch lacks three-party role mapping'
contains "$DISPATCH_SKILL" 'not ask for release because a lease expired' \
  'agent-dispatch lacks lease guidance'
contains "$DISPATCH_SKILL" 'ao-dev executor exec <role> --target-dir <path>' \
  'agent-dispatch lacks direct executor guidance'
contains "$DISPATCH_SKILL" 'supports `{session}` in worker commands' \
  'agent-dispatch lacks worker command session guidance'
contains "$DISPATCH_SKILL" 'records the supplied text as board explanation first' \
  'agent-dispatch lacks reply delivery semantics'
contains "$DISPATCH_SKILL" 'send_message_to_thread' \
  'agent-dispatch lacks the Codex Desktop connector fallback'
contains "$DISPATCH_SKILL" 'multiline content use `--stdin`' \
  'agent-dispatch lacks multiline reply guidance'
contains "$DISPATCH_SKILL" '## Dispatch flow' 'agent-dispatch lacks dispatch flow'
contains "$DISPATCH_SKILL" '## Dispatch Strategy' 'agent-dispatch lacks dispatch strategy'
excludes "$DISPATCH_SKILL" '--profile <profile> --tier <tier>' \
  'agent-dispatch retains profile dispatch guidance'
for strategy in 'Private task' 'External task' 'Urgent execution' 'Awareness-only'; do
  contains "$DISPATCH_SKILL" "$strategy" "agent-dispatch lacks strategy: $strategy"
done
contains "$DISPATCH_SKILL" '## Correct examples' \
  'agent-dispatch lacks correct examples'
contains "$DISPATCH_SKILL" '## Incorrect examples' \
  'agent-dispatch lacks incorrect examples'
PACKAGE_VERSION=$(node -p "require('./package.json').version")
contains "$DISPATCH_SKILL" "version: \"$PACKAGE_VERSION\"" \
  'agent-dispatch lacks package-aligned version metadata'
if [ -f "$DISPATCH_CHANGELOG" ]; then
  contains "$DISPATCH_CHANGELOG" "## $PACKAGE_VERSION" \
    'agent-dispatch changelog lacks the package release version'
else
  fail 'agent-dispatch CHANGELOG.md is missing'
fi
excludes "$DISPATCH_SKILL" 'AGENTS.md' \
  'agent-dispatch references internal project conventions'
check_size "$DISPATCH_SKILL" 250 'agent-dispatch SKILL.md'

# Worker skill owns claim, execution, and reporting boundaries.
[ -f "$WORKER_SKILL" ] || fail 'agent-worker SKILL.md is missing'
contains "$WORKER_SKILL" 'ao claim' 'agent-worker lacks ao claim'
contains "$WORKER_SKILL" 'handoff result' 'agent-worker lacks handoff result'
contains "$WORKER_SKILL" 'allow scope' 'agent-worker lacks allow scope'
contains "$WORKER_SKILL" 'claim only your assigned first-level subtask' \
  'agent-worker lacks subtask-only assignment guidance'
contains "$WORKER_SKILL" 'Do not claim the human main.' \
  'agent-worker permits human-main claiming'
contains "$WORKER_SKILL" 'Visible task comments are public' \
  'agent-worker lacks public-comment guidance'
contains "$WORKER_SKILL" '## Three-party session' \
  'agent-worker lacks the three-party session'
contains "$WORKER_SKILL" 'BRIEF' \
  'agent-worker lacks the human briefing convention'
contains "$WORKER_SKILL" 'not ownership of the human' \
  'agent-worker lacks claim ownership boundary'
contains "$WORKER_SKILL" 'Do not release only because the lease expired' \
  'agent-worker lacks lease guidance'
contains "$WORKER_SKILL" '## Correct examples' \
  'agent-worker lacks correct examples'
contains "$WORKER_SKILL" '## Incorrect examples' \
  'agent-worker lacks incorrect examples'
excludes "$WORKER_SKILL" 'AGENTS.md' \
  'agent-worker references internal project conventions'
excludes "$WORKER_SKILL" 'ao create' \
  'agent-worker contains the coordinator-only command ao create'
for skill in "$BASE_SKILL" "$DISPATCH_SKILL"; do
  contains "$skill" 'Only the task owner may wake the assigned worker' 'missing owner-only wake rule'
  contains "$skill" 'authorized direct delivery' 'missing authorized delivery boundary'
done
contains "$WORKER_SKILL" 'Never wake the owner, coordinator, or peers' 'missing one-way report rule'
contains "$WORKER_SKILL" 'Never use `ao reply`, `ao notify`' 'missing wake-capable command boundary'
contains "$WORKER_SKILL" 'If a received task ID gives the current worker no authorized action' \
  'worker lacks the no-action wake rule'
contains "$WORKER_SKILL" 'ao task comment <task-id> --text' \
  'worker lacks the minimal board comment command'
contains "$WORKER_SKILL" 'create a reply loop' \
  'worker does not prevent reply loops'
excludes "$WORKER_SKILL" 'Send only the task ID to the owner' 'worker sends reverse wake'
excludes "$WORKER_SKILL" 'answer a pending notification once' 'worker replies to wake request'
check_size "$WORKER_SKILL" 130 'agent-worker SKILL.md'

# The developer file is not a second external protocol.
[ -f "$AGENTS" ] || fail 'internal AGENTS.md is missing'
[ -f "$SOUL" ] || fail 'SOUL.md is missing'
contains "$AGENTS" 'SOUL.md' 'internal AGENTS.md does not reference SOUL.md'
contains "$SOUL" '协调者' 'SOUL.md lacks the coordinator agreement'
contains "$SOUL" '委托' 'SOUL.md lacks the delegation agreement'
excludes "$SOUL" 'ao handoff-inherit' 'SOUL.md contains command documentation'
excludes "$AGENTS" 'handoff result' \
  'internal AGENTS.md leaks the result protocol'
excludes "$AGENTS" 'AGENTOPS_ACTOR' \
  'internal AGENTS.md leaks runtime identity rules'
excludes "$AGENTS" 'ao board' 'internal AGENTS.md leaks ao board'
excludes "$AGENTS" 'ao claim' 'internal AGENTS.md leaks ao claim'
if ! grep -Eq 'How to run tests|how to run tests|pnpm test|scripts/tests/run_all.sh' "$AGENTS"; then
  fail 'internal AGENTS.md lacks test instructions'
fi
AGENTS_PROTOCOL_ONLY=$(mktemp "${TMPDIR:-/tmp}/agentops-agents.XXXXXX")
sed '/^<!-- BEGIN BEADS /,$d' "$AGENTS" >"$AGENTS_PROTOCOL_ONLY"
check_size "$AGENTS_PROTOCOL_ONLY" 150 'internal AGENTS.md'
rm -f "$AGENTS_PROTOCOL_ONLY"

# Retired route-management commands remain absent from public rules. `ao
# dispatch` is intentionally active again as the profile/tier worker command.
for doc in "$BASE_SKILL" "$DISPATCH_SKILL" "$WORKER_SKILL" "$AGENTS"; do
  for command in 'ao route' 'ao register-coordinator' \
    'ao private '; do
    excludes "$doc" "$command" "dead command remains in $doc: $command"
  done
done

# Installer exposes skills, not the internal developer conventions file.
grep -Fq -- '--role' "$INSTALLER" || fail 'installer lacks --role flag'
for value in coordinator worker both; do
  grep -Fq "$value" "$INSTALLER" || fail "installer lacks role value: $value"
done
grep -Fq 'skills/agent-dispatch/SKILL.md' "$INSTALLER" ||
  fail 'installer lacks dispatch skill source'
grep -Fq 'skills/agent-worker/SKILL.md' "$INSTALLER" ||
  fail 'installer lacks worker skill source'
if grep -Fq 'deploy/skills/' "$INSTALLER"; then
  fail 'installer still uses the old skill location'
fi
if grep -Fq 'AGENTS.global.md' "$INSTALLER"; then
  fail 'installer still references the removed global rules template'
fi
if grep -q 'check_source "$repo_root/AGENTS.md"' "$INSTALLER"; then
  fail 'installer requires internal AGENTS.md'
fi

# Keep the installer contract synchronized with the documented skill set.
bash "$ROOT/scripts/tests/install_layout_cases.sh" >/dev/null

printf '%s\n' 'PASS: skill protocol documentation cases'
