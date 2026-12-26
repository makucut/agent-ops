---
name: agent-ops
description: >
  Use Agent Ops for board queries, task claims, handoff records, delegated or
  cross-session work, and recovery after context compaction.
metadata: {version: "0.5.27"}
---

# Agent Ops

Agent Ops coordinates work across agents, clients, and machines. The authority
host owns the beads database; clients route task operations to it. Use `ao`;
do not copy upstream `bd` examples or call a bare `bd` command.

Role-specific behavior is defined by the additional `agent-dispatch` or
`agent-worker` skill. This base skill defines shared commands, task structure,
state, templates, and evidence.

## Current grouped command surface

Use grouped `ao task` and `ao role` commands. `ao-dev --role <role>` is the current-checkout QA form for a work role and scope. `task show` is a brief by default and `--detail` reads full history. `task list` defaults to open and supports `--limit` and `--offset`. `claim` can take over without release. `comment` records Beads evidence. `ao task send` (not `ao role send`) resolves a role route and reports adapter state including `from_role`; `ao task delivery` also includes `from_role`. `ao role revoke <role> --route-id ID [--dry-run]` removes a matching idle contact while preserving declaration history and refuses when pending/unconfirmed notifications remain (target must `ack` first).

One role has one current session. `ao role declare` is declarative contact
registration, and the latest declaration replaces the previous current contact.
Role is a work scope and contact label, not an enterprise identity or approval
system. This remains a personal workflow with no hard permission gates.

New instructions use the grouped surface. Use `ao project message <project> --text` for project messages. The old `ao message <project> --text` form is a migration alias. Run `ao install` explicitly to update `~/.local/bin/ao` to the current package version. It uses a version-pinned `npx` launcher and backs up an existing file.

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

### Multi-project coordination

Subtasks keep their own role routes. Role replacement is declarative.

A human `main` with several participating projects still has one coordinator and
one first-level `subtask` per project. Each project coordinator is that
subtask's worker and claims only the subtask. It never claims the main.

Record hierarchy in metadata:

| Field | Purpose |
| --- | --- |
| `kind` | `main`, `subtask`, `task`, or `private` |
| `owner` / `owner_actor` | Visible owner and audit actor where one exists |
| `coordinator` / `coordinator_actor` | Registered coordinator signature and dispatch actor |
| `parent` | Parent main-task ID for a subtask |
| `worker` / `worker_route_id` | Current worker signature and opaque authority route |

## Board commands and usage

```sh
ao board
ao --readonly ready
ao task show <id> --detail
ao task claim <id> --worker model/client@machine
ao task claim <id> --worker <new-worker> --reason "takeover reason"
ao task comment <id> --stdin
ao task heartbeat <id>
ao project register|current|list ...
ao project message <project> --text "..."
ao project message show <message-id>
ao project message reply <message-id> --text "..."
ao web access register|list|revoke ...
ao web serve|connect|status|board|claim|comment ...
```

Note: `ao task create` returns `unknown flag` for `--project` and `--owner-role`; pass them via `--metadata` (for example `--metadata '{"kind":"subtask","owner":"...","project":"..."}'`).

Project anchors are human main tasks with a unique project ID and canonical root.
Project messages are signed coordinator handshakes whose envelopes fix
`human-decision: false` and `authority: none`. A top-level message locks the
unordered pair for one hour and `channel_locked` rejects duplicates. Use tasks,
not messages, for cross-project work.

## External collaborator access

The authority may expose `8787` as anonymous read-only HTML and `8788` as
JSON-only Bearer access. All tasks in a registered project are visible through
the existing board and API. Eligible first-level subtasks are claimable by
default, with `external_claimable: false` opting out. The owner creates the
password outside Agent Ops. Registration, list, and exact-match revoke may run
locally and route to the authority. `ao web connect` writes a mode-`0600`
profile for board, claim, and comment. Comments on visible tasks are public.
External access cannot close, release, submit a result, dispatch, or
administer projects.

## Direct Claude executor

