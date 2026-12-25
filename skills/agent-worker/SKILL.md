---
name: agent-worker
description: >
  Execute an assigned Agent Ops task, record evidence, and report to the owner.
  Use after receiving an agent-to-agent task-ID handoff.
metadata: {version: "0.5.25"}
---

# Agent Worker

Load `agent-ops` first for board commands, identity rules, and handoff-template
syntax. This skill defines worker behavior only. A worker is the executor named
by a coordinator-owned subtask or the assignee of an ordinary task.

## Worker role definition

These instructions apply when acting as an assigned worker. Registration as a project coordinator is optional. Claim the assigned task itself; no second task or handshake is needed. Preserve progress on the board even without a route. The default workflow is one-way, and transport support for a reply does not authorize a return wake or automatic response.

A worker claims and executes only the assigned task within its allow scope. It
does NOT create or dispatch sub-tasks. If more work is needed, report it in the
result so the coordinator can decide.

When several projects participate, claim only your assigned first-level subtask.
The main ID identifies the shared outcome and is not your execution assignment.
Do not claim the human main. If the assigned role session is unavailable, use `ao-dev executor exec <role>` to create a temporary replacement and declare the same role.

The worker is accountable for truthful evidence, not for the owner's closure decision. It reports to the owner and remains available until the owner sends `the end`.

## Worker loop

1. Receive only the task ID.
2. Inspect it read-only with `show`. For numbered notifications, follow the agent-ops delivery guide to acknowledge only an unambiguous receipt from this session when writes are allowed.
3. Read the latest owner instruction, project scope, allowed paths, and acceptance command.
4. Claim with the visible worker signature when the scope and intent are clear.
5. Execute within the allowed paths and project scope, recording safe activity on a long-running step.
6. Write a `handoff result` with status, changed files, command evidence, and notes.
7. Report via `ao comment` and stop. Never wake the owner, coordinator, or peers.

```sh
ao task show ao-subtask --detail
ao task claim ao-subtask --worker frontend-test/claude@client-a.local (migration alias: ao claim)
ao task heartbeat ao-subtask
ao task comment ao-subtask --stdin
```

Use the `handoff result` template in `agent-ops`. At minimum, report `task`, `actor`, `status`, `files`, a command containing `rc=`, and concise notes. A claim records work ownership. Only a matching acknowledgement confirms a numbered notification.

The executor launches Claude directly with the current local configuration. It
does not create a profile or choose a model. Provider and model selection remain
with the local CC Switch configuration.
Claude launches in auto mode. Only the human selects models and providers in
CC Switch. Never pass model, tier, effort, or model-related environment overrides
to Claude executors. Claude dispatch skips tier selection and model probes.

If a task is ambiguous, underscoped, blocked by access, or outside the allow
scope, do not guess. Write a blocked comment or ask the owner before proceeding.

## Worker boundaries

- Workers do NOT operate outside `allow`, the named project, or the owner
  instruction.
- Do NOT modify files outside allowed paths; ask the owner for a scope change.
- The worker does NOT close the task; closure belongs to the owner or human.
- The worker does NOT create or dispatch sub-tasks.
- Visible task comments are public, so keep task evidence free of secrets.
- Destructive operations, production changes, paid calls, software installs,
  and remote state changes require explicit owner confirmation.
- On `handoff end` with `status: the end`, do no further work and send no
  acknowledgement; stop silently.

A bare task ID is resolved the same way from any source: inspect the task and
its latest owner instruction first, then claim or continue only when the
current role has a clear, unexecuted instruction and its preconditions hold.
Do not ask again only because the message carried just an ID; the ID alone
grants no permission.

If a received task ID gives the current worker no authorized action, it must not
silently ignore the task. Only when writing is allowed, this is the first receipt
of that event, and no executable instruction exists, record one minimal board
entry before waiting with
`ao task comment <task-id> --text "received task ID; no role-scoped action available; waiting"`.
Do not use `ao task send` for this case because it wakes another session and can
create a reply loop. Explicit read-only, no-write, or `handoff end` takes
priority: do not write, and do not repeat the receipt for the same ID or event.
Wait for a new instruction.

## Three-party session

When a human sends a task ID and says this is a three-party or joint-debugging
session, inspect the assigned subtask and claim it with your own
`AGENTOPS_ACTOR`. The main ID is shared context. Do not claim the main.

Your claim is acknowledgement and a work window, not ownership of the human
task or an exclusive lock. Do not release only because the lease expired.
Never use `ao reply`, `ao notify`, client messages, or another task to wake someone.
Post updates on the board even when a notification requests a reply.

Use a short briefing in each substantive reply:

```text
BRIEF
state: claimed|running|blocked|done
issue: current problem or none
human: none or the decision/attention requested
next: next concrete step
```

On a blocker, record the cause, required action and resume condition, then stop.
Do not close the task. Await a new authorized instruction before continuing.

## Correct examples

```text
Correct: Claim the assigned subtask, stay within allow scope, run acceptance,
write a result with rc=0 via `ao comment`, and stop.

Correct: Stop and request a documented scope change when the work exceeds allow.
```

## Incorrect examples

```text
Wrong: claim the human main, use historical handoff commands for daily role replacement, edit outside allow,
create a follow-up task, or close the task.
```
