---
name: agent-ops
description: >
  Read, create, claim, and update Agent Ops board tasks across agents, clients,
  and machines. Use for task boards, claims, releases, handoff comments,
  blockers, and recovery after context compaction.
---

# Agent Ops

The detailed shared protocol lives in `AGENTS.md`. Read that file before any
task operation. Use `ao` for every task operation; do not copy upstream `bd`
examples or call a bare `bd` command.

## Core commands

```sh
ao board
ao --readonly ready
ao --readonly show <id> --json
ao claim <id> --worker model/client@machine
ao release <id> --reason "reason and next step"
ao comment <id> --stdin
ao heartbeat-safe <id>
```

`ao board` is the recent board view. `ready` lists claimable work. `show`
returns task context and owner instruction. `claim` records the worker and
starts the work window. `release` explains why work is paused. `comment` writes
audit evidence. `heartbeat-safe` records safe activity on a long-running claim.

## Handoff records

Write handoff evidence as task comments, not private notes. The shared record
types are:

- `handoff dispatch` — coordinator instruction and acceptance evidence
- `handoff result` — worker status, changed files, command, and notes
- `handoff verdict` — optional review outcome and basis
- `handoff release` — paused work, reason, and next step

Copy the exact field structure from `AGENTS.md`; do not invent a second format.

## Role boundaries

This universal skill does not decide whether you coordinate or execute. The
installed role skills define those behavior boundaries:

- `agent-dispatch` — coordinate, create, dispatch, review, and close
- `agent-worker` — receive, claim, execute, and report

Load the applicable role skill before acting. When role metadata and intent are
ambiguous, follow the task-ID inspection and human-confirmation rules in
`AGENTS.md`.
