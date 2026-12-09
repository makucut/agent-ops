# External Collaborator Web Access

## Goal

Give invited LAN collaborators a secure browser and API path into selected
Agent Ops projects without SSH and without requiring them to remember task IDs.

The core product problem is task discoverability. External developers should
open a project workspace, see work assigned to them, search by title and
context, follow recent activity, and share stable links. The task ID remains the
canonical identifier behind each URL, while human collaboration uses names,
cards, filters, and clickable links.

The browser workspace serves people. The JSON API serves agents. They share one
gateway, one forwarded LAN port, the same project visibility, and the same
underlying task records. An external agent receives a base URL and one scoped
Bearer token, then discovers projects and work, reads tasks, and posts comments
without using the Web UI, a browser session, or a task ID supplied by a human.

## Recommended Direction

Add a small web gateway that runs on the authority host. The gateway exposes a
project workspace and a versioned typed HTTP API, then calls an internal Agent
Ops service layer. Both interfaces use the same collaborator identity, project
memberships, visibility rules, and mutation permissions.

The chosen deployment shape is:

```text
External browser or agent
        |
existing LAN port-forwarding layer
        |
authority LAN address or loopback
        |
<authority-address>:8787 ao web serve
        |
Agent Ops authorization and visibility filters
        |
existing ao service layer and beads authority
```

No public ingress is required. If the existing forwarder runs on a different
machine, `ao web serve` binds `127.0.0.1:8787` and the forwarder reaches that
loopback port. If the forwarder listens on the authority host itself, the
service may bind an explicit authority LAN address such as
`<authority-lan-ip>:8787`. Binding all interfaces is an explicit operator
choice.

Do not expose the beads database, Dolt port, SSH, or an arbitrary command
endpoint to collaborators.

### Why the Gateway Runs on the Authority

The authority is the only correct runtime location:

- The authoritative beads database and maintenance jobs live there.
- The authority route vault owns collaborator sessions and hashed agent tokens.
- Project registration, project-message state, and task mutations are already
  authority-local.
- Web reads and writes avoid a second network hop back through the client SSH
  wrapper.
- One service and one writer preserve the existing single-authority model.

A client-hosted gateway would need remote task access, duplicated permission
state, and a new failure boundary. It is outside this plan.

## Product Principles

1. A new collaborator can start from a project URL and needs no CLI task number.
2. A task link remains stable even when its title or status changes.
3. “My work”, mentions, assignments, and recent activity replace manual ID
   tracking.
4. Every external view requires explicit project and task visibility.
5. Human main tasks remain human-owned. External access never creates or
   transfers that ownership.
6. External actions use the existing task, comment, result, and closure flow.
7. Web access is disabled by default and can be revoked without changing task
   history.
8. People use the HTML workspace, agents use `/api/v1`, and both consume the
   same data boundaries.

## Non-Goals

- No browser shell, terminal, file browser, or arbitrary `ao` command runner.
- No direct database connection for collaborators.
- No public anonymous mutation access.
- No enterprise RBAC, organization hierarchy, or approval workflow.
- No external closure of human main tasks.
- No external coordinator inheritance, dispatch, route-vault access, project
  registration, or executor-profile control.
- No second task database or copied board state.

## Technical Stack

- Python 3 with a pinned FastAPI and Uvicorn web extra.
- Server-rendered Jinja templates with small progressive-enhancement scripts.
- Existing authority beads records and route-vault state.
- Existing `ao` validation and task-mutation helpers where reuse is safe.
- `pytest`-style HTTP tests or the repository’s standard-library test harness
  with FastAPI’s in-process test client.
- The existing LAN forwarding layer for reachability and optional TLS
  termination.

The CLI package stays usable without the web extra. `deploy/install.sh` should
install or validate the optional web dependencies only when the operator
enables web access.

## Primary User Journeys

### Agent bootstrap

An external agent receives a base URL and a token with `read` and `comment`
scopes through the approved invitation process. It sends the token in the
`Authorization: Bearer ...` header and reads its identity, memberships, active
scopes, and links to the project and “My work” endpoints.

The agent can call “My work” and search without knowing a task ID. Responses
include a canonical ID, title, status, stable Web URL, API URL, ETag, and the
allowed next actions. The initial write action is posting a comment. The API
returns JSON only and never redirects an agent into the HTML interface.

### First visit

An invited developer opens `https://ops.example.com` and authenticates through
the configured identity provider. The home page shows only projects they can
access, with visible counts for work assigned to them, work waiting for reply,
and recent project activity.

### Find work without a task number

