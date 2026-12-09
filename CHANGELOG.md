# Changelog

All notable changes to `@viqun/agent-ops` are documented here.

## 0.1.5 - 2026-12-09

### Added

- Reply adapters for local Codex, OpenCode, Claude Code, and Antigravity sessions.
- Explicit reply audit when a recipient session route is missing or unsupported.
- Version metadata and a changelog for the `agent-dispatch` skill.

### Changed

- Reply wake-up messages now carry the task ID; the task board remains the source
  of the message and evidence.
- Communication-only tasks with `communication_only: true` are exempt from
  ordinary stale-claim blocking after the one-hour work window.
- Skills now define the three-party role mapping, claim lease semantics,
  `handoff end` versus `handoff-close`, and human participation through ordinary
  comments.

### Upgrade and verification

1. Update the published CLI to 0.1.5 or newer:

   ```sh
   npx --yes @viqun/agent-ops@0.1.5 --help
   ```

2. Update installed skills:

   ```sh
   npx skills update agent-ops agent-dispatch agent-worker -g -y
   ```

3. Compare each installed skill with the repository copy, or run the intended
   skill from the checkout.

4. For reply delivery, use a real resumable session ID or exact session name in
   `worker_session` or `coordinator_session`. An audit actor label cannot wake a
   Codex session. A successful local adapter attempt records `delivered: yes`;
   a missing route records `delivery_note: no worker_session route`.

5. For communication-only maintenance, create an in-progress task with
   `communication_only: true`, age its work start beyond one hour, run
   maintenance, and confirm it remains in progress instead of becoming blocked.

## 0.1.4 - 2026-12-08

### Added

- Role-scoped Claude executor profiles:
  `inventory`, `presets`, `create`, `doctor`, and `exec`.
- Curated presets for frontend browser debugging and backend implementation.
- Isolated executor launch with explicit MCP configuration, user-only settings,
  a neutral workspace, and explicit tool permissions.
- Runtime provider authentication bridging from the current Claude settings with
  an allowlist; credentials are not copied into the profile.

### Fixed

- Executor inventory display redacts MCP header and environment secrets.
- Executor preset configuration is included in the npm package.

### Upgrade and verification

1. Refresh local inventory and inspect presets:

   ```sh
   ao executor inventory refresh
   ao executor presets list
   ```

2. Create and verify a profile:

   ```sh
   ao executor create front-debug --preset front-debug
   ao executor doctor front-debug
   ```

3. Run an isolated smoke task and confirm Claude starts with the selected
   profile.
