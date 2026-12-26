# Changelog

All notable changes to `@viqun/agent-ops` are documented here.

## 0.5.28 - 2026-12-26

- Add `--client opencode` to `ao executor exec` with `--model` passthrough,
  `opencode run --format json --auto` execution, real `sessionID` extraction
  from the JSON event stream, and automatic `client=opencode` role declaration.
- Support `--session <id>` and `--route-id <id>` resume for opencode, using the
  same configured `opencode_bin`, default machine, and target directory as
  other executor clients.
- Update executor help text and published skills; add offline tests for the
  opencode adapter.

## 0.5.27 - 2026-12-26

- Externalize role routes, machine aliases, role target directories, and the
  offline digest viewer script into a shared `agentops-routes.json` config
  (`AGENTOPS_ROUTE_CONFIG` > `~/.agents/agentops-routes.json` > repo config).
- Remove hardcoded hostnames, aliases, and private role paths from `ao executor`,
  `ao notify`, and `agentops_offline_digest`; `machines` supersedes the legacy
  `ssh` key and is backwards compatible.
- Replace private host/path fixtures in tests with synthetic values.

## 0.5.26 - 2026-12-26

- Add explicit `-p`/`--print` option to `ao executor exec` (no `--` required)
  and reject `-c`/`--continue` for `agy`.
