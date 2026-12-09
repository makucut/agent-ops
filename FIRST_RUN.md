# Agent Ops First Run

Use this guide only after the installation recorded in [INSTALL.md](INSTALL.md)
has been verified. Your job is to help the human experience one useful outcome,
not to read the documentation aloud.

## Guardrails

Ask before running even read-only checks in the guided session. Ask again before:

- creating, claiming, reassigning, or closing a task;
- registering a project;
- sending or replying to a project message;
- editing machine configuration;
- enabling reminders or launching a worker.

Never present a coordinator message, worker result, or successful handoff as
human approval. Stop when the human wants to use real project data until that
human explicitly says how it may be changed.

Ask one question at a time and keep the explanation concrete.

## 1. Confirm the starting point

Ask:

> May I run the read-only checks and guide you through a short first run?

After approval, check the installed role and connection:

```sh
ao role
ao --readonly list --json
```

Summarize only what matters:

- this host's role;
- whether the task authority is reachable;
- whether the board already contains real work.

If the authority is unreachable, stop. Do not create a local database as a
workaround.

## 2. Give the mental model

Explain the product in four short statements:

1. A human `main` task is an outcome owned by the human and represented by one
   coordinator.
2. The coordinator can do the work or create first-level subtasks for workers.
3. Workers claim their own subtask, record evidence, and send the subtask ID
   back to the coordinator.
4. Agents on another machine reach the same authority through `ao`; they do not
   maintain another task board.

Add one boundary:

> A task ID, notification, or project message coordinates attention. Only the
> human or the accountable owner authorizes scope and closure.

## 3. Choose one experience

Ask the human which result they want:

- inspect the shared board;
- put one real piece of work on the board;
- hand one work item to another agent;
- connect two registered project coordinators.

Do not run all four for an empty or unrelated project.

### Option A: Inspect the shared board

Ask for approval, then show:

```sh
ao board
ao --readonly ready
```

Point out:

- the visible owner;
- the task kind and parent relationship;
- the current state;
- whether anything is waiting for human attention.

This option is complete when the human can say where a task is, who owns it, and
what should happen next.

### Option B: Put one real task on the board

Ask the human for a small outcome and its completion evidence. Then show the
task that would be created and ask for approval before writing it.

After approval:

1. Create the task.
2. Read it back with `ao --readonly show <task-id> --json`.
3. Explain the state and ownership.
4. Stop before claiming or closing unless the human asks for that next step.

This option is complete when the human sees their own outcome represented by a
real task ID and knows how to ask an agent to pick it up.

### Option C: Hand work to another agent

Confirm that the target machine is reachable and its worker route is registered.
If no route exists, stop and report the missing prerequisite instead of inventing
another session or using a raw session ID.

Ask for approval, then:

1. Create the coordinator-owned first-level subtask.
2. Record the dispatch scope and acceptance evidence.
3. Send only the subtask ID to the registered worker.
4. Wait for a task-state change or a result. A queued message is not acceptance.
5. Explain the result to the human and leave closure to the accountable owner or
   human.

This option is complete when the human sees one task move from the coordinator
to a worker with an auditable result.

### Option D: Connect project coordinators

Use this only when both projects already have active human-main anchors and
registered coordinator routes. Confirm the target project with
`ao project list --active`.

Ask for approval before sending a handshake. After approval:

1. Send an introduction or question, not an implementation request.
2. Show the signed envelope and one-hour pair lock.
3. Explain that `human-decision: false` and `authority: none` prevent the
   message from authorizing work.
4. Stop after the reply or explain how the recipient should answer.

This option is complete when the human understands the difference between
project coordination and cross-project authorization.

### Option E: Connect an external collaborator

Use this only when the authority web service is already configured and the
human wants to test external access. Ask for approval before registering a
password or starting a listener.

1. Register a password the human created outside the chat with
   `ao web access register`.
2. On the collaborator machine, run `ao web connect` against the forwarded API
   URL. The profile is local and mode `0600`.
3. Run `ao web board`, then claim only a published first-level external
   subtask.
4. Add one external comment and confirm it appears on the read-only task page.
5. Show that external access has no close, dispatch, inherit, or result action.

This option is complete when the human sees one password support read, claim,
and comment without SSH or an authority login.

## 4. Finish with a usable next step

End with one sentence the human can reuse:

```text
Show me the Agent Ops board and tell me which task needs my decision.
```

Report the experience in three lines:

- what was demonstrated;
- what evidence the human saw;
- what remains for a real project or second machine.

Do not leave the human with a list of every command. The first run succeeds when
one real state transition or decision path is clear.
