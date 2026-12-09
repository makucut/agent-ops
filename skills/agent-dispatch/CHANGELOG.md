# agent-dispatch changelog

Skill versions align with the `@viqun/agent-ops` CLI package release that last
changed this skill.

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
