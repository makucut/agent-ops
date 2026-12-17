# Agent Ops Roadmap

## Current Release: 0.5.4

The 0.5 line keeps one authority-owned task board and makes cross-session work
practical for local and remote agents:

- human-main anchors, first-level subtasks, signed handoffs, and coordinator
  inheritance;
- optional read-only public board and Bearer work-password access for external
  collaborators;
- task-ID-only notify/reply delivery for Codex, OpenCode, Claude Code, and
  Antigravity;
- registry-backed external dispatch with profile tiers, explicit model
  overrides, and Antigravity conversation routes;
- soft routing fallback: missing routes or adapters still queue a pollable,
  auditable notification instead of blocking board communication.
- bounded coordinator briefs and a read-only coordinator directory with
  optional duty metadata;
- five-line Apple Reminders previews with registered-duty owners and
  incremental result briefs.

Public forwarding, DNS, and TLS remain deployment concerns. The service is
intended for a small single-owner deployment, not an enterprise identity or
permissions system.

## Coordination model

Prefer native Beads operations. Labels describe roles and projects without
granting authority. Handoff result diagnostics are advisory: malformed reports
are submitted unchanged and do not count as lifecycle evidence. Current writes
use an audit actor. Ordinary board access needs no coordinator registration or
live route.

A coordinator name and duty identify the intended handoff. Use the read-only
coordinator directory to find candidates and optional duty metadata, then
resolve ambiguity before updating a route with the main task ID. A scoped token
for sessionless assistants remains a design goal. The web collaborator
password does not confer notification rights.

## Project Coordinator Channels

The following describes the optional project-message implementation. Its
anchor and pair lock do not limit coordinator count or govern succession.

Phase 0 and Phase 1 ship in 0.4.0. Phase 2 remains planned.

### Human Main Task

A human main task is the authority anchor for a human-owned outcome:

- `metadata.owner` is `human`;
- one coordinator acts on the human's behalf;
- the coordinator owns first-level subtasks and reports conclusions;
- the main task can be inherited by a new coordinator session;
- the main task is not a worker, an agent-owned private record, or an
  authorization from another project's coordinator.

For project channels, Agent Ops uses one human main task as the project anchor.
The anchor carries the project ID, project root, coordinator route, and activity
metadata. This lets the existing coordinator inheritance flow update the project
coordinator route without introducing a second route system.

### Phase 0 and 1 project-message decisions

1. A project will be registered against an existing human `main` task.
2. A project pair will have one bidirectional message lock.
3. A project is active when its latest **task creation** is within seven days.
   Messages do not refresh activity.

### Project Discovery

The Phase 0 CLI surface is:

```sh
ao project register <project> --root <path> --main <main-id>
ao project current
ao project list [--active]
ao project inherit <project> --session <new-session>
```

`ao project current` resolves the project from the current directory. Project
anchors record a canonical root so nested or similarly named checkouts do not
become ambiguous.

Phase 0 stores and lists `active`, `inactive`, and `retired`; registration
starts active. Seven-day transitions and explicit retirement remain in Phase 2.

Projects are `active`, `inactive`, or `retired`:

- registration starts an active project;
- a project with no new task for seven days becomes inactive;
- a new task reactivates a non-retired project;
- explicit retirement takes precedence over task activity;
- inactive or retired projects cannot receive project messages.

### Handshake Messages

Project messages are for introductions and inquiries only:

```sh
ao message makucut-ui --text "..."
ao message show <message-id>
ao message reply <message-id> --text "..."
```

Every envelope must identify:

```text
from-project
to-project
sender-role: coordinator
recipient-role: coordinator
human-decision: false
authority: none
requires-human-approval: true
```

A coordinator must not treat another project coordinator's message as human
authorization. Any actual cross-project work must still be approved and
recorded through the task flow.

### One-Hour Pair Lock

The first pending message creates a lock for the unordered project pair:

- a second message in either direction returns `channel_locked`;
- no adapter call is made while the lock is active;
- a reply clears the lock;
- the lock expires automatically after one hour;
- an expired lock permits a new message;
- message activity does not reset the seven-day task activity clock.

### Handoff and Work

After the handshake, both coordinators continue through:

```text
ao create
ao dispatch
ao comment
ao reply
```

The project message transcript is handshake evidence, not a task result,
approval, or closure record.

## Delivery Phases

### Released in 0.4.0: Project Registry

Implemented `ao project register`, `ao project current`, `ao project list`, and
`ao project inherit`. Registration stores a canonical root on a human main,
current-project discovery uses the longest root match, and inheritance reuses
the existing human-main coordinator route. Lifecycle jobs remain Phase 2.

### Released in 0.4.0: Project Messages

Implemented `ao message`, `ao message show`, and `ao message reply`. Envelopes
are HMAC-signed, top-level messages take one unordered project-pair lock for one
hour, replies clear the matching lock, and every envelope carries
`human-decision: false`, `authority: none`, and
`requires-human-approval: true`. The signed transcript is written to both
human-main project anchors as handshake evidence.

### Next: Activity and Lifecycle

Connect new task creation to project activity, implement the seven-day inactive
rule, add explicit retirement, and document migration of existing tasks.

## Non-Goals

- No native Codex subagent registration in the external worker catalog.
- No cross-project change without the recipient's human/owner authorization.
- No project message content interpreted as a task result or closure decision.
- No automatic model selection outside the local tier map.
