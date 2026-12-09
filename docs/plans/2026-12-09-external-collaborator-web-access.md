# External Collaborator Read-only Web and Agent API

## Goal

Let external collaborators understand selected Agent Ops work without SSH and
let their agents read those tasks and add comments through an authenticated
JSON API.

The human-facing surface is a read-only Web board. The agent-facing surface is a
JSON API protected by a Bearer API key. Both run on the authority host.

The external mapping server, public addresses, DNS, TLS termination, and
port-forwarding rules are outside this repository's implementation scope.

## Final Boundary

The authority exposes two listeners:

| Port | Surface | Authentication | Methods | Response |
| --- | --- | --- | --- | --- |
| `8787` | read-only Web | none | `GET`, `HEAD` | HTML only |
| `8788` | agent API | Bearer API key | authenticated `GET`, `HEAD`, `POST` | JSON only |

Port 8787 never exposes mutation routes. Port 8788 never exposes a login page,
browser session, cookie flow, HTML page, or human comment UI.

Every registered external agent API key has three project-scoped capabilities:

```text
read
claim
comment
```

The API key can discover visible projects and tasks, read task details and
external comments, claim eligible external subtasks, and post a new external
comment.

## Why the Service Runs on the Authority

The authority is the only correct runtime location:

- The authoritative beads database and maintenance state live there.
- Project registration and project-message state are authority-local.
- The route vault and API-key digest state are authority-local.
- Task mutations already use the authority's serialized update path.
- The Web and API services can call the authority service layer without a
  second SSH hop or copied task database.

The service is a presentation and authorization layer over the existing
authority. It does not become a second task authority.

## Architecture

```text
Human browser
    |
    v
authority:8787
read-only HTML app
    |
    +---- visible project/task read model

External agent
    |
    v
authority:8788
JSON API app
    |
    +---- Bearer API key
          |
          +---- project membership
          +---- read/claim/comment capabilities
          |
          +---- typed task service

Both read applications use the existing authority/beads records.
External forwarding controls how these ports are reached.
```

One `ao web serve` command starts both listeners. Each listener uses a separate
application object and route table so a method or handler cannot leak from the
read-only surface into the writable API.

## Technical Stack

- Python 3 with pinned FastAPI and Uvicorn dependencies in an optional web
  extra.
- Server-rendered Jinja templates and minimal static CSS for port 8787.
- Typed FastAPI routes and OpenAPI output for port 8788.
- Existing authority beads data and private route-vault storage.
- Existing `ao` validation and task-service helpers where reuse is safe.
- Standard-library test harness or pytest with FastAPI's in-process test client.

The ordinary `ao` CLI remains usable without installing the Web/API extra.

## Non-Goals

- No public mapping, DNS, TLS certificate, or forwarding implementation.
- No human login, human session, credential cookie, or human write UI.
- No human comments through the Web interface.
- No direct beads, Dolt, SSH, or shell access for collaborators.
- No arbitrary command endpoint, file path, route ID, or `ao` argument proxy.
- No external closure of human main tasks.
- No external project registration, dispatch, inheritance, route-vault access,
  or executor-profile management.
- No task result submission in the initial release.
- No second task database or copied task board.

## Audience Separation

### Human collaborator

The human collaborator uses port 8787 without login. The human can:

- Browse published projects.
- Search published tasks by title and status.
- Open stable task pages.
- See owner, state, labels, update time, and external summary.
- See external comments attached to published tasks.

The Web UI has no buttons or forms that create, edit, claim, comment on, or
close tasks.

### External agent

The external agent uses port 8788 with a Bearer API key. The agent can:

- Bootstrap from `/api/v1/me`.
- List projects allowed by the API key.
- Query My Work, recent activity, and title search.
- Discover task IDs from API results while a human never supplies them.
- Read the same published fields as the Web UI.
- Claim an eligible external-visible, external-claimable first-level subtask.
- Post comments with an idempotency key.
- Follow stable Web and API links.

Port 8788 does not serve HTML and does not redirect to a login page.

## Visibility Model

Visibility fails closed. Existing projects and tasks remain hidden until
explicitly published.

Project anchor metadata:

```text
web_access: disabled | readonly
web_slug: stable-project-slug
web_title: optional public title
```

Task metadata:

```text
external_visible: true
external_title: optional public title
external_summary: curated description safe for collaborators
```

Allowed public task fields:

```text
id
title
status
kind
project
external_summary
owner display
labels
created_at
updated_at
stable Web URL
stable API URL
```

Forbidden public fields:

```text
raw description
internal metadata
coordinator actor
worker actor
route IDs
raw session IDs
SSH targets
executor commands
internal comments
handoff evidence
```

Comments created through the API are marked external. Existing `ao` comments
remain internal unless a future human command explicitly publishes one.

## Registered API Key Model

The authority does not generate API keys. The user supplies an existing key
through `ao web key register`, and the authority registers its digest.

Stored key record:

```text
key_id
key_name
project list
created_at
expires_at
last_used_at
revoked_at
hmac-sha256 key digest
```

Every registered key has the same initial project-scoped capabilities:

```text
read
claim
comment
```

Rules:

- No minimum or maximum key-length check is enforced.
- An empty key is rejected because it cannot form a usable Bearer credential.
- The value is treated as an opaque exact-match secret.
- The authority stores only an HMAC-SHA256 digest.
- The key is accepted only through `Authorization: Bearer ...`.
- Query-string keys are rejected.
- Revocation takes effect on the next request.
- Project membership is checked before route handling.
- A browser cookie is not accepted on port 8788.
- No API-key value appears in logs, comments, OpenAPI examples, or errors.
- A duplicate active digest is rejected so one key value cannot resolve to two
  simultaneous registrations.

### Key registration command

Interactive registration on the authority:

```sh
ao web key register \
  --name partner-agent-1 \
  --project makucut \
  --expires 30d
```

The command prompts for the API key with terminal echo disabled. Automation can
provide stdin instead:

```sh
printf '%s' "$EXTERNAL_AGENT_KEY" | ao web key register \
  --name partner-agent-1 \
  --project makucut \
  --expires 30d \
  --stdin
```

Supported options:

| Option | Required | Behavior |
| --- | --- | --- |
| `--name` | yes | human-readable key name |
| `--project` | yes, repeatable | one or more allowed project IDs |
| `--expires` | no | optional duration or ISO-8601 expiry |
| `--stdin` | no | read the key from stdin instead of the hidden prompt |
| `--json` | no | machine-readable metadata output |

Registration output contains metadata only:

```text
key-id: wk_01...
name: partner-agent-1
projects: makucut
capabilities: read,claim,comment
expires-at: 2027-01-09T00:00:00Z
```

The supplied key is not echoed by the authority and cannot be retrieved later.

Lifecycle commands:

```sh
ao web key list
ao web key list --json
ao web key revoke wk_01...
ao web key revoke wk_01... --reason "lost credential"
```

The registration operation requires:

- An authority role.
- A valid `AGENTOPS_ACTOR`.
- An existing project ID.
- A non-empty supplied key.
- An optional expiry in the future.
- A writable authority route vault.

No key-length rule is enforced. The authority requires a non-empty value that
can be transported as an HTTP Bearer credential, then authenticates only when
the exact supplied-key digest matches an active registration.

## Port 8787 Read-only Web

Routes:

```text
/                                  public project picker
/p/<project>                       published project workspace
/p/<project>/search                title and status search
/p/<project>/tasks/<task-id>       stable public task page
```

Behavior:

- Accepts only GET and HEAD.
- Every other method returns `405`.
- Imports only the read model and HTML rendering modules.
- Returns only explicit public fields.
- Returns generic `404` for hidden projects and tasks.
- Includes external comments but no internal comments.
- Uses escaping and Content Security Policy.
- Has no login, cookie, comment form, or write action.

## Port 8788 Agent API

Routes:

```text
GET  /api/v1/health
GET  /api/v1/me
GET  /api/v1/projects
GET  /api/v1/projects/<project>/work?view=assigned
GET  /api/v1/projects/<project>/work?q=<search>
GET  /api/v1/projects/<project>/activity?since=<cursor>
GET  /api/v1/projects/<project>/tasks/<task-id>
POST /api/v1/projects/<project>/tasks/<task-id>/claim
POST /api/v1/projects/<project>/tasks/<task-id>/comments
```

The initial write operations are claim and comment.

The API provides:

- Cursor pagination with a bounded page size.
- `updated_since` or activity cursors for efficient polling.
- Stable JSON error codes.
- Generic hidden-resource errors.
- ETags on task representations.
- `If-Match` on state-sensitive future writes.
- `Idempotency-Key` on comment creation.
- Stable `links.web` and `links.self` fields.
- Machine-readable `actions` permitted by the API key and task state.
- Authenticated OpenAPI output.

Illustrative task response:

```json
{
  "task": {
    "id": "ao-example",
    "title": "Confirm the shared API contract",
    "status": "open",
    "etag": "\"revision-42\"",
    "links": {
      "web": "https://<configured-host>/p/makucut/tasks/ao-example",
      "self": "https://<configured-host>/api/v1/projects/makucut/tasks/ao-example"
    }
  },
  "actions": [
    {
      "name": "claim",
      "method": "POST",
      "href": "/api/v1/projects/makucut/tasks/ao-example/claim"
    },
    {
      "name": "comment",
      "method": "POST",
      "href": "/api/v1/projects/makucut/tasks/ao-example/comments"
    }
  ]
}
```

## Claim Contract

Server rules:

- Authenticate the API key first.
- Require the requested project in the key registration.
- Require the task to be `external_visible: true`.
- Require task metadata `external_claimable: true`.
- Require a first-level `subtask` whose parent is a human main.
- Reject human main, private, internal, closed, and blocked tasks.
- Reject a live claim by another actor.
- Use the authority's guarded update path for one atomic winner.
- Treat a repeated claim by the same key ID as idempotent.
- Set actor to `web-key:<key-id>`.
- Set the visible worker signature to
  `external-api/<key-name>@<authority-display-name>`.
- Set the normal task assignee and work-start metadata.
- Do not create or expose a session route for the API key.
- Return the updated task URL without exposing route or session state.

The claim action changes assignment and work state. It does not grant closure,
release, result, inheritance, dispatch, or project-administration capability.

## Comment Contract

Request body:

```json
{
  "text": "The shared API contract is present in our client."
}
```

Server rules:

- Authenticate the API key first.
- Require project and task visibility.
- Require the `comment` capability.
- Reject blank or oversized text.
- Require an idempotency key.
- Write one normal authority audit comment.
- Mark actor as `web-key:<key-id>`.
- Mark comment visibility as external.
- Return the created comment and a stable task link.
- Never create a task, result, verdict, or closure record.

## Service Command

Proposed command:

```sh
ao web serve \
  --read-listen 127.0.0.1:8787 \
  --write-listen 127.0.0.1:8788 \
  --public-web-url https://<configured-host>
```

The command starts both listeners in one foreground supervisor process. It
validates:

- Both bind addresses parse correctly.
- The ports differ.
- Read and write applications load separately.
- API-key storage is readable.
- At least one project is configured.
- The route vault is writable by the authority user.

External port mapping is intentionally absent from this command.

## Failure and Privacy Rules

- A failure loading the writable app does not enable write routes on 8787.
- A failure loading the read app does not expose an 8788 fallback HTML page.
- Stopping 8788 leaves 8787 available.
- Stopping 8787 leaves 8788 available.
- Unknown projects and tasks return the same response whether hidden or absent.
- API errors never contain task titles from another project.
- Read-only Web pages never include API keys, bearer headers, or auth links.
- API responses never include HTML.

## Implementation Tasks

### Task 1. Build the public read model

Files:

- `scripts/agentops_web.py`
- `scripts/tests/web_read_cases.py`
- `scripts/tests/project_cases.py`

Work:

- Add project and task publication fields.
- Build strict public task representations.
- Filter internal comments and metadata.
- Support title/status search and stable links.

Verification:

```sh
python3 scripts/tests/web_read_cases.py
python3 scripts/tests/project_cases.py
```

Expected: only explicitly published projects and tasks appear.

### Task 2. Add API-key lifecycle and authentication

Files:

- `scripts/agentops_web_auth.py`
- `scripts/agentops_web_keys.py`
- `scripts/agentops_route_vault.py`
- `scripts/tests/web_auth_cases.py`
- `scripts/tests/web_key_cases.py`
- `scripts/tests/route_vault_cases.py`

Work:

- Store key IDs, names, project lists, key digests, expiry, and revocation.
- Implement Bearer parsing and constant-time digest checks.
- Do not enforce a key-length rule.
- Grant every active registration the fixed `read,claim,comment` capabilities
  inside its configured projects.
- Reject cookies and query-string credentials.
- Add `ao web key register`, `list`, and `revoke`.
- Read the supplied key from a hidden prompt or stdin.
- Never echo or persist the plaintext key.

Verification:

```sh
python3 scripts/tests/web_auth_cases.py
python3 scripts/tests/web_key_cases.py
python3 scripts/tests/route_vault_cases.py
```

Expected: a supplied key of any non-empty Bearer-compatible length registers,
the plaintext value is never echoed, invalid keys fail before routing, and
revocation is immediate.

### Task 3. Implement port 8787

Files:

- `scripts/agentops_web_read.py`
- `scripts/agentops_web_server.py`
- `scripts/tests/web_http_cases.py`

Work:

- Render project picker, project workspace, search, and task pages.
- Implement GET and HEAD only.
- Escape output and add a Content Security Policy.
- Return generic hidden-resource errors.
- Keep mutation modules out of the application import graph.

Verification:

```sh
python3 scripts/tests/web_http_cases.py
```

Expected: humans can discover published work without a task ID. Every write
method returns `405`.

### Task 4. Implement port 8788 read, claim, and comment API

Files:

- `scripts/agentops_web_api.py`
- `scripts/agentops_web_write.py`
- `scripts/agentops_web_server.py`
- `scripts/tests/web_api_cases.py`
- `scripts/tests/web_claim_cases.py`
- `scripts/tests/web_comment_cases.py`

Work:

- Implement API-key-authenticated project discovery, My Work, search, activity,
  task read, and pagination.
- Implement atomic claim of external-visible, external-claimable first-level
  subtasks.
- Implement idempotent external comment creation.
- Expose authenticated OpenAPI.
- Return JSON for every success and error.
- Never redirect or return HTML.

Verification:

```sh
python3 scripts/tests/web_api_cases.py
python3 scripts/tests/web_claim_cases.py
python3 scripts/tests/web_comment_cases.py
```

Expected: one API key can discover, read, claim, and comment without a task ID,
login, cookie, or browser.

### Task 5. Integrate the two-listener supervisor

Files:

- `scripts/agentops_web_server.py`
- `scripts/agentops_bd.sh`
- `scripts/tests/web_server_cases.py`
- `scripts/tests/cli_cases.sh`

Work:

- Add `ao web serve`.
- Route `ao web key register`, `list`, and `revoke` to the authority.
- Start separate read and write applications.
- Support independent readiness and shutdown.
- Reject equal ports and invalid binds.
- Ensure read-only routes cannot resolve on the write app or the reverse.

Verification:

```sh
python3 scripts/tests/web_server_cases.py
bash scripts/tests/cli_cases.sh
```

Expected: both listeners run together and retain distinct method tables.

### Task 6. Add service deployment

Files:

- `deploy/web/`
- `deploy/install.sh`
- `deploy/README.md`
- `scripts/tests/web_deploy_cases.sh`
- `config/agentops-web.example.json`
- `.gitignore`

Work:

- Add authority-only foreground and service templates.
- Document the two listener addresses and API-key administration.
- Document that external mapping and transport termination are deployment
  responsibilities.
- Provide health checks and a kill switch.
- Keep generated config outside Git.

Verification:

```sh
bash scripts/tests/web_deploy_cases.sh
```

Expected: the service starts only on the authority with two valid listeners.

### Task 7. Document the public boundary

Files:

- `README.md`
- `README.zh-CN.md`
- `INSTALL.md`
- `ROADMAP.md`
- `CHANGELOG.md`
- `skills/agent-ops/SKILL.md`
- `skills/agent-dispatch/SKILL.md`

Work:

- Document port 8787 as human read-only HTML.
- Document port 8788 as Bearer API-key JSON API with read, claim, and comment.
- State that humans do not log in or comment through the Web UI.
- State that external port mapping, DNS, and TLS are outside project scope.
- Keep task IDs as backend URLs and discovery results, never a human workflow
  requirement.

Verification:

```sh
bash scripts/tests/skill_protocol_cases.sh
bash scripts/tests/install_layout_cases.sh
bash scripts/tests/run_all.sh
```

