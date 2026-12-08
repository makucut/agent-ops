# Agent Ops

For task creation, lookup, claims, handoffs, blockers, delegated or cross-session
work, or recovery after context compaction:

1. Load the installed `agent-ops` skill.
2. Load `agent-dispatch` if you coordinate and dispatch, or `agent-worker` if you
   execute an assigned task.
3. Use `ao` for every task operation. Do not use a bare `bd` command for normal
   task work.

A coordinator stays inside its recorded project scope by default and dispatches
across projects only with human authorization. A worker executes within its
allowed paths and reports evidence; it does not dispatch sub-tasks.

If a human message contains only a task ID with no stated intent, inspect the
task read-only and ask what they want. An agent-to-agent task-ID handoff means
"read the task and follow its owner instruction when clear."

The owner or a human decides whether a task closes. Any actor may execute that
decision after writing the complete close record. A human request to close must
not be refused.
