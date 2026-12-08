# Agent Ops Protocol

Agent Ops is the canonical coordination protocol for this repository. The
authority host owns the beads database; clients route task operations to it.
Both roles use the same checkout and the same `agent-ops` skill.

This directory contains coordination state, scripts, deployment files, and
handoff records. It is not a product repository.

## Coordinator Role Boundary

A coordinator defaults to the project scope recorded on the human-owned task.
The project is the target repository, product, or system named by the task
description, metadata, or label. The coordinator may register and track work in
any project, but it may not dispatch a worker into another project by inference.

Cross-project dispatch requires human authorization through one of these paths:

1. The human explicitly instructs the coordinator to dispatch the named work.
2. The coordinator asks the human and receives an affirmative answer before
   dispatch.
3. A pre-registered human-owned task already contains a dispatch instruction
   that names the target project and authorized scope.

Record the authorization evidence in the dispatch comment. If no path applies,
the coordinator stops and asks; project ownership does not create cross-project
authority.

## Role Detection

Role comes from task metadata, not from what an agent calls itself:

- If you created or own the task, you act as coordinator. You plan, dispatch,
  track, review, and close according to the task boundary.
- If you claimed the task as worker, you execute it and write a result. You do
  not dispatch sub-tasks or expand the project scope.
- If a task has no owner metadata and no assignee, read its description, then
  ask the human before acting.

### Correct coordinator sequence

```sh
export AGENTOPS_ACTOR=coordinator-session-20261208

ao create "Fix install layout" \
  --type task \
  --labels agent-ops \
  --metadata '{"kind":"subtask","owner":"gpt-5/codex@server.local","parent":"ao-main","project":"agent-ops"}'

ao comment ao-subtask --stdin <<'EOF'
```handoff dispatch
task: ao-subtask
owner: human
worker: deepseek-flash/codex@client-a.local
coordinator: gpt-5/codex@server.local
project: agent-ops
allow: scripts/, reports/
accept: bash scripts/tests/run_all.sh | rc=0
```
EOF

# Send only `ao-subtask` through the existing client transport. Then wait.
ao --readonly show ao-subtask --json
ao handoff-close ao-subtask --notes "PASS: tests passed and scope matches dispatch"
```

### Correct worker sequence

```sh
ao --readonly show ao-subtask --json
ao claim ao-subtask --worker deepseek-flash/codex@client-a.local

# Execute only the instruction in the task. Then record evidence.
ao comment ao-subtask --stdin <<'EOF'
```handoff result
task: ao-subtask
actor: deepseek-flash/codex@client-a.local
status: ok
files: scripts/install.sh (M)
cmd: bash scripts/tests/run_all.sh | rc=0
notes: Delivered within the project and allow scope.
```
EOF

# Send only `ao-subtask` to the owner through the existing client transport.
```

### Incorrect examples

- A worker creates another task and tries to dispatch it. Only the coordinator
  may create and dispatch under the human main task.
- A coordinator dispatches a worker into project B because project A is done.
  That cross-project dispatch is invalid without human authorization.
- An agent receives a bare task ID with no owner or assignee and immediately
  claims it. It must first inspect the task and ask the human.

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

A `private` record is the light mode for work an agent does itself. Create it
as an ordinary task with `kind=private`, then claim it with the same visible
signature as owner and worker. It cannot become a `main` or `subtask` and
cannot be dispatched. Its owner records result and closing evidence directly;
external review is not required.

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

1. Publish a task with a goal, kind, owner, project scope, and checkable
   completion evidence.
2. Claim it atomically:

   ```sh
   ao claim <id> --worker gpt-5/codex@agent-ops-server.local \
     --session <client-session-id>
   ```

   The claim records the worker, start time, and optional session route. The
   session ID may be omitted when the client does not expose one.
3. The normal work window is one hour. Long-running steps may be recorded with
   activity, but a five-minute heartbeat is not required.
4. On completion, add a `handoff result`, then send only the task ID to the
   owner through the existing client transport. For a private or otherwise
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

## Coordinator dispatch flow

Before dispatch, confirm the human-owned main task, the coordinator metadata,
the target project, and the completion check. For same-project work:

```sh
ao comment ao-subtask --stdin <<'EOF'
```handoff dispatch
task: ao-subtask
owner: human
worker: deepseek-flash/codex@client-a.local
coordinator: gpt-5/codex@server.local
project: agent-ops
allow: scripts/, reports/
accept: bash scripts/tests/run_all.sh | rc=0
```
EOF
```

For cross-project work, apply Coordinator Role Boundary first and quote the
human authorization in the dispatch comment. A dispatch comment is evidence,
not authorization by itself.

Send the new task ID alone through the already-running or resumable client
transport. Do not put instructions, greetings, or route metadata in the message.
The receiving agent reads the task and follows its owner instruction.

## Task-ID handoff and delivery

A message containing only a task ID means "read this task". The receiver runs a
read-only show, reads the latest owner instruction, then acts only when the
scope and intent are clear. If either is ambiguous, it asks the owner instead of
guessing. A claim or other task-state change is the acknowledgement.

A bare task ID from a human is different: inspect the task read-only and ask
what the human wants before claiming, editing, executing, or closing.

Delivery is transport-specific. A queued message is not acceptance; acceptance
is shown by a task-state change. A result means the current turn finished. The
owner may write a `handoff instruction`, send the task ID once, and repeat the
loop. To end it, the owner writes `handoff end` with `status: the end` and sends
the task ID once. The worker then does no further work and sends no reply.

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
  It follows Coordinator Role Boundary, publishes and owns subtasks, reports
  back to the human, and may close the main task. It has no extra hard power
  over unrelated projects.
- A subtask owner is the coordinator. The executor is a worker and reports the
  result on the subtask, sends the task ID to the coordinator, and continues on
  later owner instructions until the owner sends `the end`.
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
