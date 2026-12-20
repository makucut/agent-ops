# Changelog

All notable changes to `@viqun/agent-ops` are documented here.

## 0.5.4 - 2026-12-17

### Added

- Coordinator directory commands: `ao coordinators list`, `find`, and `parent`
  are read-only, while `ao coordinators duty` updates optional duty metadata.
  Multiple coordinators may share a project, and missing labels or coordinator
  registrations do not block ordinary board work.
- Bounded coordinator briefs through `ao brief`, covering task pages, recent
  indexes, result and handoff summaries, incremental conversation summaries,
  and authority-backed reads with explicit byte and item limits.
- `ao authority-route <ssh-alias>` updates only the configured client
  `ssh_host` and requires no audit actor.

### Changed

- Task-ID delivery is one-way by default. Only the task owner wakes the
  assigned worker once; workers report through `ao comment` and stop without a
  return wake.
- `ao comment --stdin` prints advisory diagnostics for malformed
  `handoff result` blocks and still submits the comment unchanged. Stale-task
  maintenance ignores bare, prose-only, or other-role results and accepts only
  structured result or release evidence from the current assignee.
- Apple Reminders previews use five lines, bind owners to registered
  coordinator duties, refresh open-task briefs from the newest standard result,
  and match existing reminders by stable title prefix.
- The npm package now includes `deploy/reminders/` and all `deploy/launchd/`
  templates required by the authority installer.

### Upgrade and verification

1. Refresh the skills:

   ```sh
   npx skills update agent-ops agent-dispatch agent-worker -g
   ```

2. Verify the CLI package:

   ```sh
   npx --yes @viqun/agent-ops@0.5.4 --help
   ```

3. Confirm `ao coordinators --help` lists `list`, `find`, `parent`, and `duty`,
   and `ao brief --help` lists the bounded read modes.

## 0.5.11 - 2026-12-20

### Fixed

- Claude role delivery now resumes the existing session with the current print prompt syntax instead of creating a background copy.

## 0.5.10 - 2026-12-20

### Fixed

- Updated the Claude adapter for current CLI background syntax (`--resume <session> --bg <task>`).

## 0.5.9 - 2026-12-20

### Fixed

- `ao role list` remains actor-free across client and authority routing.

## 0.5.8 - 2026-12-20

### Fixed

- Role list remains read-only without an audit actor.
- Project registration no longer depends on legacy coordinator route metadata.

## 0.5.7 - 2026-12-20

### Added

- Added Commander-based grouped CLI help with `ao` as the displayed program name.
- Added `ao role list` for current role routes.

### Changed

- `task claim` now records a takeover comment and directly replaces an existing assignee.
- Grouped command help is available without `AGENTOPS_ACTOR`.

## 0.5.6 - 2026-12-20

### Fixed

- Read-only grouped commands such as `task list`, `task show`, and role history no longer require `AGENTOPS_ACTOR`.
- Actor error text now identifies the value as an audit actor.

## 0.5.5 - 2026-12-20

### Added

- Added capability middleware for scoped Web API access and authority-local audit records.
- Added offline AO digest workflow using the existing dev-viewer SMTP sender.
- Added role declarations, Beads-backed role metadata, role-aware comments, and adapter delivery states.
- Added grouped `ao task`, `ao role`, and `ao handoff` command entry points. Task summaries now default to brief output, with paginated open-task lists.

### Changed

- `task claim` can take over an existing assignment without a release step.
- Skills document the grouped command surface and current task/role semantics.

### Verification

- QA verified grouped help, Beads metadata, pagination, summary/detail output, role history, and role binding.
- Focused role-route, task-view, inheritance, notification, capability, compile, shell, and diff checks passed.

## 0.5.3 - 2026-12-11

### Added

- Antigravity delivery now infers the adapter from either the `client` or the
  model segment of the worker signature, supports `AGENTOPS_AGY_BIN`, and uses
  `--conversation` for dispatch routes.
- Dispatch worker commands accept a `{session}` placeholder for clients whose
  session flag differs.

### Changed

- Synchronous dispatch continues when a requested model is outside the tier or
  no model health check passes, using the requested/first configured model and
  recording a warning.