- Print `route_id` on `stderr` after declaring an executor route and support
  `ao executor exec --route-id <id>` to resume without exposing raw session
  IDs (resolved via the checkout's own `scripts/agentops_bd.sh`).
- Warn on `stderr` when `ao executor exec` starts a new session that replaces
  the current role route.
- Log redacted adapter stderr tail on non-zero exit to local mode-`0600`
  `~/.local/state/agent-ops/delivery-errors.log`.
- Preserve failure `hint` when a job hits `unconfirmed` after a non-zero
  `adapter_rc`.
- Clarify `ao role revoke` help text across `bin/ao.js`, `agentops_bd.sh`, and
  `agentops_role_routes.py`.

## 0.5.25 - 2026-12-25

- Fix new `agy` executor sessions: do not generate or pass a random
  `--conversation` UUID; auto-add `--output-format json` in print mode to
  extract and register the real session ID, and leave existing routes untouched
  on failure, timeout, or missing verifiable session ID.
- Unify `--help` across `executor`/`exec` (`client_args`, `--session`,
  `--target-dir`, `--model`, `-p`/`--print`), `role revoke` (options under
  `Options:`), and `task send`/`delivery` (`from_role`).
- Align in-repo skills and mark `docs/plans/2026-12-08-claude-executor-profiles.md`
  as a historical plan rather than current command surface.
- Document that `ao task create` rejects `--project`/`--owner-role` as
  `unknown flag` and standardize examples to `--metadata`.

## 0.5.24 - 2026-12-25

- Add `ao role revoke <role> --route-id ID [--dry-run]` to remove a matching
  idle role contact while preserving declaration history.
- Include `from_role` in `ao task send` (including `--compact`) and delivery
  job records.
- Add `--model` pass-through to `ao executor exec` for `agy` and `claude`.
- Classify `"antigravity"` (without `-cli`) under desktop clients; keep only
  `"agy"` and `"antigravity-cli"` in headless CLI clients.
- Warn on non-preset `--client` values and remind CLI callers to verify they
  are in a real CLI session when running `ao role declare`.

## 0.5.23 - 2026-12-25

- Wait up to 300 seconds from submission for a role delivery receipt. The
  120-second check remains. Retry limits and adapter timeouts are unchanged.

## Unreleased

- Add an agy executor client (`ao executor exec <role> --client agy`) and
  send agy notifications with `--dangerously-skip-permissions`.
- Surface readable hints for undeliverable desktop routes, headless CLI
  deliveries that are still running, unconfirmed receipts, and fast adapter
  failures.
- Let `ao task claim --force` take over another worker's claim with a
  takeover comment, and print a one-time hint (current assignee and lease
  state) before refusing a plain claim.
- Drop an unused debug import from the executor.

## 0.5.22 - 2026-12-23

### Changed

- Maintenance still recomputes dependencies. Idle time alone no longer
  blocks tasks, posts comments or triggers heartbeat age warnings.
- The web board links unfinished prerequisites separately from manual block
  reasons. Missing reasons and unresolved references are marked for review.
- `ao board` shows a Chinese overview of unclosed work. Use `--detail` for
  the previous Markdown with history. Migrate plain board Markdown consumers
  before switching. `--compact` uses shorter text in a terminal and preserves
  JSON in a pipe. Select `--text` or `--json` explicitly for predictable output.
- Cold reads use one brief list with pending decisions. Use task details for
  comment-only context. Continue incremental reads with the returned marker,
  snapshot and offset. Fresh activity precedes historical closures.
- Task cards show block reasons. Uncertain delivery retains safe adapter
  exit diagnostics without retrying nonzero exits. The existing 120-second
  receipt window is unchanged.

## 0.5.21 - 2026-12-22

### Changed

- Added compact task, role and incremental board reads. Use `ao board --compact`
  then `--since MARKER`. Continue with the returned marker, snapshot and offset.
  On restart, discard the drifting page and repeat from offset zero.
- Added advisory handoff feedback and short offline decision digests.
- Role sends now queue finite attempts. Reuse the same idempotency key for
  the same instruction. Inspect `ao task delivery TASK` before any recovery.
  A queued job, timeout or command exit cannot confirm receipt.
- Upgrade the authority scripts together before clients. Keep pending jobs
  intact and allow workers to finish before replacing or rolling back scripts.
  Only the current target can acknowledge an identifiable notification using
  its real session on stdin. Older clients may leave delivery unconfirmed.
  See skills/agent-ops/delivery.md for acknowledgement and recovery.
- Update CLI launchers separately from the three skills. The skills installer
  reads the public repository, so publish the matching skill sources there
  before refreshing local skills. The dispatch toolbox includes a read-only
  overview of blocked and active work.

## 0.5.20 - 2026-12-22

### Changed

- The board defaults to unclosed work, including deferred tasks. Select closed
  or all for history. Filter by Now, Next, Later or unset and P0–P4. Children
  inherit roadmap stages unless overridden. Cards show progress and blockers.
- Use `ao stats --brief [--project NAME] [--json]` for authority-side counts.
  Total and status counts include history. Priorities cover unclosed work.
  The ready count is an estimate of open leaf tasks without unresolved blocking
  edges. Incomplete dependency lists are excluded. Native Beads ready scheduling
  rules are not evaluated. Existing route statistics are unchanged.
- Offline digests summarize batches of five or more events by task and show
  compact delivery logs and state summaries.

## 0.5.19 - 2026-12-22

### Fixed

- Allow npm CLI and offline digest reads to use an existing authority_root
  independently of the package location, including SSH authority invocations.

## 0.5.18 - 2026-12-21

### Changed

- Documented the Codex Desktop connector fallback for `task send`. The shell
  adapter cannot invoke the Desktop connector, so agents must use
  `send_message_to_thread` with only the task ID and verify the target session.

## 0.5.17 - 2026-12-21

### Fixed

- Brief result validation now reports empty required fields, while handoff
  comment checks remain advisory and support an explicit `--force` bypass.

## 0.5.16 - 2026-12-21

### Fixed

- Inventory redaction fully replaces 3-5 segment JWT/JWE-shaped values and
  `userToken`/`access_token` query values (d480795).
- Task send honors the configured Codex adapter binary (549676a, 7e58e56).
- Cloud notify is a task-send operation with a validated request body
  (31010d1).
- Tasks recorded without action do not wake role routes
  (1c86120, ee498b1).

## 0.5.15 - 2026-12-21

### Fixed

- Derive the command-layer actor from the configured role, with an
  `agent@machine` fallback when no role is available (f7a0681).
- Accept the derived actor charset in authority web access validation
  (0c65bbf).
- Separate the Codex desktop delivery route from the remaining clients
  (784ceff).

## 0.5.14 - 2026-12-21

### Fixed

- Claude delivery keeps messages in the active session instead of opening a
  new headless conversation (keep-claude-delivery-in-active-session).
- Project message command surface aligned across clients.
- Handoff submit check, notify, and offline digest test expectations updated
  for the new role routing surface.

## 0.5.13 - 2026-12-20

### Added

- Added `ao install` for a version-pinned user launcher with backup protection.
- Restored `ao task reply` for owner and worker route communication.
- Added coordinator-default `ao task send` and explicit `--to <role>` routing.

### Changed

- Codex notifications use `codex queue` without forced `--resume` so loaded
  Desktop threads receive the message through the shared local daemon.
- Role-route and task help now show the current grouped command surface.

### Verification

- Verified a real Codex loaded-thread receipt with `CODEX_FINAL_RECEIVED`.
- Verified Agy shared-server receipt with `RECEIVED_AO_SERVER_TEST`.
- Release candidate checks passed with `bash scripts/tests/run_all.sh`,
  `bash scripts/tests/public_release_audit.sh`, and `npm pack --dry-run`.
- Rollback point for this candidate is commit `3ca5f72`.
- Registry verification remains blocked until npm `gitHead`
  `efea503c04dac69dd480ea64d9e08e34bade6d19` is replaced by the candidate
  commit.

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