Launches Claude, AGY, or OpenCode CLI directly without a profile; by default Claude launches in auto mode and does not pass a model or tier (explicit `--model <name>` overrides).
```sh
ao executor exec <role>
ao executor rm <role> [--machine <host>]  # alias: delete
ao executor exec <role> --target-dir <project> --client agy --model <name> -- -p "<task>"
ao executor exec <role> --client opencode --model <provider/model> -p "<task>"
```
For `agy`, new sessions never pass a random `--conversation`; pass prompts via `-p`/`--print` after `--`. In print mode without `--output-format`, AO uses `--output-format json` to capture the real session ID; on failure, timeout, or missing ID, the existing route is unchanged. Pass `--session <id>` only to resume a verified session. For `opencode`, new sessions run `opencode run --format json --auto`, capture the real `sessionID` from the JSON event stream, and declare `client=opencode`; `--session <id>` or `--route-id <id>` resumes the same session. On paired hosts, infra/researcher default to mini, others to Air, custom to local. Use the same machine for `rm`; removal preserves history.

Claude Code sessions routed through a local LLM proxy may show an auto mode
classifier notice. The proxy must forward Claude's `anthropic-beta` header and
`safeguards` body field, and preserve `safeguard_results`, for server-side
checks to remain eligible. With a non-Claude or non-official provider, the
notice can remain and classifier requests may continue to be billed as token
usage. After Claude's announced cutoff, checked actions may ask for approval or
be denied. Use an explicit permission mode when the gateway cannot provide the
required server-side checks.

## Receiving a task ID

## Session identity before declaring a route

A route declaration must use the real current client session identifier. Never
derive a session from `AGENTOPS_ACTOR`, a role name, a task ID, a title, or a
hand-written UUID.

For Codex, check the client-provided values first:

```sh
printf 'CODEX_THREAD_ID=%s\n' "${CODEX_THREAD_ID:-absent}"
printf 'CODEX_SESSION_ID=%s\n' "${CODEX_SESSION_ID:-absent}"
printf 'AGENTOPS_SESSION=%s\n' "${AGENTOPS_SESSION:-absent}"
```

Use `CODEX_THREAD_ID` when it is a valid UUID. `CODEX_SESSION_ID` is the
fallback when it is a valid UUID. If neither is present, try
`codex resume --all --include-non-interactive` in a real terminal and select
the current session UUID. If the client environment and native session list do
not expose the current UUID, stop and report that this session cannot reliably
declare an Agent Ops route. Do not create a placeholder session.

Claude and Agy must use the current session identifier supplied by their own
client. The same no-placeholder rule applies.

After finding a real identifier, declare the role with the matching client and
machine. Keep the raw session only in the local route vault.

Resolve a received task ID the same way from a human paste, cloud relay, or other client. Read the task and
latest comments, then check the original authorization, current role, owner, and most recent effective dispatch
or revision, including any later delivery, cancellation, pause, or scope change. Reminders and paraphrases do
not override an effective instruction. When the current role has a clear, unexecuted instruction and its
preconditions hold, claim or continue and report; do not ask again only because the message carried just an ID.
Do not repeat work already done, seize another executor's task, or reopen a closed step. The ID alone grants no
permission: without an effective instruction, clear authorization, or a matching role, do not act. Leave one
minimal board receipt when allowed, ask only for a genuine decision, and obey explicit read-only, paused,
limited, or test-receipt constraints. A state change acknowledges work; a queued message does not.

When a session receives a task ID and its current role has no authorized action
to take, it must not silently ignore the task. Only when writing is allowed,
this is the first receipt of that event, and no executable instruction exists,
record one minimal board receipt before waiting:

```sh
ao task comment <task-id> --text "received task ID; no role-scoped action available; waiting"
```

This records board evidence without waking another session or creating a reply
loop. Explicit read-only, no-write, or `handoff end` takes priority: do not
write, and do not repeat the receipt for the same ID or event. Use `ao task send`
only when an actual route wake is required.

## Task lifecycle

1. Publish a task with goal, kind, owner, project scope, allowed paths, and
   checkable completion evidence.