- Notifications without a session route or recognized adapter are still recorded
  as queued, pollable notifications and return success with a warning instead of
  blocking board communication.

### Documentation

- README, roadmap, and coordinator guidance now list Antigravity as a supported
  external CLI worker and remove Claude-only dispatch wording.

### Upgrade and verification

1. Refresh the skills:

   ```sh
   npx skills update agent-ops agent-dispatch agent-worker -g
   ```

2. Verify the CLI package:

   ```sh
   npx --yes @viqun/agent-ops@0.5.3 --help
   ```

3. Confirm `ao dispatch --help` lists `--model` and `ao reply --help` lists
   `--stdin`.

## 0.5.2 - 2026-12-10

### Added

- `ao reply --stdin` accepts multiline content, records it in the task comment,
  adds the machine envelope, and wakes the recipient with only the task ID.
- `ao dispatch --model` can override a tier's model priority list; explicit
  model and tier combinations are validated against the local tier config.

### Changed

- Synchronous dispatch failures now return worker error output on stderr and in
  the task comment, including structured rc=0 responses marked `is_error`.

### Upgrade and verification

1. Refresh the skills:

   ```sh
   npx skills update agent-ops agent-dispatch agent-worker -g
   ```

2. Verify the CLI package:

   ```sh
   npx --yes @viqun/agent-ops@0.5.2 --help
   ```

3. Confirm `ao reply --help` lists `--stdin` and `ao dispatch --help` lists
   `--model`.

## 0.5.1 - 2026-12-10

### Added

- Owner-authorized recovery convention for stale `blocked` tasks. A new actor
  uses a guarded `ao update --if-assignee`, records a takeover comment, and then
  makes a normal atomic claim. The protocol is documentation only; Agent Ops
  does not add a CLI authorization gate.

### Upgrade and verification

1. Refresh the skills:

   ```sh
   npx skills update agent-ops agent-dispatch agent-worker -g
   ```

2. Verify the CLI package:

   ```sh
   npx --yes @viqun/agent-ops@0.5.1 --help
   ```

3. Confirm the installed universal skill documents owner-authorized takeover.

## 0.5.0 - 2026-12-10

### Added

- Optional authority web service with separate `8787` read-only HTML and
  `8788` Bearer-authenticated JSON listeners, with separate public Web and API
  host configuration.
- `ao web access register`, `list`, and `revoke` commands. The owner creates
  the work password outside Agent Ops, the authority stores only an HMAC
  digest, and revocation accepts the existing password by exact match.
- `ao web connect`, `status`, `board`, `claim`, and `comment` commands backed by
  a private local profile.
- Authenticated project discovery, task search, activity reads, eligible
  first-level subtask claims, idempotent external comments, and OpenAPI output.
- Authority LaunchAgent, web configuration example, deployment notes, and
  end-to-end offline tests.

### Changed

- Work-password registration and revocation can run from a normal client
  checkout. The hidden password prompt runs locally and is sent through the
  existing `ao` SSH stdin route, so no authority login is required.

### Boundaries

- Port `8787` accepts only GET and HEAD and renders public fields.
- Port `8788` never accepts cookies or query-string passwords.
- External access cannot close, inherit, dispatch, register projects, release,
  or submit task results.

### Upgrade and verification

1. Refresh the skills:

   ```sh
   npx skills update agent-ops agent-dispatch agent-worker -g
   ```

2. Verify the CLI package:

   ```sh
   npx --yes @viqun/agent-ops@0.5.0 --help
   ```

3. Start the authority service only after creating
   `~/.config/agent-ops/web.json` from
   [`config/agentops-web.example.json`](config/agentops-web.example.json).

4. Register one password from an ordinary client and verify
   `ao web connect`, `ao web board`, an eligible claim, and one external
   comment.

## 0.4.0 - 2026-12-09

### Added

- Human-main project anchors with `ao project register`, `current`, `list`, and
  `inherit`.
- Signed `ao message` handshakes between registered active projects, including
  one-hour unordered pair locks, replies, and explicit
  `human-decision: false` / `authority: none` semantics.
