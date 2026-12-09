---
name: agent-ops
description: >
  Use Agent Ops for board queries, task claims, handoff records, delegated or
  cross-session work, and recovery after context compaction.
---

# Agent Ops

Agent Ops coordinates work across agents, clients, and machines. The authority
host owns the beads database; clients route task operations to it. Use `ao`;
do not copy upstream `bd` examples or call a bare `bd` command.

Role-specific behavior is defined by the additional `agent-dispatch` or
`agent-worker` skill. This base skill defines shared commands, task structure,
state, templates, and evidence.

## Entry point and identity

The only task entry point is `ao`. Set one audit actor per working session:

```sh
export AGENTOPS_ACTOR=agent-session-20261208
```

The actor is a machine audit identifier, not a visible identity. Read and board
commands do not require it. Write commands do.

Visible owner and worker signatures use `model/client@machine`, for example
`gpt-5/codex@agent-ops-server.local` or
`deepseek-flash/codex@client-a.local`. Human-created tasks use
`owner: human`; older tasks without metadata display as `legacy`.

The owner is accountable for the outcome and decides whether a task closes. A
human request to close takes precedence immediately. The actor that executes the
close does not have to equal the owner or worker; identity mismatches are
diagnostics, not a closure gate. A client session ID is internal routing data;
do not put it on the board or require it for ordinary task work.

## Task structure

The board distinguishes four kinds of work:

| Kind | Owner | Purpose |
| --- | --- | --- |
| `main` | `human` | A human-owned outcome delegated to one coordinator |
| `subtask` | Coordinator signature | Execution work created by a coordinator |
| `task` | Any owner signature | A standalone task without main/subtask hierarchy |
| `private` | The same agent doing the work | A self-owned record needing no delegation |

A human `main` task has one coordinator. The coordinator acts on the human's
behalf, reports conclusions, may close the main task, and may publish subtasks.
It may also do the work directly. The coordinator owns every subtask it creates;
executors are workers on those subtasks.

There is only one subtask level. A subtask points directly to a human main task.
An executor cannot use its subtask as another task's parent. A standalone `task`
cannot dispatch. A `private` record is self-owned, cannot become `main` or
`subtask`, cannot be dispatched, and does not require an external verdict.

Record hierarchy in metadata:

| Field | Purpose |
| --- | --- |
| `kind` | `main`, `subtask`, `task`, or `private` |
| `owner` / `owner_actor` | Visible owner and audit actor where one exists |
| `coordinator` / `coordinator_actor` | Registered coordinator signature and dispatch actor |
| `parent` | Parent main-task ID for a subtask |
| `worker` / `worker_route_id` | Current worker signature and opaque authority route |

An explicit `kind` wins; `parent` displays as `subtask`. Hierarchy organizes responsibility, not closure. Subtask ID is auto-assigned when using `--parent`; do not pass `--id` with `--parent`.

## Board commands and usage

```sh
ao board
ao --readonly ready
ao --readonly show <id> --json
ao claim <id> --worker model/client@machine
ao release <id> --reason "reason and next step"
ao comment <id> --stdin
ao heartbeat-safe <id>
ao handoff-inherit <main-id> --session <new-session-id>
```

`board` shows all doing, review, and blocked tasks, the newest eight todo items,
and the newest five closed items. `ready` lists claimable work. `show` returns
task context and the latest owner instruction. `claim` records the worker and
starts the one-hour work window. `release` explains paused work. `comment`
writes audit evidence. `heartbeat-safe` records safe activity on a long-running
claim.

Labels are optional filters on `ready` (`--label` or `--label-any`).

## Executor profiles

`ao executor` launches a role-scoped Claude Code session from already installed local resources. Refresh inventory before selecting a preset.

```sh
ao executor inventory refresh
ao executor presets list
ao executor create <name> --preset <preset>
ao executor doctor <name>
ao executor exec <name> --target-dir <project> --tier high -- --print "<task>"
```

Preset references fail closed. Every profile includes `agent-ops` and
`agent-worker`; role-specific skills, plugins, and MCP servers stay minimal. A
coordinator selects a profile and a `low|high|max` tier, never a provider model.
The local worker config maps tiers to ordered models, and `ao workers check`
uses a minimal `hi` probe with a ten-minute success cache. Exec starts in a
neutral workspace. Inventory display redacts MCP secrets, while a profile can
hold machine-local secrets. Never bypass permissions or install resources from a
preset.

