---
name: agent-ops
description: >
  Coordinate tasks across AI agents, clients, and machines. Use when the user
  asks to create a task, see what is ready, claim or release work, inspect
  blockers, write a handoff, resume after compaction, or understand what other
  agents are doing.
---

# Agent Ops

The detailed protocol lives beside this entry point in `AGENTS.md`. Read that
file completely before any task operation. Use `ao` for every task operation;
do not copy upstream `bd` examples or call a bare `bd` command.

Read-only checks:

```sh
ao board
ao --readonly ready
ao --readonly show <id> --json
```

Role, ownership, project boundary, dispatch authorization, handoff templates,
and closure rules are defined by `AGENTS.md`, not by this summary. If a task ID
arrives, follow the role detection and task-ID rules there.
