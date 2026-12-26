# agent-dispatch changelog

Skill versions align with the `@viqun/agent-ops` CLI package release that last
changed this skill.

## 0.5.28 - 2026-12-26

### Changed

- Aligned skill versions with the 0.5.28 release, which adds `--client opencode`
  to `ao executor exec` with `--model` passthrough, real `sessionID` capture,
  automatic role declaration, and `--session`/`--route-id` resume.

## 0.5.27 - 2026-12-26

### Changed

- Aligned skill versions with the 0.5.27 release, which externalizes role
  routes and machine aliases into shared configuration and removes hardcoded
  hostnames and private paths from executor and notification behavior.

## 0.5.26 - 2026-12-26

### Changed

- Added explicit `-p`/`--print` and `--route-id <id>` resume on `ao executor exec`,
  rejected `-c`/`--continue` for `agy`, preserved failure `hint` on non-zero
  `adapter_rc`, logged redacted stderr to local `0600` log, and clarified
  `ao role revoke` help text.

## 0.5.25 - 2026-12-25

### Changed

- Fix new `agy` executor sessions (no random `--conversation`; extract real
  session ID via `--output-format json`; never overwrite route on failure or
  missing ID) and unify `--help` across `executor`/`exec`, `role revoke`, and
  `task send`/`delivery`.
- Aligned skills with `ao executor exec --client agy --model <name> -- -p "<task>"`,
  `ao role revoke` pending-notification guard (target must `ack` first),
  `from_role` in `ao task send`/`delivery`, and `ao task create` using `--metadata`.

## 0.5.22 - 2026-12-23

### Changed

- Use `ao board --json` for machine reads and `ao board --detail` for historical
  Markdown. Cold summaries show pending decisions without scanning comments.
  Idle time alone no longer indicates a blocked task.

## 0.5.21 - 2026-12-22

### Changed

- Added the read-only overview and coordinator toolbox. Check numbered
  receipts separately from queued work and execution evidence.

## 0.5.20 - 2026-12-22

### Changed

- Aligned metadata with CLI 0.5.20. The board defaults to unclosed work and
  supports roadmap filters. `ao stats --brief` estimates open leaves without
  unresolved blockers, independently of native Beads ready scheduling.

## 0.5.19 - 2026-12-22

### Changed

- Aligned skill metadata with CLI 0.5.19. Dispatch behavior is unchanged.

## 0.5.18 - 2026-12-21

### Changed

- Added the Codex Desktop connector fallback for `task send` routes and kept
  target-session verification separate from board comments.

## 0.5.17 - 2026-12-21

### Changed

- Handoff result diagnostics now show the advisory bypass command.

## 0.5.16 - 2026-12-21

### Changed

- Skill metadata version aligned with the 0.5.16 package release; no dispatch
  behavior changes in this release.

## 0.5.15 - 2026-12-21

### Changed

- Skill metadata version aligned with the 0.5.15 package release; no dispatch
  behavior changes in this release.

## 0.5.14 - 2026-12-21

### Changed

- Skill metadata version aligned with the 0.5.14 package release; no dispatch
  behavior changes in this release.

## 0.5.13 - 2026-12-20

### Changed

- Aligned dispatch guidance with coordinator-default `task send`, owner/worker
  `task reply`, and Codex queue delivery without forced resume.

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
