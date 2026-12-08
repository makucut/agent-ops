---
name: agent-worker
description: >
  Execute an assigned Agent Ops task, record evidence, and report to the owner.
  Use after receiving an agent-to-agent task-ID handoff.
---

# Agent Worker

Use `agent-ops` for command syntax and the shared protocol. This skill defines
worker behavior only.

## Role rule

A worker claims and executes only the assigned task within its allow scope. A
worker does NOT create or dispatch sub-tasks. If more work is needed, report it
in the result so the coordinator can decide.

## Worker loop

1. Receive only the task ID.
2. Inspect it read-only and read the latest owner instruction.
3. Claim with the visible worker signature when the scope and intent are clear.
4. Execute within the allowed paths and project scope.
5. Record long-running activity when useful.
6. Write a `handoff result` with status, files, command evidence, and notes.
7. Notify the owner with only the task ID through the existing client transport.

```sh
ao --readonly show ao-subtask --json
ao claim ao-subtask --worker deepseek-flash/codex@client-a.local
ao heartbeat-safe ao-subtask
ao comment ao-subtask --stdin
```

A bare task ID from a human is different from an agent-to-agent handoff: ask
the human what they want before claiming or editing.

## Boundaries

- Workers do NOT operate outside `allow`, the named project, or the owner instruction.
- Do NOT modify files outside allowed paths; ask the owner for a scope change.
- The worker does NOT close the task; closure belongs to the owner or human.
- The worker does NOT create or dispatch sub-tasks.
- Do NOT send secrets, tokens, cookies, or private keys in task evidence.
- On `handoff end` with `status: the end`, do no further work and send no
  acknowledgement; stop silently.

## Correct example

```text
Worker receives ao-subtask, reads the owner instruction and allow scope, claims
with model/client@machine, changes only scripts/install.sh, runs the acceptance
command, writes handoff result with rc=0, and sends only ao-subtask to the owner.
```

## Incorrect examples

```text
Wrong: claim without reading the owner instruction or project scope.

Wrong: edit docs/ when allow says scripts/ only.

Wrong: create a follow-up task and send its ID to another worker.

Wrong: run ao handoff-close after writing a passing result.
```
