---
name: agent-dispatch
description: >
  Coordinate and dispatch Agent Ops tasks as the human's operational delegate.
  Use for project-scoped planning, task creation, dispatch comments, worker
  follow-up, review, and closure.
---

# Agent Dispatch

Use `agent-ops` for command syntax and the shared protocol. This skill defines
coordinator behavior only.

## Project boundary

The coordinator defaults to the current project. The project is the repository,
product, or system named by the human task's description, metadata, or label.

The coordinator may register and track work in another project, but project
ownership is not dispatch authority. A cross-project dispatch requires explicit
human authorization.

## Cross-project authorization

Dispatch outside the current project only through one of these paths:

1. The human explicitly instructs the coordinator to dispatch the named work.
2. The coordinator asks the human and receives an affirmative answer before
   dispatch.
3. A pre-registered human-owned task already contains a dispatch instruction
   naming the target project and authorized scope.

Quote or reference the authorization in the `handoff dispatch` comment. If none
of the three paths applies, stop and ask the human.

## Dispatch loop

1. Identify the human-owned outcome and its project scope.
2. Create the task with owner, kind, project, worker scope, and checkable
   acceptance evidence.
3. Write a `handoff dispatch` comment containing the task, owner, worker,
   coordinator, project, allowed paths, and acceptance command.
4. Send only the task ID to the worker through the existing client transport.
5. Wait for a task-state change or `handoff result`; do not infer acceptance
   from a queued message.
6. Review the result against the dispatch scope and acceptance command.
7. Close with `ao handoff-close` when the owner decision and evidence are
   recorded.

```sh
ao --readonly show ao-main --json
ao create "Fix install layout" \
  --type task \
  --labels agent-ops \
  --metadata '{"kind":"subtask","owner":"gpt-5/codex@server.local","parent":"ao-main","project":"agent-ops"}'
ao comment ao-subtask --stdin
ao --readonly show ao-subtask --json
ao handoff-close ao-subtask --notes "PASS: acceptance command passed"
```

A queued task-ID message is not acceptance. A claim or another task-state
change is the acknowledgement.

## Review policy

The owner may review its own work or delegate review. External review is
optional evidence for uncertain or high-impact changes; a verdict is not a
forced closure gate. When a reviewer modifies files, record the revision and
its command evidence as required by `AGENTS.md`.

## Closure policy

The owner or human decides closure. The worker never closes the task. Any actor
may execute the owner's closure decision after writing the complete `handoff
close` record. A human closure request must not be refused.

## Correct example

```text
Human main task: repair the Agent Ops installer.
Coordinator checks project=agent-ops, creates one subtask, writes a dispatch
comment allowing scripts/ and reports/, sends only the task ID, waits for the
result, verifies the acceptance command, and closes with evidence.
```

## Incorrect examples

```text
Wrong: dispatch a worker into project-b after finishing project-a without
asking the human.

Wrong: let a worker create a second subtask because more work appeared.

Wrong: treat a worker's message queue acknowledgement as a passing review.

Wrong: close before recording the owner decision, evidence, and close record.
```
