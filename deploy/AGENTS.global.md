# Agent Ops

For task creation, task lookup, claims, handoffs, blockers, delegated or
cross-session work, or resuming after context compaction:

1. Load and read the installed `agent-ops` skill.
2. Read the `AGENTS.md` that the skill points to.
3. Use `ao` for every task operation. Do not use a bare `bd` command for normal
   task work.

Role comes from task metadata. A coordinator stays inside its recorded project
scope by default and may dispatch across projects only with human authorization
through one of the three paths in `AGENTS.md`. A worker executes and reports; it
does not dispatch sub-tasks.

If a human message contains only a task ID with no stated intent, inspect the
task read-only and ask what they want. An agent-to-agent task-ID handoff means
"read the task and follow its owner instruction when clear."

The owner or a human decides whether a task closes. Any actor may execute that
decision, but it must first write the complete `handoff close` record required
by `AGENTS.md`. A human request to close must not be refused.