The project workspace supports:

- “My work”, grouped by claimed, assigned, review request, and waiting on me.
- Title and comment search.
- Status, owner, label, and update-time filters.
- Recent activity with author and task title.
- A share link that always uses the stable task URL.
- Deep links to the latest relevant comment.

The interface may display `ao-...` as a secondary identifier. Users are never
required to type or remember it.

### Ask for work or discuss a task

A person comments through the Web UI. An external agent posts a comment through
`POST /api/v1/projects/<project>/tasks/<task-id>/comments`. The coordinator sees
the same record in `ao` with the collaborator identity and external visibility
marker. Human-originated proposals remain a later Web UI capability.

### Work on an assigned subtask

An external worker opens “My work”, selects an external-claimable subtask, and
records a claim or result through the web gateway. The coordinator reviews and
closes. The collaborator cannot close a human main task.

### Share work with another person or agent

The task page has a copy-link action. A notification or API response can include
the task title, stable LAN or forwarder URL, and API URL. The canonical task ID
remains in the URL and API record.

## LAN Binding and Transport

| Bind mode | Use when | Default |
| --- | --- | --- |
| `127.0.0.1:8787` | the existing forwarder runs on another process or host | yes |
| `<authority-lan-ip>:8787` | the existing forwarding layer needs an explicit LAN listener | supported |
| `0.0.0.0:8787` | operator intentionally accepts every local interface | explicit flag only |

The application cannot determine whether the existing forwarding layer provides
TLS. If traffic reaches the gateway as plain HTTP on a shared LAN, the
documentation must state that another LAN peer may observe Bearer tokens and
session cookies. Prefer having the existing forwarder terminate HTTPS. A local
`--allow-http-lan` flag can support the accepted topology, but it must print a
clear transport warning and never enable anonymous access.

## Identity Model

People authenticate to the HTML interface through a one-time invite link that
creates a signed session cookie. The invite has an expiry, project scope, role,
and single-use state. An optional `trusted_proxy_identity` mode may consume an
authenticated identity header, but only from a configured forwarder address.

Agents authenticate to `/api/v1` with a Bearer token and never need a browser
cookie. Human sessions and agent tokens both map to the same collaborator
record.

Local collaborator records live in the authority route vault or another
existing `0600` authority state file. Raw external API tokens are shown once,
stored only as hashes, and recorded with creation and revocation timestamps.

Agent tokens include collaborator ID, project scope, role, optional expiry, and
revocation state. Token values never appear in task data, logs, URLs, or API
responses after creation.

The initial external agent token grants `read` and `comment`. Additional
`propose`, `claim`, and `result` scopes remain disabled until their later
rollout phases.

Minimum roles:

| Role | Read visible projects | Comment or propose | Claim assigned external subtasks | Submit result | Close human main |
| --- | --- | --- | --- | --- | --- |
| viewer | yes | no | no | no | no |
| contributor | yes | yes | no | no | no |
| worker | yes | yes | yes | yes | no |
| existing human owner via `ao` | yes | yes | normal rule | normal rule | yes |

This is a small application-level capability map, not an organization-wide RBAC
system.

## Visibility Model

Visibility fails closed. Existing projects and tasks remain hidden until a
human or coordinator publishes selected data.

Project anchor metadata:

```text
web_access: disabled | readonly | collaborate
web_slug: stable-project-slug
web_title: optional public title
```

Task metadata:

```text
external_visible: true
external_title: optional public title
external_summary: curated description safe for collaborators
external_claimable: true
external_assignee: collaborator-id
```

Comment visibility:

- comments created through the web gateway are marked external and visible to
  collaborators on that task.
- comments created through `ao` remain internal unless explicitly marked
  external.
- task descriptions, metadata, route IDs, raw sessions, worker commands,
  secrets, and internal audit comments are never serialized directly to the
  browser.

## One Forwarded Port with Separate Human and Agent Surfaces

The same forwarded LAN port and application process serve both clients:

| Client | Routes | Authentication | Response |
| --- | --- | --- | --- |
| people | `/`, `/p/...`, `/me` | invite and signed session | HTML |
| agents | `/api/v1/...` | scoped Bearer token | JSON only |

Path routing prevents an agent request from receiving HTML or a Web login
redirect. Human comments use cookie/CSRF protection. Agent comments use a
Bearer token, idempotency key, and the same project and task authorization.

Initial browser routes:

```text
/                                  project picker and “My work”
/p/<project>                       visible project workspace
/p/<project>/search                title, comment, status, and owner search
/p/<project>/tasks/<task-id>       stable task page
/p/<project>/proposals             external proposal inbox
/me                                memberships and token status
```