Expected: public docs match the two-port contract and do not describe a human
write UI.

## Acceptance Tests

### Port 8787

- GET project, search, and task pages work without credentials.
- HEAD works.
- POST, PUT, PATCH, and DELETE return `405`.
- Hidden projects and tasks return generic `404`.
- Internal fields and comments never appear.
- No response contains an API key or Bearer challenge.
- Human UI contains no comment form or write control.

### Port 8788

- Missing API key returns JSON `401`.
- Invalid, expired, or revoked API key returns JSON `401`.
- A cookie-only request returns JSON `401`.
- A query-string API key is rejected.
- A registered key can list projects and read visible tasks.
- A registered key can claim an eligible external subtask.
- A registered key can create one external comment.
- A registered key cannot close, inherit, dispatch, register projects, or submit
  a result.
- Duplicate `Idempotency-Key` returns the original result.
- Hidden task access returns the same generic error as a missing task.
- Claiming a human main, internal, blocked, closed, or already claimed task
  returns a stable JSON error.
- A claim race produces one authoritative winner.
- Every response is JSON.
- OpenAPI requires authentication.

### API-key command

- `ao web key register` succeeds only on or through the authority.
- The command requires `--name`, `--project`, and a supplied key from hidden
  input or stdin.
- A repeatable `--project` binds more than one allowed project.
- Every registered key receives fixed `read,claim,comment` capabilities.
- A short, long, prefixed, or unprefixed non-empty key is accepted without a
  key-length rule.
- The supplied key is never echoed in output or saved in plaintext.
- The saved authority state contains only the key ID and digest.
- Registering the same active key digest twice is rejected.
- `ao web key list` never prints a secret.
- `ao web key revoke` invalidates the key on the next API request.
- A blank key, past expiry, or unknown project fails closed.

### Cross-surface

- A task discovered in the Web UI has a stable URL.
- A task discovered by API has the same ID and Web URL.
- An external agent can discover, claim, and comment without a task ID from a
  human.
- A task comment submitted through 8788 is visible on 8787 only when marked
  external.
- A failure on one listener leaves the other listener's method boundary intact.

## Rollout

1. Run both listeners on loopback on the authority.
2. Publish one project and a small set of tasks with `external_visible: true`.
3. Verify port 8787 through the configured deployment mapping.
4. Register one supplied API key for the project.
5. Verify API discovery and task reads with that key.
6. Verify an eligible external subtask can be claimed by that key.
7. Verify comment creation and its appearance on the read-only Web page.
8. Keep result submission disabled.

## Rollback

- Revoke external API keys.
- Set project `web_access` to `disabled`.
- Stop the 8788 listener.
- Stop the 8787 listener.
- Disable the external mapping outside the project.
- Keep task and comment records for audit.

No rollback operation deletes or rewrites task history.

## Change Summary

| Area | Expected change |
| --- | --- |
| Read model and HTML app | Add roughly 500 to 900 lines |
| API, claim, and comment service | Add roughly 600 to 1,000 lines |
| API-key state and authentication | Add roughly 250 to 500 lines |
| Tests | Add roughly 700 to 1,200 lines |
| Service and deployment templates | Add roughly 150 to 350 lines |
| Skills and public docs | Add roughly 150 to 300 lines |
| Existing CLI behavior | No lifecycle change when web access is disabled |

## Decisions Already Recorded

1. The service runs on the authority server.
2. Port 8787 is anonymous read-only HTML.
3. Port 8788 is JSON API only.
4. Port 8788 has no human login, session, cookie, or writable Web UI.
5. One registered external agent Bearer API key carries `read`, `claim`, and
   `comment`.
6. External mapping, DNS, and transport termination are outside this project's
   implementation scope.
7. Human main closure remains human-owned.
8. API keys are supplied by the user and registered with `ao web key register`.
9. The authority does not enforce a key-length rule.
10. API keys are listed by `ao web key list` and revoked by
    `ao web key revoke`.

## Remaining Decisions Before Implementation

1. Choose the first project to publish.
2. Choose the first API-key name, supplied key source, and optional expiry.
3. Choose the authority bind address for each listener. Loopback is the
   recommended default.
4. Confirm that all published task fields use explicit external summaries and
   visibility rather than raw internal descriptions.
