# External Collaborator Work Password Access

## Goal

Let external collaborators use one owner-issued work permission password to
understand selected Agent Ops work without SSH. Their agents can read those
tasks, claim eligible external subtasks, and add comments through an
authenticated JSON API.

The human-facing surface is a read-only Web board. The agent-facing surface is a
JSON API protected by a Bearer work password. Both run on the authority host.

The external mapping server, public addresses, DNS, TLS termination, and
port-forwarding rules are outside this repository's implementation scope.
The test server is also a separate deployment target. When its gateway accepts
the same work password, `ao web connect` provides the collaborator-side profile
for the published task board and API.

## Final Boundary

The authority exposes two listeners:

| Port | Surface | Authentication | Methods | Response |
| --- | --- | --- | --- | --- |
| `8787` | read-only Web | none | `GET`, `HEAD` | HTML only |
| `8788` | agent API | Bearer work password | authenticated `GET`, `HEAD`, `POST` | JSON only |

Port 8787 never exposes mutation routes. Port 8788 never exposes a login page,
browser session, cookie flow, HTML page, or human comment UI.

Every registered work password grants three permissions within its registered
projects:

```text
read
claim
comment
```

The work password can discover visible projects and tasks, read task details and
external comments, claim eligible external subtasks, and post a new external
comment.

## Why the Service Runs on the Authority

The authority is the only correct runtime location:

- The authoritative beads database and maintenance state live there.
- Project registration and project-message state are authority-local.
- The route vault and work-password digest state are authority-local.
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
    +---- Bearer work password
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

- Python 3 standard-library HTTP servers, template rendering, and JSON handling.
- Server-rendered HTML and minimal inline CSS for port 8787.
- Versioned JSON routes and a generated OpenAPI document for port 8788.
- Existing authority beads data and private route-vault storage.
- Existing `ao` validation and task-service helpers where reuse is safe.
- Standard-library `unittest` and isolated `bd` command fixtures.

The ordinary `ao` CLI and the web service do not require additional Python
packages.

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

The external agent uses port 8788 with a Bearer work password. The agent can:

- Bootstrap from `/api/v1/me`.
- List projects allowed by the work password.
- Query My Work, recent activity, and title search.
- Discover task IDs from API results while a human never supplies them.
- Read the same published fields as the Web UI.
- Claim an eligible external-visible, external-claimable first-level subtask.
- Post comments with an idempotency key.
- Follow stable Web and API links.

Port 8788 does not serve HTML and does not redirect to a login page.

## Visibility Model

Project visibility fails closed. Existing projects remain hidden until their
human main anchor sets `web_access: readonly`.

Within a published project, every non-private task is visible by default.
Set `external_visible: false` to hide a specific task. Private records are
always hidden, even if they explicitly request visibility.

Project anchor metadata:

```text
web_access: disabled | readonly
web_slug: stable-project-slug
web_title: optional public title
```

Task metadata:

```text
external_visible: false     optional opt-out; absent means visible
external_claimable: false   optional opt-out; absent means claimable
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

## Registered Work Password Model

The owner creates a work permission password outside Agent Ops and sends it to
the collaborator through the owner's chosen channel. The authority never
generates or displays that password.

The owner registers the supplied password on the authority:

```sh
ao web access register \
  --name partner-agent-1 \
  --project makucut \
  --expires 30d
```

The command prompts for the work password with terminal echo disabled.
Automation can provide stdin instead:

```sh
printf '%s' "$WORK_ACCESS_PASSWORD" | ao web access register \
  --name partner-agent-1 \
  --project makucut \
  --expires 30d \
  --stdin
