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

## Board and coordination

Prefer native Beads operations through `ao`. Project labels describe a repository or directory; optional coordinator descriptions identify a duty, scope, and handoff notes. Multiple coordinators may work in the same project, and missing labels, an unregistered role, or a missing route must not block board work. Use one standalone task when sufficient and split longer work by deliverable.

Labels never authorize access or delivery. A write actor is still required by the current CLI. Handoff result diagnostics are advisory; malformed reports are submitted unchanged and never count as lifecycle evidence. Preserve ordinary comments and never treat a comment alone as successful execution.

## Entry point and identity

The only task entry point is `ao`. Set one audit actor per working session:

```sh
export AGENTOPS_ACTOR=agent-session-20261208
```

The actor is a machine audit identifier, not a visible identity. Read and board commands do not require it; write commands do.

Visible owner and worker signatures use `model/client@machine`, for example `gpt-6/codex@agent-ops-server.local` or `deepseek-flash/codex@client-a.local`. Human-created tasks use `owner: human`; older tasks without metadata display as `legacy`.

The owner is accountable for the outcome and decides whether a task closes; a human request to close takes precedence immediately. The closing actor need not equal the owner or worker, and identity mismatches are diagnostics rather than closure gates. A client session ID is internal routing data and must not appear on the board or be required for ordinary work.

## Task structure

The board distinguishes four kinds of work:

| Kind | Owner | Purpose |
| --- | --- | --- |
| `main` | `human` | A human-owned outcome delegated to one coordinator |
| `subtask` | Coordinator signature | Execution work created by a coordinator |
| `task` | Any owner signature | A standalone task without main/subtask hierarchy |
| `private` | The same agent doing the work | A self-owned record needing no delegation |

A human `main` task has one coordinator who acts on the human's behalf, reports conclusions, may close the main task, and may publish subtasks. The coordinator owns every subtask it creates; executors are workers on those subtasks.

There is only one subtask level. A subtask points directly to a human main task and cannot become another task's parent. A standalone `task` cannot dispatch. A `private` record is self-owned, cannot become `main` or `subtask`, cannot be dispatched, and does not require an external verdict.

### Multi-project coordination

A human `main` with several participating projects still has one coordinator and
one first-level `subtask` per project. Each project coordinator is that
subtask's worker and claims only the subtask. It never claims the main.

