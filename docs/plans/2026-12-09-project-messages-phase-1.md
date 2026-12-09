# Project Messages Phase 1

## Goal and background

Implement the accepted ROADMAP Phase 1 contract for coordinator-to-coordinator
project messages. The command lets one registered active project contact
another registered active project without creating a task or implying human
authorization.

This phase provides:

- `ao message <project> --text "..."`
- `ao message show <message-id> [--json]`
- `ao message reply <message-id> --text "..."`
- an HMAC-signed envelope with explicit `human-decision: false`,
  `authority: none`, and `requires-human-approval: true`;
- one pending top-level message per unordered project pair;
- a one-hour lock that expires without a reply;
- reply handling that closes the handshake and clears the pair lock;
- coordinator wake-up containing only `ao message show <message-id>`;
- audit comments on both human main project anchors.

## Non-goals

- No task creation, claim, result, approval, or closure state from a message.
- No cross-project work authorization.
- No message activity in the seven-day project activity clock.
- No group channels, threads beyond one reply, attachments, or arbitrary
  recipients.
- No second database or generated task-board state.

## Technical stack

- Python 3 standard library
- Existing authority-local route vault as the atomic state file
- Existing `ao` authority/client routing and route adapter delivery
- Existing human main metadata for project discovery and coordinator identity
- Offline test doubles for processes, routes, and task comments

## Protocol

Every immutable envelope contains:

```text
from-project
to-project
sender-role: coordinator
recipient-role: coordinator
human-decision: false
authority: none
requires-human-approval: true
```

The unordered project-pair key is derived by sorting the two project IDs. A
top-level message stores a lock expiring 3600 seconds after its send time. A
second top-level message in either direction returns `channel_locked` and does
not invoke an adapter. A valid recipient reply clears the matching lock.

## Tasks

### Task 1: Add atomic project-message state and signing

Files:

- `scripts/agentops_route_vault.py`
- `scripts/tests/message_cases.py`

Changes:

- Extend the existing route vault with optional `project_messages` and
  `project_pair_locks` state.
- Add an advisory file lock around read-modify-write operations.
- Add domain-separated project-message signing and verification.
- Add atomic store, reply, delivery-update, and lookup helpers.
- Prune expired locks when project-message state is read or mutated.

Verification:

```sh
python3 scripts/tests/message_cases.py
python3 scripts/tests/route_vault_cases.py
```

Expected: signatures verify, tampering fails, concurrent top-level messages
cannot both acquire the same pair lock, replies clear only their matching lock,
and expired locks permit a new message.

### Task 2: Implement the project-message command

Files:

- `scripts/agentops_message.py`
- `scripts/tests/message_cases.py`

Changes:

- Resolve the source project from the client working directory.
- Require both projects to be active human main anchors with coordinator routes.
- Require the acting session to match the source project coordinator actor.
- Preflight recipient delivery before storing a message.
- Store and sign the envelope, invoke the recipient coordinator adapter, update
  delivery diagnostics, and append handshake evidence to both main tasks.
- Support show and reply with signature verification and role checks.
- Return `channel_locked` without an adapter call while a pair lock is active.

Verification:

```sh
python3 scripts/tests/message_cases.py
```

Expected: send, show, reply, lock, expiry, inactive project, self-target, wrong
actor, missing route, tampering, and delivery-failure cases pass.

### Task 3: Route the command through ao

Files:

- `scripts/agentops_bd.sh`
- `scripts/tests/cli_cases.sh`
- `scripts/tests/run_all.sh`
- `scripts/tests/public_release_audit.sh`

Changes:

- Add the `ao message` help surface.
- Route send and reply in client mode to the authority.
- Pass the client working directory without exposing a session.
- Keep `message show` actor-free and require an actor for send and reply.
- Run the focused message suite in the full functional suite.
- Classify the new executable in the public release audit.

Verification:

```sh
sh -n scripts/agentops_bd.sh
bash scripts/tests/cli_cases.sh
```

Expected: authority and client routing work, `show` needs no actor, and
`send`/`reply` fail before routing when the actor is missing.

### Task 4: Document and verify

Files:

- `skills/agent-ops/SKILL.md`
- `skills/agent-dispatch/SKILL.md`
- `README.md`
- `README.zh-CN.md`
- `ROADMAP.md`
- `CHANGELOG.md`

Changes:

- Document the command surface, lock behavior, and non-authority semantics.
- Explain that project messages are handshake evidence only.
- Mark Phase 1 implemented and keep lifecycle work in Phase 2.
- Keep the skill text compact and avoid duplicating the full protocol.

Verification:

```sh
python3 scripts/tests/message_cases.py
bash scripts/tests/cli_cases.sh
bash scripts/tests/skill_protocol_cases.sh
PYTHONDONTWRITEBYTECODE=1 bash scripts/tests/run_all.sh
git diff --check
```

Expected: focused and full functional suites pass. The public release audit may
retain the pre-existing `.DS_Store` or historical commit-identity findings and
must be reported separately.

## Change summary

| Area | Change |
| --- | --- |
| Message CLI | Add send, show, and reply |
| State | Extend the existing route vault with messages and pair locks |
| Security | Add HMAC signatures and explicit non-authority fields |
| Delivery | Wake the recipient coordinator with a message lookup command |
| Audit | Append signed handshake evidence to both project main tasks |
| Skills | Document the project-message boundary and commands |
| Tests | Add message unit coverage and wrapper routing coverage |

## Rollback

Revert the implementation commits to remove the command group and ignore the
optional route-vault keys. Existing routes remain readable because old vaults
without project-message keys are normalized to empty collections.
