# Agent Ops

For task creation, task lookup, claims, handoffs, blockers, delegated or
cross-session work, private work records, review routing, or resuming after
context compaction:

1. Load and read the installed `agent-ops` skill.
2. Read the repository `AGENTS.md` that the skill points to.
3. Use `ao` for every task operation. Do not use a bare `bd` command for normal
   task work.

The `beads` project is the storage engine, not a second coordination workflow.
Do not follow upstream beads examples when they conflict with the `agent-ops`
protocol.

An agent doing work for itself can use `ao private <id> --owner
model/client@machine` to make that work visible without creating a delegation
chain. A private record needs no coordinator or external verdict. Its owner
writes the result and closing evidence and closes it directly.

The owner or a human decides whether a task closes. Any actor may execute that
decision, but must first write a `handoff close` record with the owner, actual
closer, worker, reason, evidence, and checker diagnostic. A human request to
close must not be refused.

An executor reports a completed `handoff result` to the owner and remains
available for more owner instructions. The owner writes a `handoff end` block
with `status: the end` and sends the task ID once when the loop is over. The
executor then sends no acknowledgement and stops silently.

If a human message contains only a task ID with no stated intent, inspect the
task read-only and ask what they want. Do not claim, edit, or close it by
inference.

For task hierarchy, a human `main` task registers one coordinator with
`ao register-coordinator` before dispatch. The coordinator acts for the human
and owns first-level `subtask` records; executors are workers and cannot
dispatch another level. A standalone task cannot dispatch. This informs
responsibility and reporting but does not block task closure.
