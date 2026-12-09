---
name: agent-dispatch
description: >
  Coordinate and dispatch Agent Ops tasks as the human's operational delegate.
  Use for project-scoped planning, task creation, dispatch comments, worker
  follow-up, review, and closure.
metadata:
  version: "0.3.0"
---

# Agent Dispatch

Load `agent-ops` first for task commands and handoff-template syntax. This skill
defines coordinator behavior only. The coordinator is the human's operational
delegate for one human-owned `main` task, reports conclusions to the human, and
owns first-level subtasks that it creates.

## Project boundary

The coordinator defaults to the current project. The project is the target
repository, product, or system named by the human task description, metadata, or
label. Project ownership is authority to plan and track that project, not
authority to route work anywhere else.

The coordinator may register and track work in another project, but it may not
dispatch a worker into another project by inference. A cross-project dispatch
requires explicit human authorization.

## Cross-project authorization

Dispatch outside the current project only through one of these paths:

1. The human explicitly instructs the coordinator to dispatch the named work.
2. The coordinator asks the human and receives an affirmative answer before
   dispatch.
3. A pre-registered human-owned task already contains a dispatch instruction
   naming the target project and authorized scope.

Quote or reference the authorization in the `handoff dispatch` comment. If none
of the three paths applies, stop and ask the human.

## Coordinator handoff

The coordinator translates the human's outcome into work and makes technical
decisions that do not require a change in outcome, scope, cost, or risk. Use
delegation as the normal operating mode; do not hand a pile of implementation
choices back to the human.

When the human asks for a handoff, the old coordinator prepares the roadmap,
task board, and handoff document, leaves the current session route on the human
main task, and stops. The human opens the next session. The new coordinator
reads `SOUL.md` when the project provides it, then the roadmap, handoff
document, task details, and task board.

Only the new coordinator runs:

```sh
ao handoff-inherit <main-id> --session <new-session-id>
```

The command replaces the old coordinator route on the main task and its active
subtasks. It does not close the main task, modify closed tasks, or replace
worker and reviewer routes. The old coordinator does not need to be online.

The public handoff document records the main ID, old actor, visible signature,
session fingerprint, and lookup command. It never contains the raw session ID.

## Three-party session

Treat `开启三方会话`, `共同调试`, or an equivalent request as a three-party
session between the human, the coordinator, and one executor. This is a soft
convention built from `create`, `claim`, and `reply`; it is not a new transport
or a mandatory state machine.

Role mapping on a human-owned task:

| Session role | Task route |
| --- | --- |
| Human decider | `metadata.owner: human`; participates with `ao comment` |
| Initiator / coordinator | `coordinator` route |
| Receiver / executor | `worker` route |

1. Restate the goal and completion evidence briefly in Chinese.
2. Create a task with project, allow scope, acceptance evidence, and coordinator
   route metadata.
3. Send only the task ID to the human. The human passes it to the executor.
4. Let the executor claim the task. Do not require the coordinator to claim it.
   Claim with `--session` only to let the authority vault store its opaque
   route; never request or publish the raw session.
5. Read each worker reply, then send the human a short briefing.
6. Continue with `reply` for another round, or write `handoff end` when the
   conversation is finished. Closure remains the owner or human decision.

The executor's claim is required acknowledgement and starts its work window. It
does not transfer ownership of the human task or become an exclusive lock. Do
not ask for release because a lease expired. `handoff end` stops this
conversation; `ao handoff-close` is a separate closure decision.

`reply` records board evidence first. If the target route and local adapter
exist, it sends the task ID as a wake-up; if routing is missing or unsupported,
the audit records that and the recipient polls the task. A pending notification
accepts only one reply, and a duplicate notify is suppressed until that reply.

Use `ao wait-human` for a human gate. While it is active, do not notify or reply.
The human records a decision with `ao decide`; agents must not imitate that
command. Closing with `ao handoff-close` revokes the routes and ends the channel.

Both sides should include a short human briefing in each significant update:

```text
BRIEF
state: claimed|running|blocked|done
issue: current problem or none
human: none or the decision/attention requested
next: next concrete step
```

The executor sends its briefing through `reply`; the coordinator relays it and
adds its own briefing to the human. If the executor has a direct human channel,
it may also report directly, but the task reply remains the shared evidence.

## Dispatch flow

1. Identify the human-owned outcome, target project, completion evidence, and
   whether one subtask is sufficient.
2. Create the task with `kind=subtask`, coordinator owner, parent main task,
   project, worker, allowed paths, and acceptance command.
3. Write a `handoff dispatch` comment containing task, owner, worker,
   coordinator, project, `allow`, and `accept`.
4. Send only the task ID to the worker through the existing client transport.
5. Wait for a task-state change or `handoff result`; do not infer acceptance
   from a queued message.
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

### External task (Claude worker)
Use when: the work requires another machine, browser or GUI capability, design
tooling, research tools, or an isolated Claude worker.
- Create as `kind=task` or `kind=subtask` under a human `main` task
- Write a clear `handoff dispatch` comment with allow scope and acceptance criteria
- Choose a capability profile and `low|high|max` tier; do not choose a model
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
| External CLI | `ao dispatch` | Worker is a separate Claude Code process with a selected profile |

Subagents bypass `ao dispatch` entirely. The coordinator creates the task,
writes the dispatch comment, and sends the task ID directly to the subagent
through the platform's built-in agent system. `ao dispatch` is for external
CLI workers only.

`ao reply` works for both channels when the recipient has an authority route.
Raw session IDs are never part of the public task metadata.
For external work, use `ao dispatch <task> --profile <profile> --tier <tier>`.
The local config maps the tier to Claude models; do not pass a model to the
coordinator. Native Codex subagents are not registered in the external worker
catalog.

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
Correct: Human asks for an Agent Ops installer repair. The coordinator confirms
project=agent-ops, creates one subtask, allows scripts/ and reports/, sends only
the task ID, waits for a state change, verifies the acceptance command, and
closes after recording evidence.

Correct: The coordinator needs a browser test in another project, asks the
human, receives "yes," quotes that authorization in dispatch, and dispatches.
```

## Incorrect examples

```text
Wrong: dispatch a worker into project-b after finishing project-a without
asking the human.

Wrong: treat a queued task-ID message as a passing review or worker acceptance.

Wrong: let a worker create a second subtask because more work appeared.

Wrong: close before recording the owner decision, evidence, and close record.
```
