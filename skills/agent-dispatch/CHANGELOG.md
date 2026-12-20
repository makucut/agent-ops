# agent-dispatch changelog

Skill versions align with the `@viqun/agent-ops` CLI package release that last
changed this skill.

## 0.5.7 - 2026-12-20

### Changed

- Documented Commander-based grouped help, `ao role list`, direct claim takeover, and actor-free read commands.

## 0.5.6 - 2026-12-20

### Changed

- Read-only grouped task and role commands no longer require an audit actor.

## 0.5.5 - 2026-12-20

### Changed

- Updated coordinator examples to the grouped task and role command surface.
- Removed release as a required takeover step and aligned task send semantics.

## 0.5.4 - 2026-12-17

### Changed

- Coordinator guidance now treats project and coordinator registration as
  optional descriptions, supports multiple coordinators per project, and
  separates coordinator lookup and duty updates from main-task inheritance.
- Task-ID delivery is owner-initiated and one-way by default. Workers report
  through `ao comment` without a return wake, and handoff result formatting
  diagnostics remain advisory.

## 0.5.3 - 2026-12-11

### Changed

- Cleaned external-worker guidance so Claude Code and Antigravity are first-class
  registry-backed CLI workers. Documented Antigravity conversation routing and
  task-ID-only notification fallback.

## 0.5.2 - 2026-12-10

### Changed

- Dispatch guidance now allows an explicit model override alongside a tier and
  documents task-ID-only reply delivery with multiline `--stdin` content.

## 0.5.1 - 2026-12-10

### Changed

- Aligned dispatch skill metadata with the package release. Coordinator
  behavior is unchanged; the bundled universal skill gained owner-authorized
  takeover recovery guidance.

## 0.5.0 - 2026-12-10

### Added

- Coordinator guidance for publishing explicit external first-level subtasks
  without exposing human main tasks or internal task ownership.

## 0.4.0 - 2026-12-09

### Added

- Coordinator guidance for human-main project anchors and signed,
  non-authoritative project handshakes.

### Changed

- Installation now points the human to an agent-guided setup and first-run
  workflow.

## 0.3.0 - 2026-12-09

### Changed

- External dispatch guidance now selects a Claude capability profile and a
  `low|high|max` tier instead of choosing a provider model.
- Native Codex subagents are documented as a separate execution mode, not part
  of the external worker catalog.

## 0.2.0 - 2026-12-09

### Changed

- Session routes are authority-vault references; agents never exchange raw
  session IDs.
- Notifications are single-pending per direction and use signed envelopes.
- Human gates use `ao wait-human` and `ao decide`, not `reply`.
- Pending replies carry a notification ID; ACK-only replies keep the pending
  state.
- Closing a task revokes routes and ends the channel.

## 0.1.5 - 2026-12-09

### Added

- Versioned skill metadata.
- Three-party role mapping for human decider, initiator/coordinator, and
  receiver/executor.
- Explicit claim lease guidance: claim is acknowledgement and a work window, not
  ownership or an exclusive lock.
- Reply delivery guidance: write board evidence first, then attempt a local
  adapter wake-up when a real session route exists.
- Human participation rule: humans use ordinary task comments, not `reply`.

### Clarified

- `handoff end` ends the conversation.
- `ao handoff-close` records the closure decision and closes the task.