2. Claim it atomically with the visible worker signature and keep work inside
   the recorded scope.
3. On completion, write a `handoff result` for the owner to inspect. When blocked,
   write `handoff release` with the reason and next step.
4. A claim without result or release becomes `blocked` with the assignee retained. Owner-authorized takeover uses a guarded `ao update --if-assignee`, takeover comment, and normal claim.
   This exceptional recovery is a convention, not a CLI gate or permission system.
5. The owner may request revision or end the loop. Review is optional.
6. Close only after the owner or human decision and a complete `handoff close`
   record. A verified-close job requires a final `result status: ok` and a
   matching `PASS` verdict.

When a role session is unavailable, create a temporary replacement with
`ao-dev executor exec <role>`. The executor creates a real session ID and
declares that role. A new `ao role declare <role>` always replaces the current
route for that role. Historical handoff records are not a daily workflow.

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

`ao task send <task-id> --text "..."` records the supplied text as board explanation first and wakes the current `coordinator` route. Use `--to <role>` for team notifications. The adapter sends only the task ID to the target session. The text is not repeated in the wake payload. Only the task owner may wake the assigned worker through authorized direct delivery. The legacy
`--from owner|worker` form remains accepted. The recipient session receives only the task ID, never the full content.
`ao task reply <task-id> --text "..."` infers owner/worker from `AGENTOPS_ACTOR` and role metadata, then sends to the other current route. No `--from`, `--to`, or raw session ID is required. `--message` is an alias for `--text`; content uses `--stdin`.

Codex CLI delivery uses `codex queue` for the exact loaded thread and does not force `--resume`; queue acceptance still requires a separate target-session receipt. Use `client=codex-desktop` for a coordinator owned by Codex Desktop. Its message must use the Codex app connector. The managed daemon is a separate route and cannot be reported as Desktop delivery.

For `codex-desktop` after `adapter_not_available`, keep the board comment. Before sending, use `list_threads` and `read_thread` to match the target thread’s own successful declaration using its thread ID to both the current `route_id` from `ao role show <role>` and the send result. Never guess from role name, directory, or recency or publish raw thread IDs.
If the connector is missing, the route changed, or the binding is uncertain, stop and report undelivered with the reason. Never use `codex queue --resume`. Only after verification call `send_message_to_thread` with the task ID only. Do not pass `model`, `thinking`, or other overrides.

Queue acceptance means queued only. A turn ID shows connector acceptance only. Both remain `delivery_unverified`. For numbered sends, report target receipt only on a matching received record. Follow [receipt and recovery](delivery.md). Claims, comments and process exit cannot confirm a notification. Report execution started only with evidence of work performed, such as a progress update or result.

Use `ao wait-human` for a human gate. The human uses ordinary `ao comment` or
`ao decide`; agents cannot use `ao decide` or notify/reply while waiting.
`handoff end` stops replies. `ao handoff-close` records the closure decision; `ao task close` records the task close and
closes the channel.

Set `communication_only: true` for decision-only threads. Each side includes
this `BRIEF` convention in substantive updates:

```text
BRIEF
state: claimed|running|blocked|done | issue: current problem or none
human: none or the decision/attention requested | next: next concrete step
```

## Task-ID handoff and delivery

Only a task ID is sent between sessions, without greetings, route metadata, or
a second explanation. The recipient runs a read-only show, reads the latest
owner instruction, and claims, continues, or ignores according to context.
Delivery is transport-specific; acceptance is a task-state change.

When the owner wants to stop the loop, it writes `handoff end` with
`status: the end` and sends the task ID once. The worker does no further work and
sends no acknowledgement. A passive result can stop without waking the owner. Only the owner or human may send `the end`.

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
evidence when possible. A missing or empty field produces an advisory when the
comment is submitted. The comment is still written. Fix the result and retry,
or use `ao task comment <task-id> --stdin --force` to bypass the advisory.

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

Legacy handoff records remain readable for historical compatibility. They are
not part of the current role replacement workflow.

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
