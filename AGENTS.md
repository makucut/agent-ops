# Agent Ops Protocol

Agent Ops is the canonical coordination protocol for this repository. The
authority host owns the beads database; clients route task operations to it.
Both roles use the same checkout and the same `agent-ops` skill.

This directory contains coordination state, scripts, deployment files, and
handoff records. It is not a product repository.

## Entry point and identity

The only task entry point is `ao`, which resolves to:

```sh
ao
```

`deploy/install.sh` installs `ao` as a stable symlink to
`scripts/agentops_bd.sh` in this checkout. The checkout may live at any path.

Set one audit actor per working session:

```sh
export AGENTOPS_ACTOR=agent-session-20261207
```

The actor is a machine audit identifier, not a visible identity. Read and
board commands do not require it. Write commands do.

Visible owner and worker signatures use `model/client@machine`, for example
`gpt-5/codex@agent-ops-server.local` or
`deepseek-flash/codex@client-a.local`. Human-created tasks use
`owner: human`; older tasks without metadata display as `legacy`.

The owner is accountable for the outcome and decides whether a task closes. A
human request to close takes precedence immediately. The actor that executes
the close does not have to equal the owner or worker; identity mismatches are
diagnostics, not a closure gate. Every close must write a `handoff close`
record with the owner, actual closer, worker, reason, evidence, and checker
result before the task status changes.

A client session ID is internal routing data. Store it when known, but do not
put it on the board or require it for ordinary task work.

## Task structure

The board distinguishes four kinds of work:

| Kind | Owner | Purpose |
| --- | --- | --- |
| `main` | `human` | A human-owned outcome delegated to one coordinator |
| `subtask` | Coordinator signature | Execution work created by a coordinator |
| `task` | Any owner signature | A standalone task without main/subtask hierarchy |
| `private` | The same agent doing the work | A self-owned record that needs no delegation |

A human `main` task requires a registered `coordinator`. The coordinator acts
on the human's behalf, reports progress and conclusions to the human, may close
the main task, and may publish subtasks. The coordinator may also do the work
itself without creating a subtask. The coordinator is the owner of every
subtask it creates; executors are the workers on those subtasks.

There is only one subtask level. A subtask must point directly to a human main
task. An executor cannot use its subtask as the parent of another task; if more
work is needed, it reports back to the coordinator, who can publish another
subtask under the original main task.

A standalone `task` cannot dispatch. If a human outcome needs delegated work,
first keep or create a human-owned `main` task and register its coordinator.
A subtask owner cannot use that ownership to create another hierarchy level.

`private` is the light record mode for work an agent is doing itself and only
wants visible on the board. Mark or claim it with:

```sh
ao private <id> --owner model/client@machine [--session <id>]
```

This atomically claims the task and records the same visible signature as
`owner` and `worker`. It cannot be converted into a `main` or `subtask`, and it
cannot be dispatched. The owner controls its status and closure. A private
task does not need a coordinator or external verdict; when there is no verdict,
the owner records the result and closing evidence itself.

Record the hierarchy in metadata:

| Field | Purpose |
| --- | --- |
| `kind` | `main`, `subtask`, `task`, or `private` |
| `owner` / `owner_actor` | Visible owner and audit actor where one exists |
| `coordinator` / `coordinator_actor` | Registered coordinator signature and required dispatch actor |
| `coordinator_client` / `coordinator_machine` | Coordinator adapter and machine route |
| `coordinator_session` | Internal coordinator session route |
| `parent` | Parent main-task ID for a subtask |

An explicit `kind` wins. A task with `parent` is displayed as `subtask`;
otherwise an old or unclassified task is displayed as `task`. The hierarchy
organizes responsibility and reporting. It is not a new closure gate.

## Board

Use `ao board` for the recent view. It shows all doing, review, and blocked
tasks; the most recent 8 todo items; and the most recent 5 closed items. The
columns are ID, task, kind, owner, worker, status, and recent activity. Session
IDs are neither useful nor displayed. Rows are grouped by visible owner, so a
private task naturally appears under the agent signature that owns it.

Labels are optional filters:

