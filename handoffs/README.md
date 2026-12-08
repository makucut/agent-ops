# Handoffs

Use this directory only for cross-role or cross-machine handoff documents that
need Git synchronization. Audit evidence still belongs in the task comment.

Before a coordinator session stops:

1. Update the roadmap and task board.
2. Close completed tasks; leave real blockers and unfinished work visible.
3. Update the handoff document with repository state, evidence, risks, and the
   human main task ID.
4. Leave the current coordinator session reference on the main task.
5. Stop delegating and editing.

The new coordinator reads `SOUL.md`, the roadmap, handoff document, task
details, and live board, then runs:

```sh
ao --readonly show <main-id> --json
ao handoff-inherit <main-id> --session <new-session-id>
```

Public handoff documents contain a session fingerprint, not the raw session ID.
The raw value stays in private beads metadata.