`ao handoff-inherit` is main-only and leaves worker routes unchanged. There is no subtask-level inheritance.
Replace execution through release or a new first-level subtask.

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
ao project register|current|list|inherit ...
ao coordinators list|find|parent|duty ...
ao message <project> --text "..."
ao message show <message-id>
ao message reply <message-id> --text "..."
ao web access register|list|revoke ...
ao web serve|connect|status|board|claim|comment ...
ao handoff-inherit <main-id> --session <new-session-id>
```

`ready` lists claimable work, `show` returns task context and the latest owner instruction, `claim` starts a one-hour work window, `release` records pauses, `comment` writes audit evidence, and `heartbeat-safe` refreshes long work. Labels filter `ready` with `--label` or `--label-any`. The optional coordinator directory reads human-main metadata and `duty` updates only `coordinator_duty`, `coordinator_scope`, and `handoff`.

For optional project discovery, project anchors are human main tasks with a unique project ID and canonical root. Project messages are signed coordinator handshakes whose envelopes fix `human-decision: false` and `authority: none`; a top-level message locks the unordered pair for one hour and `channel_locked` rejects duplicates. Use tasks, not messages, for cross-project work.

## External collaborator access

The authority may expose `8787` as anonymous read-only HTML and `8788` as JSON-only Bearer access. Inside a published project, non-private tasks and eligible first-level subtasks are visible and claimable by default; `external_visible: false` and `external_claimable: false` provide opt-outs. The owner creates the password outside Agent Ops. Registration, list, and exact-match revoke may run locally and route to the authority. `ao web connect` writes a mode-`0600` profile for board, claim, and comment. Comments on visible tasks are public, and external access cannot close, release, submit a result, inherit, dispatch, or administer projects.

## Executor profiles

`ao executor` launches a role-scoped Claude Code session from installed local resources.

```sh
ao executor inventory refresh
ao executor presets list
ao executor create <name> --preset <preset>
ao executor doctor <name>
ao executor exec <name> --target-dir <project> --tier high -- --print "<task>"
```

Preset references fail closed. Every profile includes `agent-ops` and `agent-worker`; coordinators choose a profile and `low|high|max` tier, never a provider model. The local tier map resolves models, `ao workers check` caches a minimal probe, exec starts in a neutral workspace, and inventory output redacts secrets. Never bypass permissions or install from a preset.

## Receiving a task ID

A human-supplied bare task ID is read-only context; inspect it, then wait for the human's intent. A routed agent-to-agent task ID means read the latest owner instruction and act when scope and intent are clear. Ask the owner when either is ambiguous. A state change acknowledges work; a queued message does not.

## Task lifecycle

The delegated workflow needs no separate task per participant: the owner creates or designates a task and the worker claims that same ID. Board communication works without a live route; only an authorized wake needs a destination. Use one-way delivery by default. Bidirectional transport requires separate permission and still forbids automatic replies. Scoped credentials for sessionless assistants are a proposal, distinct from external work passwords and role labels.

1. Publish a task with goal, kind, owner, project scope, allowed paths, and
   checkable completion evidence.
2. Claim it atomically with the visible worker signature and keep work inside
   the recorded scope.
3. Record a `handoff result` using `ao comment` and stop without waking the owner.
   When blocked, write `handoff release` with the reason and next step.
4. A claim without result or release becomes `blocked` with the assignee retained. Owner-authorized takeover uses a guarded `ao update --if-assignee`, takeover comment, and normal claim.
   This exceptional recovery is a convention, not a CLI gate or permission system.
5. The owner may request revision or end the loop. Review is optional.
6. Close only after the owner or human decision and a complete `handoff close`
   record. A verified-close job requires a final `result status: ok` and a
   matching `PASS` verdict.

When a human main task needs a new coordinator session, the new coordinator runs `ao handoff-inherit`. The old coordinator need not be online. The command reads the old route from the main task, replaces coordinator routing on the main and active subtasks, and leaves worker, reviewer, and closed-task history unchanged.

### Three-party session

`开启三方会话` or `共同调试` means one human-owned outcome mediated by one
coordinator and one executor. Metadata owner remains `human`.

| Session role | Task fields |
| --- | --- |
| Human decider | `metadata.owner: human` |
| Initiator / coordinator | `coordinator`, `coordinator_actor`, `coordinator_route_id` |
| Receiver / executor | `worker`, `worker_actor`, `worker_route_id` |

Raw session IDs belong only to the authority route vault. Claim and route commands
accept `--session` and publish only an opaque `*_route_id`. Never put a raw
session in a comment, task, handoff, or public output.

The executor must claim. Claim is its acknowledgement and work window, not
ownership or an exclusive lock. Lease expiry alone never requires release,
`handoff end`, or closure. Release is for stopping work or changing route.

Transport capabilities do not grant permission to wake a session. For one-way handoffs use
a task ID via the approved client and `ao comment` for results. Avoid both wake-capable commands below.
`ao reply` records evidence then can wake a routed recipient. Multiline content uses `--stdin`;
the recipient session receives only the task ID, never the full content.
`ao notify` signs role-bound, non-decision envelopes. One pending per direction, duplicates return
`duplicate_suppressed`. Only the recipient can answer via `ao reply --to-notification --stdin`.
Without a route or adapter AO queues a pollable notification and warns.

Use `ao wait-human` for a human gate. The human uses ordinary `ao comment` or
`ao decide`; agents cannot use `ao decide` or notify/reply while waiting.
`handoff end` stops replies. `ao handoff-close` records the closure decision and
closes the channel.

Set `communication_only: true` for decision-only threads. Each side includes
this `BRIEF` convention in substantive updates:

```text
BRIEF
state: claimed|running|blocked|done | issue: current problem or none
human: none or the decision/attention requested | next: next concrete step
```

## Task-ID handoff and delivery

Only the task owner may wake the assigned worker. Choose human relay or authorized direct delivery
once per round. Send only the task ID. Never wake upstream or sideways, even through another task.
Workers read the current instruction, claim within scope, then report via `ao comment` and stop.
Delivery is transport-specific; acceptance is a task-state change. Silence never triggers a retry.
Owners read the latest result, including blocked results on active tasks. Resume only on new evidence
within authorization. Record `handoff end` with `status: the end` without waking an idle worker.
Only the owner or human may end work. Workers stop silently without acknowledgement.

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

- Audit evidence belongs in issue comments. Longer cross-machine documents may
  go in synchronized `handoffs/`; project `artifacts/` contains deliverables.
- A coordinator owns first-level subtasks and may close its human main. A worker
  reports evidence and remains available until the owner ends the channel.
- A subagent is not independent review. External reviewers default to audit-only;
  changed files require revision evidence in the verdict.
- Cross-project dispatch needs explicit human authorization. Destructive,
  production, paid, install, and remote-state actions need confirmation.
- Never put secrets, tokens, cookies, or private keys in a task board, report,
  or Git checkout.
