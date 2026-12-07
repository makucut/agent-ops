---
name: agent-ops
description: >
  Coordinate tasks across AI agents, clients, and machines. Use when the user
  asks to create a task, see what is ready, claim or release work, inspect
  blockers, write a handoff, resume after compaction, or understand what other
  agents are doing. Also handles private work records and beads-backed task
  operations.
---

# Agent Ops

This file is the installable skill entry point. It is only a pointer; the
canonical protocol lives beside it in `AGENTS.md`.

1. Read `AGENTS.md` completely before any task operation.
2. If `ao` is unavailable and this checkout has not been installed on the
   current machine, read `INSTALL.md` and install the current role.
3. Use `ao` for all task operations. Do not copy commands from upstream beads
   examples and do not call a bare `bd` command for normal work.

Useful read-only commands:

```sh
ao board
ao --readonly ready
ao --readonly show <id> --json
```

Task hierarchy is visible through metadata:

- `main`: owner is `human`; one coordinator registers before dispatching work.
- `subtask`: owner is that registered coordinator; the parent is the main task.
- `task`: standalone work with an ordinary owner.
- `private`: a self-owned record; owner and worker are the same visible agent.

The coordinator acts for the human, reports back, can close the main task, and
owns the subtasks it dispatches. It may do the work directly instead. Only one
subtask level is allowed; an executor cannot dispatch another task under its
subtask. This hierarchy makes responsibility clear; it is not a closure gate.
A standalone `task` cannot dispatch; register a human `main` task and its
coordinator first.
Mark self-owned work with `ao private <id> --owner model/client@machine`. It is
claimed atomically, needs no coordinator or external verdict, and the owner may
write its own result and close it. Maintenance and daily close do not change
private tasks.

Choose the lightest collaboration mode:

- Direct: small, tightly coupled work in this session.
- Subagent: parallel internal work merged by the parent. It is not independent
  review.
- External session: another model/client/machine, GUI or browser work, design
  comparison, security review, or review of a core change.

Only a task ID is sent between sessions:

```sh
ao register-coordinator <main-id> \
  --signature coordinator/client@machine --session <id>
ao private <id> --owner model/client@machine --session <id>
ao route <id> --role worker --signature model/client@machine --session <id>
ao dispatch <id> --worker model/client@machine --session <id> \
  --parent <main-id>
ao notify <id> --to coordinator
ao notify <id> --to worker
ao notify <id> --to reviewer
ao stats
```

The receiver runs `ao show <id>`. A claim or status change is the ACK. Session
IDs remain routing metadata; the board shows kind and `model/client@machine`.
External review is advisory and never a closure gate.

The root checkout is the install source for this skill. Reinstall or relink
only when the checkout moves; normal updates are `git pull --ff-only`.