## Receiving a task ID

When a human sends only a task ID without intent, do not claim, close, edit,
execute, or notify anyone. First inspect it read-only, summarize the state, and
ask whether the human wants inspection, claim, continuation, delegation,
release, or closure.

A routed agent-to-agent task ID means "read this task." Read the latest owner
instruction or assignment, then act only when project scope and intent are
clear. If either is ambiguous, ask the owner instead of guessing. A claim or
other task-state change is the acknowledgement; a queued message is not.

## Task lifecycle

1. Publish a task with goal, kind, owner, project scope, allowed paths, and
   checkable completion evidence.
2. Claim it atomically with the visible worker signature.
3. Keep work inside the recorded scope. Record long-running activity when
   useful; a five-minute heartbeat is not required.
4. On completion, write a `handoff result`, then send only the task ID to the
   owner through the existing client transport.
5. If work cannot continue, write `handoff release` with the reason and next
   step.
6. If a claim remains without result or release for more than one hour,
   maintenance changes status to `blocked` and keeps the assignee. It never
   returns work to ready or dispatches automatically.
7. The owner may write a `handoff instruction`, ask a question, request revision,
   or end the loop with `handoff end`.
8. Review is optional. The owner may delegate execution or review, or complete
   and verify the work directly.
9. Close only after the owner or human decision and a complete `handoff close`
   record. A daily verified-close job may close only a final `result status: ok`
   followed by a matching `PASS` verdict.

There is no hourly polling, automatic assignment, or automatic reopening. Subagent dispatch uses the platform's built-in agent system, not `ao dispatch`.

When a human main task needs a new coordinator session, the new coordinator
runs `ao handoff-inherit`. The old coordinator does not need to be online. The
command reads the old route from the main task, replaces coordinator routing on
the main and active subtasks, and leaves worker, reviewer, and closed-task
history unchanged.

### Three-party session

`开启三方会话` or `共同调试` means a human, a coordinator, and one executor are
collaborating through one task. The metadata owner stays `human`; the initiator
is the coordinator.

| Session role | Task fields |
| --- | --- |
| Human decider | `metadata.owner: human` |
| Initiator / coordinator | `coordinator`, `coordinator_actor`, `coordinator_route_id` |
| Receiver / executor | `worker`, `worker_actor`, `worker_route_id` |

Raw session IDs belong only to the authority route vault. Claim and route
commands accept `--session`, store it in the vault, and publish only an opaque
`*_route_id` fingerprint. Never ask another agent for a raw session or put one
in a comment, task, handoff, or public output.

The executor must claim. Claim is its acknowledgement and work window, not
ownership or an exclusive lock. Lease expiry alone never requires release,
`handoff end`, or closure. Release is for stopping work or changing route.

`ao reply` writes the board record first. If the authority has a route and a
local adapter, it tries to wake the recipient with the task ID; otherwise the
audit says why and the recipient polls the task. A human participates with
ordinary `ao comment` or `ao decide`, not `reply`.

`ao notify` creates an authority-generated notification envelope with a
notification ID, sender and recipient roles, `human-decision: false`, and a
signature. Each direction may have only one pending notification. A duplicate
notify is idempotent and returns `duplicate_suppressed`; it must not invoke the
adapter again. A pending notification can be answered only by its recipient,
using `ao reply --to-notification <id>` or the inferred pending ID.

When a human gate is needed, the coordinator runs `ao wait-human <id> --gate
<name>`. While `communication_state: waiting_human`, agent `notify` and `reply`
are rejected. The human records the result with `ao decide <id> --decision
approve|reject|pause --scope <name>`; agent actors cannot use `ao decide`.

`handoff end` ends the conversation and asks the executor to stop replying.
`ao handoff-close` records the closure decision, revokes authority routes, closes
the task, and closes the channel. The human or owner decides closure separately.

Set `communication_only: true` for decision-only threads. Maintenance keeps
them in_progress after lease expiry instead of ordinary stale-claim blocking.

Each side should include a short `BRIEF` block in substantive updates:
`state`, `issue`, `human`, and `next`. The executor sends it through `reply`;
the coordinator relays it and adds its own briefing. This is a communication
convention, not a parser requirement or a new command.

## Task-ID handoff and delivery

Only a task ID is sent between sessions. Do not add greetings, handshakes, route
metadata, or a second explanation. The receiving agent runs a read-only show,
reads the latest owner instruction, and claims, continues, or ignores according
to task context. Delivery is transport-specific; acceptance is a task-state
change.