- Handshake evidence on both project main tasks without creating or changing
  task approval, result, or closure state.
- A permission-gated installation runbook and a linked first-run guide that
  lets an agent ask about the human's environment before changing anything.

### Changed

- The README is now a concise product entry. It installs the skills with
  `npx skills add makucut/agent-ops` and asks the human's agent to follow
  `INSTALL.md` instead of documenting every workflow on the landing page.

### Upgrade and verification

1. Install or refresh the skills:

   ```sh
   npx skills add makucut/agent-ops
   ```

2. Ask the agent to read `INSTALL.md`. The agent must present its exact install
   plan and wait for explicit approval before running it.

3. Verify the CLI package:

   ```sh
   npx --yes @viqun/agent-ops@0.4.0 --help
   ```

4. After installation, open `FIRST_RUN.md` and choose one short experience:
   inspect the board, track one real task, hand work to a worker, or connect two
   active project coordinators.

## 0.3.0 - 2026-12-09

### Added

- Claude worker profiles for `backend-dev`, `qa`, `frontend-dev`,
  `frontend-test`, `design-penpot`, `prototype-open-design`, and
  `research`, with `front-debug` retained as a compatibility alias.
- Every curated executor profile now includes both `agent-ops` and
  `agent-worker`; role-specific skills, plugins, and MCP servers remain
  opt-in.
- `ao workers check` probes mapped models with a minimal `hi` request, caches
  successful probes for ten minutes, and keeps reusable models available when
  Claude emits an `unrecognized_model` warning but still returns a result.
  Rate-limit, provider, MCP, timeout, and empty-response failures remain hard
  failures.
- `ao dispatch --profile <profile> --tier low|high|max` resolves a healthy
  model locally and records `worker_profile`, `worker_tier`, and
  `worker_model`.
- `ao executor exec --tier <tier>` passes the resolved model and matching
  `--effort` value to Claude.
- Claude profiles bridge the main profile's gateway base URL and auth token at
  each launch. CC Switch or other gateway changes apply without copying the
  main settings file into an isolated profile.

### Upgrade and verification

1. Update the worker registry from
   [`config/agentops-workers.json.example`](config/agentops-workers.json.example).
2. Refresh the Claude inventory:

   ```sh
   ao executor inventory refresh
   ao executor presets list
   ```

3. Check the requested tier:

   ```sh
   ao workers check --tier high
   ```

4. Create and dispatch a profile worker:

   ```sh
   ao executor create frontend-test --preset frontend-test
   ao dispatch <subtask-id> --profile frontend-test --tier high
   ```

## 0.2.0 - 2026-12-09

### Changed

- Agent-to-agent routes now live in an authority-only vault. Issue metadata and
  ordinary `ao show`/`ao list` output expose only opaque route IDs and
  fingerprints; raw session IDs are redacted.
- `ao notify` emits an authority-generated notification envelope with a
  notification ID, sender/recipient roles, `human-decision: false`, and an HMAC
  signature.
- Each task direction allows one pending notification. Duplicate notification
  requests are idempotent, return `duplicate_suppressed`, and do not call the
  adapter again.
- `ao reply` can target a pending notification with `--to-notification` and
  records `reply_to_notification_id`; a substantive reply clears the pending
  state. ACK-only replies keep it pending.
- `ao wait-human` opens a human gate; agent notify/reply are blocked until a
  human records `ao decide approve|reject|pause`.
- `ao handoff-close` revokes authority routes and closes the notification
  channel.
- `ao show`/`ao list` command output is sanitized before display. The legacy
  `ao migrate-routes` command moves old raw sessions into the vault.

### Upgrade and verification

1. Start from the published 0.2.0 package:

   ```sh
   npx --yes @viqun/agent-ops@0.2.0 --help
   ```

2. Update the installed skills:

   ```sh
   npx skills update agent-ops agent-dispatch agent-worker -g -y
   ```

3. On the authority checkout, migrate legacy route fields before testing:

   ```sh
   ao migrate-routes <task-id>
   ao --readonly show <task-id> --json
   ```

4. Verify that ordinary output contains route IDs, not raw `coordinator_session`
   or `worker_session` fields.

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