```sh
ao ready --label project-a
ao ready --label-any project-a project-b
```

## Receiving a task ID

When a human sends only a task ID and does not state an intent, do not claim,
close, edit, execute, or notify anyone. First inspect it read-only:

```sh
ao --readonly show <id> --json
ao board
```

Summarize the current state and ask what the human wants: inspect, claim,
continue, delegate, release, or close. A bare human-supplied ID is not an
instruction.

A routed agent-to-agent handoff is different: a message containing only a task
ID means "read this task". The receiver reads the latest owner instruction or
assignment in the task, then acts only when that context is clear. If the
intent is still ambiguous, ask the owner instead of guessing.

## Choose the collaboration mode

Use the lightest mode that gives useful confidence:

1. Work directly in the current session for small, tightly coupled changes.
2. Use a native subagent for parallel or internal work that the parent session
   can merge. A subagent is still the same agent perspective and is not an
   independent review.
3. Start or notify an external session when you need different judgment:
   another model, client, or machine; browser or GUI access; a comparison of
   designs; security review; or review of a core business change.

External review is encouraged for uncertain architecture, high-impact changes,
and security-sensitive work. It is evidence, not a closure gate. Record an
optional `review_kind` in the verdict so reliability can be compared:
`self`, `subagent`, `external-same-model`, or `external-different-model`.

Start with the current session or a subagent when that is enough. Do not launch
another whole agent merely to decorate a trivial change.

## Lifecycle

1. Publish a task with a goal, kind, owner, and checkable completion evidence.
   For a human main task, the coordinator registers itself before it dispatches
   any work.
2. Claim it atomically:

   ```sh
   ao claim <id> --worker gpt-5/codex@agent-ops-server.local \
     --session <client-session-id>
   ```

   The claim records the worker, start time, and optional session route. The
   session ID may be omitted when the client does not expose one.
3. The normal work window is one hour. Long-running steps may be recorded with
   activity, but a five-minute heartbeat is not required.
4. On completion, add a `handoff result`, then report it to the owner. On a
   subtask, notify the registered coordinator route:

   ```sh
   ao notify <id> --to coordinator
   ```

   The notification body remains only the task ID. For a private or otherwise
   self-owned task, the result comment itself is the report. If work must pause,
   add a `handoff release` and explain the next step.
5. If a claim remains without result or release for more than one hour,
   maintenance changes the status to `blocked` and keeps the assignee. It does
   not return the task to ready and does not dispatch it automatically.
   `private` tasks are owner-controlled and are not changed by maintenance.
6. The owner may send another instruction, ask a question, request a revision,
   or end the worker loop using the blocks below. Each follow-up is written in
   the task and then sent with a task-ID-only notification.
7. Review is optional. The owner may delegate execution or review, or complete
   and verify the work themselves.
8. Close with:

   ```sh
   ao handoff-close <id> --notes "conclusion and evidence"
   ```

   The owner or a human decides closure, with or without an external verdict.
   Any actor may execute that decision; it records the owner, closer, worker,
   reason, evidence, and checker result. If no verdict exists, the owner or
   human supplies the conclusion and evidence in `--notes` or an issue comment.
   A human request to close must not be refused.
9. A daily verified-close job only closes tasks that already have a final
   `result status: ok` followed by a `PASS` verdict. It does not infer approval
   for ordinary tasks and does not touch `private` tasks.

There is no hourly polling, no automatic assignment, and no automatic
reopening. Maintenance runs every ten minutes and is intentionally limited to
marking stale claims `blocked`.

## Coordinator registration and dispatch

The coordinator registers its visible identity, current audit actor, and
session on the human main task:

```sh
export AGENTOPS_ACTOR=coordinator-session-20261207

ao register-coordinator ao-main \
  --signature gpt-5/codex@agent-ops-server.local \
  --session <coordinator-session-id>
```

This writes `kind=main`, `owner=human`, the coordinator route, and
`coordinator_actor`. Registration is required only when the coordinator wants
to dispatch cross-session work. The coordinator can instead finish the human
main task directly. Registration rejects a task that is not explicitly owned by
`human` and any existing non-main kind.