```

Stored access record:

```text
access_id
access_name
project list
created_at
expires_at
last_used_at
revoked_at
hmac-sha256 password digest
```

Every registered work password has the same permissions:

```text
read
claim
comment
```

Rules:

- No password-length rule is enforced.
- An empty password is rejected.
- The password is treated as an opaque exact-match Bearer credential.
- The authority stores only an HMAC-SHA256 digest.
- The password is accepted only through `Authorization: Bearer ...`.
- Query-string passwords are rejected.
- Revocation takes effect on the next request.
- Project membership is checked before route handling.
- A browser cookie is not accepted on port 8788.
- No password appears in logs, comments, OpenAPI examples, or errors.
- A duplicate active digest is rejected so one password cannot resolve to two
  simultaneous registrations.

Supported registration options:

| Option | Required | Behavior |
| --- | --- | --- |
| `--name` | yes | human-readable access name |
| `--project` | yes, repeatable | one or more allowed project IDs |
| `--expires` | no | optional duration or ISO-8601 expiry |
| `--stdin` | no | read the password from stdin instead of the hidden prompt |
| `--json` | no | machine-readable metadata output |

Registration output contains metadata only:

```text
access-id: wa_01...
name: partner-agent-1
projects: makucut
capabilities: read,claim,comment
expires-at: 2027-01-09T00:00:00Z
```

Lifecycle commands:

```sh
ao web access list
ao web access list --json
ao web access revoke
ao web access revoke --reason "work completed"
```

Revocation prompts for the existing work password with terminal echo disabled,
then revokes the active registration whose password digest matches exactly.
No access ID or access name is required. Automation can provide stdin instead:

```sh
printf '%s' "$WORK_ACCESS_PASSWORD" | ao web access revoke --stdin
```

A password that does not match an active registration fails without changing
another access record. `ao web access list` remains available for inspecting
the resulting access metadata.

The registration operation requires:

- Authority-side task and access state, reached through the existing `ao` route.
- A valid `AGENTOPS_ACTOR`.
- An existing project ID.
- A non-empty supplied work password.
- An optional expiry in the future.
- A writable authority route vault.

No password-length rule is enforced. The password must be transportable as an
HTTP Bearer value. Authentication succeeds only when the exact supplied
password digest matches an active registration.

The command can run from a normal client checkout. The existing `ao` SSH route
forwards the operation to the authority. Password prompting happens on the
caller's machine and the value is sent over the established SSH stdin stream,
so the user does not log in to the authority host.

### Collaborator connection command

The collaborator receives the base URL and work password, then runs one command:

```sh
ao web connect <base-url> --name partner-agent-1
```

The command:

- Prompts for the work password with echo disabled.
- Sends `Authorization: Bearer <work-password>` to port 8788 `/api/v1/me`.
- Stops without writing local state when authentication fails.
- Writes a private local access profile with mode `0600`.
- Stores the forwarded API base URL, access name, project list, and work
  password.
- Prints the accessible projects and a short task-board summary.
- Never opens or passes credentials to the port 8787 HTML application.

After the one-command connection, normal web commands such as
`ao web board`, `ao web claim`, and `ao web comment` use the private profile.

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
- Machine-readable `actions` permitted by the work password and task state.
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
      "web": "https://<task-host>/p/makucut/tasks/ao-example",
      "self": "https://<api-host>/api/v1/projects/makucut/tasks/ao-example"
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

- Authenticate the work password first.
- Require the requested project in the work-password registration.
- Require the task to be `external_visible: true`.
- Treat an absent `external_claimable` as true and reject only an explicit false.
- Require a first-level `subtask` whose parent is a human main.
- Reject human main, private, internal, closed, and blocked tasks.
- Reject a live claim by another actor.
- Use the authority's guarded update path for one atomic winner.
- Treat a repeated claim by the same access ID as idempotent.
- Set actor to `web-access:<access-id>`.
- Set the visible worker signature to
  `external-access/<access-name>@<authority-display-name>`.
- Set the normal task assignee and work-start metadata.
- Do not create or expose a session route for the work password.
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

- Authenticate the work password first.
- Require project and task visibility.
- Require the `comment` capability.
- Reject blank or oversized text.
- Require an idempotency key.
- Write one normal authority audit comment.
- Mark actor as `web-access:<access-id>`.
- Mark comment visibility as external.
- Return the created comment and a stable task link.
- Never create a task, result, verdict, or closure record.

## Service Command

Proposed command:

```sh
ao web serve \
  --read-listen 127.0.0.1:8787 \
  --write-listen 127.0.0.1:8788 \
  --public-web-url https://<task-host> \
  --public-api-url https://<api-host>