Initial versioned JSON API:

```text
GET  /api/v1/health
GET  /api/v1/me
GET  /api/v1/projects
GET  /api/v1/projects/<project>/work?view=assigned
GET  /api/v1/projects/<project>/work?q=<search>
GET  /api/v1/projects/<project>/activity?since=<cursor>
GET  /api/v1/projects/<project>/tasks/<task-id>
POST /api/v1/projects/<project>/tasks/<task-id>/comments
```

The initial agent write operation is comments. Proposal, claim, and result
endpoints remain later phases and must not appear as allowed actions for the
initial token.

The API accepts typed JSON fields and fixed operations. It never accepts a
command string, file path, route ID, shell argument, or arbitrary `ao`
subcommand.

The API contract includes:

- Explicit page-size limits and cursor pagination.
- `updated_since` or activity cursors for efficient polling.
- Stable JSON error codes and no hidden-resource existence leaks.
- `ETag` and `If-Match` for mutations that depend on current task state.
- `Idempotency-Key` for comments, proposals, claims, and results.
- An OpenAPI schema available only to authenticated collaborators.
- Stable `links.web` and `links.self` fields on every task representation.
- Machine-readable `actions` limited to operations allowed by the token role.

An illustrative task response:

```json
{
  "task": {
    "id": "ao-example",
    "title": "Confirm the shared API contract",
    "status": "open",
    "etag": "\"revision-42\"",
    "links": {
      "web": "https://ops.example.com/p/makucut/tasks/ao-example",
      "self": "https://ops.example.com/api/v1/projects/makucut/tasks/ao-example"
    }
  },
  "actions": [
    {
      "name": "comment",
      "method": "POST",
      "href": "/api/v1/projects/makucut/tasks/ao-example/comments"
    }
  ]
}
```

## Administrator Commands

Proposed `ao` surface for setup and revocation:

```sh
ao web serve --listen 127.0.0.1:8787
ao web serve --listen <authority-lan-ip>:8787
ao web invite create --project <project> --role contributor --expires 24h
ao web collaborator add <identity> --project <project> --role viewer
ao web collaborator list
ao web collaborator revoke <identity>
ao web token create --collaborator <identity> --role contributor \
  --scope read,comment
ao web token create --collaborator <identity> --role worker --scope work
ao web token revoke <token-id>
ao web status
```

The web server refuses to start without an identity mode, trusted proxy
configuration, and at least one allowed project. A development auth stub is
available only with `--dev-auth` on loopback.

## Storage and Audit

No second board database is introduced.

- Projects, tasks, comments, claims, results, and closure remain in beads.
- Collaborator identities, hashed agent tokens, and server sessions extend the
  existing authority-private state.
- Every mutation records `web_actor`, collaborator ID, request ID, operation,
  and result in the task comment or authority log.
- Logs redact cookies, bearer tokens, proxy assertions, raw session routes, and
  response bodies that may contain comments.
- “My work” and recent activity are derived from visible tasks and comments. A
  short in-memory cache is allowed, but no separate writable task cache.

## Security Controls

The implementation must include:

- Existing forwarder reachability with loopback binding by default.
- Explicit LAN binding with a startup warning when the address is not loopback.
- HTTPS preferred through the existing forwarder, with plain LAN HTTP available
  only through an explicit insecure flag.
- Trusted-proxy assertion validation and no client-controlled identity headers.
- SameSite cookies, CSRF tokens for browser mutations, and origin checks.
- Content Security Policy, output escaping, and no inline untrusted HTML.
- Request-body size limits and strict JSON schemas.
- Per-identity and per-token rate limits.
- Login and mutation audit logs with redaction.
- Revocation of sessions and API tokens without restarting the server.
- Generic 404 responses for hidden projects and tasks.
- No CORS unless a separately reviewed integration needs it.
- No route-vault, metadata, internal-comment, or session fields in public JSON.
- Dependency pinning and automated security checks.
- graceful handling of concurrent claims through the authority’s guarded
  update path.

## Implementation Tasks

### Task 1. Define visibility and read models

Files:

- `scripts/agentops_web.py`
- `scripts/tests/web_read_cases.py`
- `scripts/tests/project_cases.py`

Work:

- Normalize project web settings and task/comment visibility.
- Build read models with strict field allowlists.
- Implement project scope and collaborator assignment filters.
- Add title and comment search over visible data.

Verification:

```sh
python3 scripts/tests/web_read_cases.py
python3 scripts/tests/project_cases.py
```