Only the actor recorded in `coordinator_actor` can dispatch from that main
task. `dispatch` requires a fully registered parent, creates one
coordinator-owned subtask, and sends only the subtask ID to the worker session:

```sh
ao dispatch ao-subtask \
  --worker deepseek-flash/opencode@client-a.local \
  --session <worker-session-id> \
  --parent ao-main
```

The command records `kind=subtask`, `owner=<registered coordinator>`,
`parent=ao-main`, and the worker route. It rejects a different actor, an
unregistered parent, a closed task, a human-owned task, and a subtask used as
a new parent.

## Session routing and notification

Routing metadata keeps session details out of the board:

| Field | Purpose |
| --- | --- |
| `coordinator` / `coordinator_session` | Coordinator signature and session |
| `coordinator_client` / `coordinator_machine` | Adapter and target machine |
| `worker` / `worker_session` | Current worker signature and session |
| `worker_client` / `worker_machine` | Adapter and target machine |
| `reviewer` / `reviewer_session` | Optional reviewer route |
| `reviewer_client` / `reviewer_machine` | Reviewer adapter and target machine |

Use `register-coordinator` for the primary coordinator route. Save another
route directly when managing that role outside the main-task registration:

```sh
ao route ao-xxxx --role worker \
  --signature deepseek-flash/opencode@client-a.local \
  --session <id>
```

`dispatch` inherits the coordinator route from the registered main task. The
owner of a subtask is the coordinator, not the human and not the executor.

The target client session must already be running or resumable. Process
creation differs by client and is not invented by `dispatch`; register the
session that actually exists.

Send a later nudge to one role:

```sh
ao notify ao-xxxx --to coordinator
ao notify ao-xxxx --to worker
ao notify ao-xxxx --to reviewer
```

The message body is only `ao-xxxx`. Do not add greetings, handshakes, or a
second explanation. The receiving agent runs `ao show ao-xxxx`, reads the
latest owner instruction, and then claims, continues, or ignores according to
that task context.

Delivery states have different meanings:

- `queued`: the message reached the client queue.
- `received`: the receiving actor claimed the task or otherwise changed its
  state.
- `completed`: the actor wrote a result.

No state change means the task was not accepted, even if the message was
queued.

Built-in adapters currently cover Codex, OpenCode, Claude Code, and
Antigravity (`agy`). A machine route is local when its name matches this host;
otherwise it is resolved through the ignored
`config/agentops-routes.json`. Use
`config/agentops-routes.json.example` as the public template.

Delivery failures are returned directly and recorded as compact metadata:
`no-route`, `machine-unreachable`, `client-not-installed`,
`session-not-found`, or `queue-rejected`. Use `ao stats` to compare route
activity and failures. Poor delivery reliability may downrank a node, but must
not become a task-closure gate.

### Owner-worker loop

After a `handoff result`, the executor reports back to the owner with the
task-ID-only notification. The owner can keep the same worker session:

1. Write a `handoff instruction` comment on the task.
2. Notify the worker with `ao notify <id> --to worker`.
3. The worker reads the latest instruction, does the requested step, writes a
   new `handoff result`, and notifies the owner again.

Repeat while useful. When the owner wants to stop the loop, write a
`handoff end` comment and notify the worker once with the task ID. Receiving
`the end` means the worker performs no further work and sends no reply or
acknowledgement; it stops that executor conversation silently. The owner then
decides whether to close the task.

Only the owner or human may send `the end`. The task ID remains the only
message payload in every direction.

## Handoff templates

Handoff evidence belongs in issue comments. A longer document may be placed in
a synchronized handoff location only when another role or machine needs it.

### dispatch