```

The command starts both listeners in one foreground supervisor process. It
validates:

- Both bind addresses parse correctly.
- The ports differ.
- Read and write applications load separately.
- Work-password storage is readable.
- At least one project is configured.
- The route vault is writable by the authority user.

The authority-local config may set `public_web_url` and `public_api_url`
separately. The actual config file stays under `~/.config/agent-ops/` and is
ignored by Git. Only generic example hosts are published.

External port mapping is intentionally absent from this command.

## Failure and Privacy Rules

- A failure loading the writable app does not enable write routes on 8787.
- A failure loading the read app does not expose an 8788 fallback HTML page.
- Stopping 8788 leaves 8787 available.
- Stopping 8787 leaves 8788 available.
- Unknown projects and tasks return the same response whether hidden or absent.
- API errors never contain task titles from another project.
- Read-only Web pages never include work passwords, bearer headers, or auth
  links.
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

Expected: only explicitly published projects appear, with non-private tasks
visible by default and private or explicitly hidden records excluded.

### Task 2. Add work-password lifecycle and authentication

Files:

- `scripts/agentops_web_auth.py`
- `scripts/agentops_web_access.py`
- `scripts/agentops_route_vault.py`
- `scripts/tests/web_auth_cases.py`
- `scripts/tests/web_access_cases.py`
- `scripts/tests/route_vault_cases.py`

Work:

- Store access IDs, names, project lists, password digests, expiry, and
  revocation.
- Implement Bearer parsing and constant-time digest checks.
- Do not enforce a password-length rule.
- Grant every active registration the fixed `read,claim,comment` capabilities
  inside its configured projects.
- Reject cookies and query-string credentials.
- Add `ao web access register`, `list`, and `revoke`.
- Read the supplied password from a hidden prompt or stdin.
- Revoke by matching the supplied password digest against the active access
  record.
- Never echo or persist the plaintext password.

Verification:

```sh
python3 scripts/tests/web_auth_cases.py
python3 scripts/tests/web_access_cases.py
python3 scripts/tests/route_vault_cases.py
```

Expected: a supplied password of any non-empty Bearer-compatible length
registers, the plaintext value is never echoed, invalid passwords fail before
routing, and revocation is immediate.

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

- Implement work-password-authenticated project discovery, My Work, search,
  activity,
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

Expected: one work password can discover, read, claim, and comment without a
task ID, login, cookie, or browser.

### Task 5. Integrate the two-listener supervisor

Files:

- `scripts/agentops_web_server.py`
- `scripts/agentops_web_client.py`
- `scripts/agentops_bd.sh`
- `scripts/tests/web_server_cases.py`
- `scripts/tests/web_client_cases.py`
- `scripts/tests/cli_cases.sh`

Work:

- Add `ao web serve`.
- Route `ao web access register`, `list`, and `revoke` to the authority.
- Start separate read and write applications.
- Support independent readiness and shutdown.
- Add `ao web connect` with hidden password input and local `0600` profile.
- Add `ao web board`, `ao web claim`, and `ao web comment` profile consumers.
- Reject equal ports and invalid binds.
- Ensure read-only routes cannot resolve on the write app or the reverse.

Verification:

```sh
python3 scripts/tests/web_server_cases.py
python3 scripts/tests/web_client_cases.py
bash scripts/tests/cli_cases.sh
```

Expected: both listeners retain distinct method tables, and one `ao web
connect` command authenticates and exposes the collaborator task board.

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
- Document the two listener addresses and work-password administration.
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
- Document port 8788 as Bearer work-password JSON API with read, claim, and
  comment.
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
- No response contains a work password or Bearer challenge.
- Human UI contains no comment form or write control.

### Port 8788

- Missing work password returns JSON `401`.
- Invalid, expired, or revoked work password returns JSON `401`.
- A cookie-only request returns JSON `401`.
- A query-string work password is rejected.
- A registered work password can list projects and read visible tasks.
- A registered work password can claim an eligible external subtask.
- A non-private first-level subtask without `external_claimable` is claimable.
- `external_claimable: false` keeps an otherwise eligible task unclaimable.
- A registered work password can create one external comment.
- A registered work password cannot close, inherit, dispatch, register projects,
  or submit a result.
- Duplicate `Idempotency-Key` returns the original result.
- Hidden task access returns the same generic error as a missing task.
- Claiming a human main, internal, blocked, closed, or already claimed task
  returns a stable JSON error.
- A claim race produces one authoritative winner.
- Every response is JSON.
- OpenAPI requires authentication.

### Work-password commands

- `ao web access register` succeeds only on or through the authority.
- The command requires `--name`, `--project`, and a supplied password from
  hidden input or stdin.
- A repeatable `--project` binds more than one allowed project.
- Every registered password receives fixed `read,claim,comment` capabilities.
- A short, long, prefixed, or unprefixed non-empty password is accepted without
  a password-length rule.
- The supplied password is never echoed in output or saved in authority
  plaintext.
- The saved authority state contains only the access ID and digest.
- Registering the same active password digest twice is rejected.
- `ao web access list` never prints a password.
- `ao web access revoke` prompts for the existing password and needs no access
  ID.
- `ao web access revoke --stdin` accepts the password through stdin.
- A revoke command with the exact active password invalidates that password on
  the next API request.
- A wrong or unknown password does not revoke another access record.
- A blank password, past expiry, or unknown project fails closed.
- `ao web connect <base-url> --name ...` prompts for the password.
- A failed connect writes no local access profile.
- A successful connect writes one mode-`0600` local profile and prints the task
  board summary.
- Subsequent `ao web board`, `ao web claim`, and `ao web comment` commands use
  that profile.

### Cross-surface

- A task discovered in the Web UI has a stable URL.
- A task discovered by API has the same ID and Web URL.
- An external agent can discover, claim, and comment without a task ID from a
  human.
- A non-private task without `external_visible` appears in a published project.
- A private task never appears, including when it explicitly sets
  `external_visible: true`.
- A task comment submitted through 8788 is visible on 8787 only when marked
  external.
- A failure on one listener leaves the other listener's method boundary intact.

## Rollout

1. Run both listeners on loopback on the authority.
2. Publish one project and a small set of tasks with `external_visible: true`.
3. Verify port 8787 through the configured deployment mapping.
4. Register one owner-issued work password for the project.
5. Run one `ao web connect` command and verify task-board discovery.
6. Verify API reads, eligible external claim, and comment creation with the
   authenticated password.
7. Verify the comment appears on the read-only Web task page.
8. Keep result submission disabled.

## Rollback

- Revoke external work passwords.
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
| Work-password state, client profile, and authentication | Add roughly 350 to
  650 lines |
| Tests | Add roughly 700 to 1,200 lines |
| Service and deployment templates | Add roughly 150 to 350 lines |
| Skills and public docs | Add roughly 150 to 300 lines |
| Existing CLI behavior | No lifecycle change when web access is disabled |

## Decisions Already Recorded

1. The service runs on the authority server.
2. Port 8787 is anonymous read-only HTML.
3. Port 8788 is JSON API only.
4. Port 8788 has no human login, session, cookie, or writable Web UI.
5. One registered external work password carries `read`, `claim`, and `comment`.
6. External mapping, DNS, and transport termination are outside this project's
   implementation scope.
7. Human main closure remains human-owned.
8. Work passwords are supplied by the owner and registered with
   `ao web access register`.
9. The authority does not enforce a password-length rule.
10. Work passwords are listed with `ao web access list` and revoked by
    submitting the existing password directly to `ao web access revoke`.
11. A collaborator connects with one `ao web connect` command and a private
    local profile.

## Remaining Decisions Before Implementation

1. Choose the first project to publish.
2. Choose the first access name, supplied password source, and optional expiry.
3. Choose the authority bind address for each listener. Loopback is the
   recommended default.
4. Confirm that all published task fields use explicit external summaries and
   visibility rather than raw internal descriptions.