When the owner wants to stop the loop, it writes `handoff end` with
`status: the end` and sends the task ID once. The worker does no further work and
sends no acknowledgement. Only the owner or human may send `the end`.

## Handoff templates

Handoff evidence belongs in issue comments. A longer document may go in a
synchronized handoff location only when another role or machine needs it.

### dispatch

```handoff dispatch
task: <issue-id>
owner: human
worker: deepseek-flash/codex@client-a.local
coordinator: gpt-5/codex@agent-ops-server.local
project: project-a
allow: scripts/, reports/
accept: bash scripts/tests/run_all.sh | rc=0
```

`allow` is a scope hint, not a closure gate. Explain a meaningful deviation in
the comment instead of making the task impossible to finish.

### result

```handoff result
task: <issue-id>
actor: gpt-5/codex@agent-ops-server.local
status: ok
sha: 41b0ac7
files: scripts/tasks_view.py (+)
cmd: python3 -m py_compile scripts/tasks_view.py | rc=0
notes: Finished the board and documentation update.
```

`sha` is the optional original delivery commit. Include `rc=` in command
evidence when possible. A missing field is a diagnostic; the owner may still
close when available evidence is sufficient.

### verdict

```handoff verdict
task: <issue-id>
verdict: PASS
reviewer: deepseek-flash/codex@client-a.local
basis: Tests pass and the result matches the stated goal.
review_kind: external-different-model
```

If a reviewer changes files, add paired `revision_sha` and
`revision_basis` fields. The revision sha must differ from the original result
`sha`, and `revision_basis` must include command evidence.

### release

```handoff release
task: <issue-id>
worker: deepseek-flash/codex@client-a.local
status: released
reason: The next step needs access to another machine.
next: Owner should confirm the target host before reclaiming.
```

### close

A close record includes the owner, actual closer, worker, reason, evidence, and
checker diagnostic. The owner or human decides closure; the actor executing the
decision may differ. A human closure request must not be refused.

### inherit

```handoff inherit
task: <main-id>
old-actor: <old-actor>
new-actor: <new-actor>
old-session-fingerprint: <short-hash>
new-session-fingerprint: <short-hash>
signature: <model/client@machine>
subtasks: <comma-separated-ids-or-none>
```

Raw session IDs stay only in the authority route vault and are never copied
into a public handoff document or task metadata. A project may provide
`SOUL.md` for its non-technical communication and decision conventions.

### owner instruction

```handoff instruction
task: <issue-id>
owner: gpt-5/codex@agent-ops-server.local
worker: deepseek-flash/codex@client-a.local
instruction: Review the failing assertion and report a revised result.
```

The owner writes this comment and then sends the worker the task ID. Each new
instruction replaces the previous one for the current worker turn.

### notification

```handoff notification
task: <issue-id>
notification-id: nt_<id>
from: agent-ops <issue-id> coordinator
to: worker
sender-role: coordinator
recipient-role: worker
source-comment: agent-ops
sent-at: <timestamp>
signature-v1: <hmac>
human-decision: false
requires-reply: true
message: Inspect <issue-id> in the Agent Ops task channel.
```

### end

```handoff end
task: <issue-id>
owner: gpt-5/codex@agent-ops-server.local
worker: deepseek-flash/codex@client-a.local
status: the end
```

## Roles and common boundaries

- Audit evidence belongs in issue comments: dispatch, result, release, verdict,
  commands, and conclusions.
- Handoff documents for another role or machine go in a synchronized repository
  path or `handoffs/`. Project `artifacts/` contains deliverables, not agent
  audit records.
- A coordinator is the human's operational delegate for a human main task. It
  publishes and owns first-level subtasks, reports to the human, and may close
  the main task. Detailed dispatch behavior belongs to `agent-dispatch`.
- A worker reports the result on its subtask, sends the task ID to the owner,
  and continues on later instructions until the owner sends `the end`. Detailed
  execution behavior belongs to `agent-worker`.
- A subagent acts within assigned scope and is not independent review. An
  external reviewer defaults to audit-only; file changes require revision
  evidence in the verdict.
- Cross-project dispatch requires explicit human authorization. Destructive
  operations, production changes, paid calls, software installs, and remote
  state changes require explicit confirmation.
- Never put secrets, tokens, cookies, or private keys in a task board, report,
  or Git checkout.