```handoff dispatch
task: <issue-id>
kind: subtask
owner: gpt-5/codex@agent-ops-server.local
parent: <main-task-id>
worker: deepseek-flash/opencode@client-a.local
coordinator: gpt-5/codex@agent-ops-server.local
allow: scripts/, reports/
accept: python3 scripts/tests.py | rc=0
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

`sha` is the optional original delivery commit. Every command should include
`rc=` where possible. A missing field is shown as a diagnostic; the owner may
still close when the available evidence is sufficient.

### release

```handoff release
task: <issue-id>
worker: gpt-5/codex@agent-ops-server.local
status: released
reason: The next step needs access to another machine.
next: Owner should confirm the target host before reclaiming.
```

### verdict

```handoff verdict
task: <issue-id>
verdict: PASS
reviewer: deepseek-flash/codex@client-a.local
basis: Tests pass and the result matches the stated goal.
review_kind: external-different-model
```

If the reviewer adds a revision commit, record it after the original result:

```handoff verdict
task: <issue-id>
verdict: PASS
reviewer: deepseek-flash/codex@client-a.local
basis: The original delivery passed; a small documentation revision was added.
revision_sha: 4fbe01b
revision_basis: python3 scripts/tests.py | rc=0
```

`revision_sha` and `revision_basis` must appear together. When they are present,
the original result includes `sha`; the revision sha must differ from it and
the revision basis includes command evidence.

### owner instruction

```handoff instruction
task: <issue-id>
owner: gpt-5/codex@agent-ops-server.local
worker: deepseek-flash/opencode@client-a.local
instruction: Review the failing assertion and report a revised result.
```

The owner writes this comment and then notifies the worker with the task ID.
Each new instruction replaces the previous one for the current worker turn.

### end

```handoff end
task: <issue-id>
owner: gpt-5/codex@agent-ops-server.local
worker: deepseek-flash/opencode@client-a.local
status: the end
```

The owner writes this block and sends the task ID once. The worker does not
reply, acknowledge, claim, or edit the task again; it ends silently.

## Roles and evidence

- Audit evidence belongs in issue comments: dispatch, result, release, verdict,
  commands, and conclusions.
- Handoff documents for another role or machine go in a synchronized repository
  path or `handoffs/`.
- Project `artifacts/` contains deliverables, not agent audit records.
- For a human main task, the coordinator is the human's operational delegate.
  It registers before dispatching, publishes and owns subtasks, reports back to
  the human, and may close the main task. It has no extra hard power over
  unrelated tasks.
- A subtask owner is the coordinator. The executor is a worker and reports the
  result on the subtask, notifies the coordinator, and continues on later owner
  instructions until the owner sends `the end`.
- A subagent acts only within the assigned scope and is not independent review.
  Scope changes are explained in a comment or conversation; the owner may
  continue, reassign, or close.
- An external reviewer defaults to audit-only. If it changes files, record the
  revision with `revision_sha` and `revision_basis` in the verdict.
- Destructive operations, production changes, paid calls, software installs,
  and remote state changes require explicit confirmation. Never put secrets,
  tokens, cookies, or private keys in a task board, report, or Git checkout.

## Directory conventions

| Path | Purpose |
| --- | --- |
| `.beads/` | Authority-only beads database |
| `TASKS.md` | Generated read-only board |
| `scripts/` | `ao`, board, handoff, and maintenance implementation |
| `config/` | Public examples and ignored local configuration |
| `deploy/` | Installation, launchd, and optional reminder bridge |
| `handoffs/` | Synchronized cross-role handoff documents |

The authority may keep long-lived reports under `reports/`. Clients should put
audit evidence in issue comments instead of creating a second report archive.

## Maintenance and validation

- `com.agentops.bd-sync` synchronizes the authority database every 10 minutes.
- `com.agentops.bd-maintenance` marks stale non-private work `blocked`; it never
  dispatches and never changes private records.
- `com.agentops.daily-close` runs at 09:15 local time and only closes verified
  non-private `result status: ok` plus `PASS` cases.
- Manual owner/human closure does not wait for daily close. Any actor may
  execute it, but the decision and a complete `handoff close` record come
  first.
- If the board and database disagree, trust beads and issue comments, then
  regenerate `TASKS.md`; do not edit it by hand.

## Feedback

If the protocol and implementation disagree, create an issue with the observed
behavior and reproduction command, then explain it in the conversation. Do not
silently bypass the entry point or change the source of truth to make one task
look complete.
