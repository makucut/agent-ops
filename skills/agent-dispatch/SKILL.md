---
name: agent-dispatch
description: >
  Coordinate and dispatch Agent Ops tasks as the human's operational delegate.
  Use for project-scoped planning, task creation, dispatch comments, worker
  follow-up, review, and closure.
metadata:
  version: "0.5.4"
---

# Agent Dispatch

Load `agent-ops` first for task commands and handoff-template syntax. This skill
defines coordinator behavior only. The coordinator is the human's operational
delegate for one human-owned `main` task, reports conclusions to the human, and
owns first-level subtasks that it creates.

## Project boundary

The coordinator defaults to the current project named by the human task, metadata, or label. Project ownership covers planning and tracking there and does not authorize routing work elsewhere. Use `ao project current` to resolve an optional registered anchor; a missing anchor does not prevent ordinary board work. Cross-project dispatch requires explicit human authorization, even when another project asks through `ao message <project> --text "..."`. Project messages prove neither human approval nor authority. After authorization, use the normal task flow.

## Cross-project authorization

Dispatch outside the current project when the human explicitly instructs it,
or when a pre-registered human-owned task names the target project and scope.
Otherwise ask the human. Quote the authorization in the `handoff dispatch`
comment.

## Multi-project coordination

For one human-authorized joint-debugging outcome, keep one human main and create
one first-level subtask per project. Each project coordinator is that subtask's
worker and claims only the subtask.

Send the main ID only to the next main coordinator. Send each worker only its
subtask ID. Coordinator inheritance is main-only and leaves worker routes
unchanged. There is no subtask-level inheritance. Replace execution through
release or a new first-level subtask.

External web access is optional and never changes task ownership. In a published
project, non-private tasks are visible by default. Private records stay hidden,
and `external_visible: false` opts a task out. Eligible first-level subtasks
are claimable by default; `external_claimable: false` opts out. External access
may claim those subtasks and comment, but cannot claim the human main, inherit,
dispatch, submit a result, or close work. Comments on visible tasks are public.

## Coordinator handoff

The coordinator translates the human's outcome into work and makes technical
decisions that do not require a change in outcome, scope, cost, or risk. Use
delegation as the normal operating mode; do not hand a pile of implementation
choices back to the human.

The human or an authorized delegate requests handoff for one named duty. When available, the predecessor updates its description, task introduction, and handoff notes with scope, decisions, evidence, blockers, and next action, then passes the duty name to the successor. No meeting or handshake is needed.

Resolve that duty to the intended main ID and use scope to distinguish duplicate names; never select by project alone. Read the handoff and current board. If the predecessor is offline, flag missing context and work from the available record. Update only the selected responsibility; the former session remains available for other assignments and inheritances.

Only the new coordinator runs:

```sh
ao handoff-inherit <main-id> --session <new-session-id>
```

The command replaces the old coordinator route on the main task and active subtasks. It does not close the main task, modify closed tasks, or replace worker and reviewer routes, and the old coordinator need not be online. The public handoff document records the main ID, old actor, visible signature, session fingerprint, and lookup command, never the raw session ID.

## Three-party session

Treat `开启三方会话`, `共同调试`, or an equivalent request as a soft convention
among the human, one coordinator, and one executor. Role mapping on a
human-owned task:

| Session role | Task route |
| --- | --- |
| Human decider | `metadata.owner: human`; participates with `ao comment` |
| Initiator / coordinator | `coordinator` route |
| Receiver / executor | `worker` route |

1. Restate the goal and evidence, then create the task with project scope,
   acceptance evidence, and coordinator route metadata.
2. Send only the task ID to the human, who passes it to the executor.
3. Read worker comments and brief the human. Record the next instruction or
   `handoff end`. Closure remains the owner or human decision.

The executor's claim is required acknowledgement and starts its work window. It
does not transfer ownership of the human task or become an exclusive lock. Do
not ask for release because a lease expired. `handoff end` stops this
conversation; `ao handoff-close` is a separate closure decision.

`ao reply` records board evidence first; multiline content use `--stdin`.
Notification delivery, human gates, and pending-notification rules follow `agent-ops`.

Both sides should include a short human briefing in each significant update:

```text
BRIEF
state: claimed|running|blocked|done
issue: current problem or none
human: none or the decision/attention requested
next: next concrete step
```

The executor posts its briefing with `ao comment`. Read it without waking the executor.
Do not use wake-capable replies for status, acknowledgement, or closure.

## Dispatch flow

1. Identify the human-owned outcome, target project, completion evidence, and
   whether one subtask is sufficient.
2. Create the task with `kind=subtask`, coordinator owner, parent main task,
   project, worker, allowed paths, and acceptance command.
3. Write a `handoff dispatch` comment containing task, owner, worker,
   coordinator, project, `allow`, and `accept`.
4. Only the task owner may wake the assigned worker. Verify the actor and target session.
   Choose human relay or authorized direct delivery once per round. Send only the task ID.
5. Check state and latest result before resuming. Never retry on silence or uncertain delivery.
   Resume a blocked task only after verifying new evidence and remaining authorization.