Expected: hidden projects, tasks, comments, metadata, and route fields cannot
appear in browser or API output.

### Task 2. Add collaborator identity and token state

Files:

- `scripts/agentops_web_auth.py`
- `scripts/agentops_route_vault.py`
- `scripts/tests/web_auth_cases.py`
- `scripts/tests/route_vault_cases.py`

Work:

- Add collaborator memberships, roles, projects, sessions, and hashed tokens.
- Require explicit invitation and support immediate revocation.
- Verify trusted proxy identity headers only from configured addresses.
- Add loopback-only development authentication.
- Define read and comment token scopes now.
- Reserve propose, claim, result, and work scopes for later phases.

Verification:

```sh
python3 scripts/tests/web_auth_cases.py
python3 scripts/tests/route_vault_cases.py
```

Expected: unauth requests fail, raw tokens never persist or appear in output,
and revoked users lose access without restarting.

### Task 3. Implement the read-only Web UI and API

Files:

- `scripts/agentops_web_server.py`
- `scripts/tests/web_http_cases.py`
- `scripts/tests/public_release_audit.sh`

Work:

- Serve project picker, “My work”, search, activity, and stable task pages.
- Implement the read-only `/api/v1` endpoints, pagination, cursors, links,
  ETags, OpenAPI output, and health response.
- Add HTML escaping, CSP, request limits, and generic hidden-resource errors.
- Keep external mutations disabled.

Verification:

```sh
python3 scripts/tests/web_http_cases.py
```

Expected: an invited viewer can find work by title and click a task without
typing an ID. A read-only agent token can discover the same work and follow the
same task links. Cross-project requests return no hidden data.

### Task 4. Add external comments

Files:

- `scripts/agentops_web.py`
- `scripts/agentops_web_server.py`
- `scripts/tests/web_write_cases.py`

Work:

- Add external comments through both the Web UI and `/api/v1`.
- Keep the initial agent token limited to read and comment.
- Record actor, request, and visibility audit fields.
- Implement the corresponding `/api/v1` mutations with idempotency keys.
- Enforce CSRF for cookies, bearer-token scopes, rate limits, body limits, and
  role checks.

Verification:

```sh
python3 scripts/tests/web_write_cases.py
```

Expected: an agent with one read/comment token can find and read visible work,
then post a comment without HTML or a browser session. Viewers cannot mutate,
and internal comments remain hidden.

### Task 5. Add delegated external work

Files:

- `scripts/agentops_web.py`
- `scripts/agentops_web_server.py`
- `scripts/tests/web_work_cases.py`

Work:

- Allow workers to claim only first-level subtasks explicitly marked external
  and assigned to them.
- Accept structured `handoff result` evidence.
- Expose claim and result actions through both the Web UI and `/api/v1`.
- Reject claim of human main, closed, blocked, internal, or cross-project work.
- Leave closure to the coordinator or human.

Verification:

```sh
python3 scripts/tests/web_work_cases.py
```

Expected: an external worker can complete an approved subtask without gaining
coordinator or closure authority.

### Task 6. Add later work scopes

Files:

- `scripts/agentops_web_server.py`
- `scripts/agentops_web_auth.py`
- `scripts/tests/web_agent_cases.py`
- `skills/agent-ops/SKILL.md`

Work:

- Add propose, claim, result, and work scopes after read and comment are stable.
- Finish conditional writes, idempotency replay, cursor activity, and stable
  machine-readable errors.
- Return stable task URLs, links, ETags, and allowed actions.
- Document the later proposal, claim, and result workflow for agents.
- Rate-limit and revoke read and work tokens independently.

Verification:

```sh
python3 scripts/tests/web_agent_cases.py
```

Expected: an external agent can discover its work and submit evidence without
SSH or access to another project.

### API ergonomics check

Before implementation closes the API phase, run one external-style agent
fixture that receives only the base URL, project slug, and one `read,comment`
token. It must discover “My work”, find a task by title, follow the stable link,
read the task, and post a comment without receiving a task ID from a human.

### Task 7. Deployment and operations

Files:

- `deploy/web/`
- `deploy/install.sh`
- `scripts/tests/web_deploy_cases.sh`
- `config/agentops-web.example.json`
- `.gitignore`

Work:

- Add authority-only service templates for loopback and explicit LAN binding.
- Add integration notes for the existing LAN forwarding layer.
- Add service templates, health checks, log rotation, and kill switch.
- Verify secrets and generated config stay outside Git.

Verification:

```sh
bash scripts/tests/web_deploy_cases.sh
```

Expected: deployment runs on the authority only, fails closed without identity
and visibility configuration, and passes a smoke test from another LAN client.

### Task 8. Documentation and staged release

Files:

- `README.md`
- `README.zh-CN.md`
- `INSTALL.md`
- `FIRST_RUN.md`
- `ROADMAP.md`
- `CHANGELOG.md`
- `skills/agent-ops/SKILL.md`
- `skills/agent-dispatch/SKILL.md`

Work:

- Document invitation, collaborator onboarding, task links, and revocation.
- Explain that task numbers are internal stable IDs, while people use titles
  and links.
- Release read-only access before enabling mutations.
- Publish a security and operations checklist.

Verification:

```sh
bash scripts/tests/skill_protocol_cases.sh
bash scripts/tests/install_layout_cases.sh
bash scripts/tests/run_all.sh
```

Expected: external documentation matches the shipped capability and does not
promise anonymous or unrestricted access.

## Acceptance Tests

- An invited collaborator reaches “My work” in three interactions after login.
- An agent given only a base URL, project slug, and read/comment token reaches
  “My work”.
- An agent can find, read, and comment on task content without receiving HTML,
  a browser cookie, or a task ID from a human.
- The `/api/v1` surface returns JSON errors instead of redirecting to the HTML
  login page.
- A second LAN machine reaches both HTML and API through the forwarded port.
- The service is not reachable through a public address.
- A task can be found by title, status, label, owner, and recent activity.
- Every task page has a stable shareable URL using the configured LAN or
  forwarder scheme.
- Every API task includes stable Web and API links plus allowed next actions.
- Notification and comment links open the intended task and comment.
- Collaborators never need to type a bare task ID.
- Hidden projects, tasks, internal comments, metadata, and route fields do not
  appear in HTML, JSON, logs, errors, or browser source.
- Viewers cannot mutate.
- Contributors cannot claim or close.
- Workers can claim and submit only assigned external-claimable subtasks.
- External roles cannot dispatch, inherit, register projects, or close human
  main tasks.
- Revocation takes effect on the next request.
- Rate limits and request size limits fail closed.
- Cookies use `Secure` when the forwarder provides HTTPS and the startup warning
  remains visible for explicit plain-LAN HTTP.
- Claim races resolve through one authoritative winner.
- Pagination cursors are stable and activity polling does not duplicate writes.
- Idempotent retries cannot create duplicate comments, proposals, claims, or
  results.
- Conditional writes reject stale task revisions with a stable error code.
- OpenAPI, Web UI, and API tests agree on visibility and role capabilities.
- The authority remains usable through `ao` when the web service is stopped.

## Rollout

1. Run the gateway on loopback on the authority and reach it through the
   existing LAN forwarder.
2. Enable web access for one project with viewer-only access.
3. Issue a read-only token internally and verify the agent bootstrap through
   “My work”, search, stable links, and OpenAPI.
4. Invite one external developer and verify human task discovery by title and
   links.
5. Add `comment` to the agent token scope and verify API comments through the
   normal task audit.
6. Enable delegated claim and result actions through both surfaces.
7. Issue a work-scoped token only after the browser workflow and read API are
   stable.

Each stage has an independent feature flag and rollback.

## Rollback

- Set project `web_access` to `disabled`.
- Revoke collaborator sessions and agent tokens.
- Stop the web service or disable the LAN forwarding rule.
- Keep task comments and metadata in beads for audit.
- Revert the web service commit to remove the endpoint.

No rollback operation deletes or rewrites task history.

## Change Summary

| Area | Expected change |
| --- | --- |
| Web gateway | Add roughly 900 to 1,500 lines |
| Auth and route-vault state | Add roughly 300 to 600 lines |
| Tests | Add roughly 800 to 1,400 lines |
| Deployment templates | Add roughly 200 to 500 lines |
| Skills and public docs | Add roughly 150 to 300 lines |
| Existing behavior | No task lifecycle behavior changes when web access is disabled |

## Required Human Decisions

1. Choose the authority LAN bind address and port expected by the existing
   forwarder.
2. Confirm whether the existing forwarding layer terminates TLS.
3. Choose the first project and first collaborator.
4. Approve viewer-only as the first release. Recommended default is yes.
5. Choose whether hidden tasks require explicit `external_visible: true` for
   every task. Recommended default is yes.

The first external agent token includes `read` and `comment` in one credential.
This is a recorded product decision from 2026-12-09.

Implementation starts only after these choices are recorded as a new execution
subtask.
