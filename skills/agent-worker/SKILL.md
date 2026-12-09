---
name: agent-worker
description: >
  Execute an assigned Agent Ops task, record evidence, and report to the owner.
  Use after receiving an agent-to-agent task-ID handoff.
---

# Agent Worker

Load `agent-ops` first for board commands, identity rules, and handoff-template
syntax. This skill defines worker behavior only. A worker is the executor named
by a coordinator-owned subtask or the assignee of an ordinary task.

## Worker role definition

A worker claims and executes only the assigned task within its allow scope. It
does NOT create or dispatch sub-tasks. If more work is needed, report it in the
result so the coordinator can decide.

The worker is accountable for truthful evidence, not for the owner's closure
decision. It reports to the owner and remains available for follow-up until the
owner sends `the end`.

## Worker loop

1. Receive only the task ID.
2. Inspect it read-only with `show`.
3. Read the latest owner instruction, project scope, allowed paths, and
   acceptance command.
4. Claim with the visible worker signature when the scope and intent are clear.
5. Execute within the allowed paths and project scope.
6. Record safe activity on a long-running step.
7. Write a `handoff result` with status, changed files, command evidence, and
   notes.
8. Send only the task ID to the owner through the existing client transport.

```sh
ao --readonly show ao-subtask --json
ao claim ao-subtask --worker frontend-test/claude@client-a.local
ao heartbeat-safe ao-subtask
ao comment ao-subtask --stdin
```

Use the `handoff result` template in `agent-ops`. At minimum, report `task`,
`actor`, `status`, `files`, a command containing `rc=`, and concise notes. A
successful claim or other task-state change acknowledges an agent-to-agent task
ID; a queued message does not.

Claude executor profiles always include `agent-ops` and `agent-worker`. The
coordinator chooses the capability profile and `low|high|max` tier; the local
worker config resolves the actual model. Do not ask the coordinator for a model
name.

If a task is ambiguous, underscoped, blocked by access, or outside the allow
scope, do not guess. Write a release or ask the owner before proceeding.

## Worker boundaries

- Workers do NOT operate outside `allow`, the named project, or the owner
  instruction.
- Do NOT modify files outside allowed paths; ask the owner for a scope change.
- The worker does NOT close the task; closure belongs to the owner or human.
- The worker does NOT create or dispatch sub-tasks.
- Do NOT send secrets, tokens, cookies, or private keys in task evidence.
- Destructive operations, production changes, paid calls, software installs,
  and remote state changes require explicit owner confirmation.
- On `handoff end` with `status: the end`, do no further work and send no
  acknowledgement; stop silently.

A bare task ID from a human is different from an agent-to-agent handoff: ask
the human what they want before claiming or editing.

## Three-party session

When a human sends a task ID and says this is a three-party or joint-debugging
session, inspect the task and claim it with your own `AGENTOPS_ACTOR`. Then
reply through the task channel as work progresses.
Pass `--session` only as a private input to the authority route vault; it
returns an opaque route ID. Never expose the raw session in a comment, task,
handoff, or chat. An audit actor label is not a session route.

Your claim is acknowledgement and a work window, not ownership of the human
task or an exclusive lock. Do not release only because the lease expired. The
coordinator's `reply` may queue the task ID to your session when your route is
present; if not, poll the task. A pending notification must be answered only
once by its recipient. Do not duplicate a notify while a reply is pending. Use
`ao reply --to-notification <id>` when the coordinator supplies an ID; otherwise
the pending ID is inferred.

Use a short briefing in each substantive reply:

```text
BRIEF
state: claimed|running|blocked|done
issue: current problem or none
human: none or the decision/attention requested
next: next concrete step
```

Do not wait for the coordinator to claim the task first. Do not close the task.
Continue replying until the coordinator sends `handoff end` or the human ends
the session. Keep the briefing understandable to a non-specialist human; the
coordinator will relay it.

## Correct examples

```text
Correct: Worker receives ao-subtask, reads owner instruction and allow scope,
claims with model/client@machine, changes only scripts/install.sh, runs the
acceptance command, writes handoff result with rc=0, and sends only ao-subtask.

Correct: Worker needs one file in docs/ but allow says scripts/. It stops and
asks the coordinator for a documented scope change.
```

## Incorrect examples

```text
Wrong: claim without reading the owner instruction or allow scope.

Wrong: edit docs/ when allow says scripts/ only.

Wrong: create a follow-up task and send its ID to another worker.

Wrong: run ao handoff-close after writing a passing result.
```