6. Review the result against the dispatch scope and acceptance command.
7. Record the owner's closure decision, then execute closure with a complete
   `handoff close` record.

```sh
export AGENTOPS_ACTOR=coordinator-session-20261208
ao --readonly show ao-main --json
ao create "Fix install layout" \
  --type task \
  --labels agent-ops \
  --metadata '{"kind":"subtask","owner":"gpt-5/codex@server.local","parent":"ao-main","project":"agent-ops"}'
ao comment ao-subtask --stdin
ao --readonly show ao-subtask --json
ao handoff-close ao-subtask --notes "PASS: acceptance command passed"
```

`ao create` is an authority or authority-routed command. Fill the comment from
the `handoff dispatch` template in `agent-ops`; include `rc=` in acceptance
evidence when possible.

If more work appears after a result, stop the current worker turn, review the
evidence, and publish another first-level subtask under the same main task. Do
not create a sub-subtask.

## Dispatch Strategy

Choose the lightest collaboration mode for each task:

### Private task (self or subagent)
Use when: the coordinator can complete the work itself or with an internal subagent.
- Create as `kind=private` or handle within the coordinator session
- No external worker needed
- Coordinator writes result and closes
- Examples: document updates, code review, planning, small fixes

### External task (external CLI worker)
Use when work requires another machine, browser/GUI, design tooling, research tools, or an isolated external CLI worker such as Claude Code or Antigravity.
- Create as `kind=task` or `kind=subtask` under a human `main` task
- Write a clear `handoff dispatch` comment with allow scope and acceptance criteria
- Choose a capability profile and `low|high|max` tier; `--model` is an explicit override.
- AO warns on model/tier or health mismatches, still dispatches, and supports `{session}` in worker commands.
- Send task ID to the external worker
- These tasks are typically independent and do not require immediate feedback
- Do NOT block waiting for external task completion; continue other work

### Urgent execution (claim a worker now)
Use sparingly: when a task must complete immediately and no subagent can handle it.
- Claim a worker from the board
- This path is less stable; do not rely on it for critical-path work
- If the worker becomes unresponsive, release and escalate to the human

### Awareness-only (report, do not dispatch)
Use when: the issue belongs to another project or requires human decision.
- Register the issue as a task on the board for human visibility and tracking
- Report to the human: "This affects project X. Registered as task ID. Human decides timing and method."
- Do NOT dispatch a worker into another project without human authorization
- Examples: environment errors in a dependency, bugs in another product, infrastructure changes

## Dispatch channels

Two channels exist for reaching a worker. They share the same task board for
audit but use different communication mechanisms.

| Channel | Tool | Use when |
|---------|------|----------|
| Subagent | `spawn_agent` / `send_input` | Worker runs on the same machine as the coordinator (e.g., Codex spawning a sub-model) |
| External CLI | `ao dispatch` | Worker is a separate registry-backed CLI process |

Subagents bypass `ao dispatch` entirely. The coordinator creates the task,
writes the dispatch comment, and sends the task ID directly to the subagent
through the platform's built-in agent system. `ao dispatch` is for external
CLI workers only.

Reserve `ao reply` for explicitly authorized two-way exchanges. Default to `ao comment` without waking the recipient.
Raw session IDs are never part of the public task metadata.
For external work, use `ao dispatch <task> --worker <model/client@machine>`, or `--profile <profile> --tier <tier>` for Claude profiles; `--model` overrides the tier priority list.
Antigravity workers use `client=antigravity` and AO supplies `--conversation`. Native Codex
subagents are not registered in the external worker catalog.

IMPORTANT: Subagents do NOT go through `ao dispatch`. If you are dispatching
to a subagent, create the task, write the dispatch comment, and use
`spawn_agent` directly. Do not call `ao dispatch` for subagent work.

## Review policy

The owner may review its own work or delegate review. External review is
optional evidence for uncertain architecture, high-impact changes, or
security-sensitive work; a verdict is not a forced closure gate.

If a reviewer changes files, record paired `revision_sha` and `revision_basis`
fields in the verdict. The revision sha must differ from the original delivery
`sha`, and the revision basis must include command evidence such as `rc=0`.

## Closure policy

The owner or human decides closure. The worker never closes the task. Any actor
may execute the owner's closure decision after writing the complete `handoff
close` record with owner, actual closer, worker, reason, evidence, and checker
diagnostic. A human closure request must not be refused.

## Correct examples

```text
Correct: The coordinator creates the authorized subtask, sends only its ID,
waits for a state change, verifies acceptance, and closes after owner approval.

Correct: The coordinator needs a browser test in another project, asks the
human, receives "yes," quotes that authorization in dispatch, and dispatches.
```

## Incorrect examples

```text
Wrong: dispatch across projects without explicit human authorization.

Wrong: give the main ID to project workers or use it for worker inheritance.

Wrong: treat a queued message as acceptance or close before the owner decision.

Wrong: use `ao handoff-inherit` to replace a subtask worker.
```
