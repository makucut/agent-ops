# External Collaborator Web Access

## Goal

Give invited LAN collaborators a secure browser and API path into selected
Agent Ops projects without SSH and without requiring them to remember task IDs.

The core product problem is task discoverability. External developers should
open a project workspace, see work assigned to them, search by title and
context, follow recent activity, and share stable links. The task ID remains the
canonical identifier behind each URL, while human collaboration uses names,
cards, filters, and clickable links.

The authority runs two separate listeners. Port 8787 is a GET-only, read-only
Web surface for explicitly published data. Port 8788 is the
authenticated writable surface. Human sessions and agent Bearer tokens use port
8788. An external agent receives a base URL and one scoped token, then discovers
projects and work, reads tasks, and posts comments without using the Web UI, a
browser session, or a task ID supplied by a human.

## Recommended Direction

Add a web gateway that runs on the authority host with two independently bound
applications. The read-only application cannot import or call mutation code.
The writable application requires a human session or agent Bearer token and can
use the typed comment service. Both applications share read models, project
memberships, and visibility rules.

The chosen deployment shape is:

```text
External browser or agent
        |
public fixed IP
        |
forwarder owns the public ports
        |
        +-- TCP 80  -> authority:8787 read-only
        |
        +-- TCP 443 -> authority:8788 authenticated write
        |
Agent Ops authorization and visibility filters
        |
existing ao service layer and beads authority
```

The application never binds directly to the public fixed IP. The forwarder is
the only public edge. A single external TCP port cannot forward directly to two
different internal ports. The services can share one public fixed IP only when
the forwarder exposes separate external ports.

Recommended route map on the public edge:

| Public endpoint | Authority target | Capability |
| --- | --- | --- |
| `http://<fixed-ip>/` | `8787` | public read-only HTML |
| `https://<host>/collab/*` | `8788` | authenticated human writes |
| `https://<host>/api/v1/*` | `8788` | authenticated agent reads and comments |

The external write routes cannot remain on plain HTTP port 80. Port 80 may serve
the public read-only surface and redirect `/collab` and `/api` to HTTPS on port
443 when both paths use one domain. If only one public TCP port is available,
the public writable surface must be blocked. If no domain or trusted certificate
is available, the writable surface must stay on an encrypted private network.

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
- No direct public application listener.
- No anonymous mutation access.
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

## Authority Listener and Public Transport

| Listener | Default bind | Allowed methods | Authentication |
| --- | --- | --- | --- |
| read-only | `127.0.0.1:8787` | `GET`, `HEAD` | none, published data only |
| writable | `127.0.0.1:8788` | authenticated `GET`, `HEAD`, `POST` | human session or agent Bearer token |

The forwarder reaches both loopback ports when it runs on the authority or
through a private network path. Explicit LAN binds are supported for deployments
where the forwarder needs them. `0.0.0.0` remains an explicit operator choice.

Transport rules:

- Public read-only HTTP on port 80 is allowed only over explicitly published,
  non-sensitive data.
- Public write requests require HTTPS on port 443 with a matching hostname and
  trusted certificate.
- The forwarder redirects public HTTP write paths to HTTPS.
- If trusted HTTPS is unavailable, port 8788 remains private and external
  collaborators use an encrypted network path such as a VPN.
- The writable listener rejects startup when a public base URL uses plain HTTP
  and no trusted private transport is configured.

## Identity Model

The read-only listener accepts no collaborator credentials and exposes only
published fields. People authenticate to the writable `/collab` interface
through a one-time invite link that creates a signed session cookie. The invite
has an expiry, project scope, role, and single-use state. An optional
`trusted_proxy_identity` mode may consume an authenticated identity header, but
only from a configured forwarder address.

Agents authenticate to port 8788 `/api/v1` with a Bearer token and never need a
browser cookie. Human sessions and agent tokens both map to the same
collaborator record.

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

## Two Authority Listeners Behind One Public Edge

The authority hosts two distinct applications:

| Authority listener | Public purpose | Authentication | Response |
| --- | --- | --- | --- |
| `8787` | read-only project browser | none, published data only | HTML only |
| `8788` | collaboration UI and agent API | invite session or Bearer token | HTML and JSON by route |

The public forwarder maps one fixed-IP port to these two backends by path:

| Public path | Authority listener | Capability |
| --- | --- | --- |
| port `80`, `/` and `/p/...` | `8787` | public read-only workspace |
| port `443`, `/collab/...` | `8788` | authenticated human comments |
| port `443`, `/api/v1/...` | `8788` | authenticated agent reads and comments |

The read-only application exposes only GET and HEAD behavior. A POST to any
`8787` route returns `405` and cannot reach mutation code. The writable
application handles authenticated reads and comments.

Initial public browser routes:

```text
/                                  public project picker
/p/<project>                       public project workspace
/p/<project>/search                public title and status search
/p/<project>/tasks/<task-id>       public stable task page
/collab/me                         authenticated collaborator home
/collab/p/<project>                authenticated “My work”
/collab/p/<project>/proposals      authenticated proposal inbox
```

Initial authenticated JSON API on port 8788:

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
ao web serve \
  --read-listen 127.0.0.1:8787 \
  --write-listen 127.0.0.1:8788 \
  --public-url http://<fixed-ip> \
  --secure-url https://<hostname>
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
- Distinct read-only and writable ASGI applications with separate route tables.
- GET and HEAD only on port 8787, with no write-service imports.
- No public plain-HTTP writable listener.
- Forwarder route tests for `/`, `/p/*`, `/collab/*`, and `/api/v1/*`.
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

### Task 3. Implement the public read-only Web application

Files:

- `scripts/agentops_web_read.py`
- `scripts/agentops_web_server.py`
- `scripts/tests/web_http_cases.py`
- `scripts/tests/public_release_audit.sh`

Work:

- Serve the public project picker, project workspace, search, activity, and
  stable task pages on port 8787.
- Expose GET and HEAD only and keep mutation modules out of this application.
- Add HTML escaping, CSP, request limits, and generic hidden-resource errors.
- Wire the read listener and write listener startup through
  `agentops_web_server.py`.

Verification:

```sh
python3 scripts/tests/web_http_cases.py
```

Expected: a public visitor can find published work by title and click a task
without typing an ID. Cross-project requests return no hidden data. Every POST
to port 8787 fails before mutation code.

### Task 4. Add external comments

Files:

- `scripts/agentops_web.py`
- `scripts/agentops_web_write.py`
- `scripts/agentops_web_server.py`
- `scripts/tests/web_write_cases.py`
- `scripts/tests/web_api_cases.py`

Work:

- Add authenticated `/collab` reads and comments through the writable Web
  application.
- Add authenticated `/api/v1` project discovery, work search, task reads, and
  pagination with one `read,comment` Bearer token.
- Add `POST /api/v1/.../comments`.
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

- Add authority-only service templates for the 8787 read listener and 8788
  write listener.
- Add forwarder examples for public port 80 to read port 8787 and public port
  443 to write port 8788.
- Add an HTTP-to-HTTPS redirect for public write routes.
- Add loopback and explicit LAN binding examples.
- Add service templates, health checks, log rotation, and kill switch.
- Verify secrets and generated config stay outside Git.

Verification:

```sh
bash scripts/tests/web_deploy_cases.sh
```

Expected: deployment runs on the authority only, fails closed without identity
and visibility configuration, rejects public plain-HTTP writes, and passes a
smoke test from another network client.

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
- Port 8787 serves GET and HEAD only. Every write method returns `405`.
- Port 8788 rejects missing or invalid sessions and tokens before mutation code.
- External `fixed-ip:80` routes `/` and `/p/*` to port 8787.
- Public `/collab/*` and `/api/v1/*` use HTTPS on port 443, or remain
  unreachable when trusted HTTPS is not configured.
- The authority ports are not directly reachable through the public fixed IP.
- An external client reaches the intended paths through the public forwarder.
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

1. Run both listeners on authority loopback.
2. Publish only the port 8787 read-only routes through public port 80.
3. Verify public task discovery and verify every write method is unavailable on
   the read-only path.
4. Add the HTTPS port 443 route to the 8788 writable application.
5. Verify HTTP write paths redirect or fail closed.
6. Issue one `read,comment` token and verify API discovery, reads, and comments.
7. Invite one human collaborator and verify `/collab` task discovery and
   comments.
8. Add delegated claim and result actions through the writable surface.

Each stage has an independent feature flag and rollback.

## Rollback

- Set project `web_access` to `disabled`.
- Revoke collaborator sessions and agent tokens.
- Disable the public write route first.
- Stop the writable listener.
- Disable the public read route and read listener when needed.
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

1. Confirm that the forwarder can expose public read port 80 and public write
   port 443. A single public TCP port cannot map safely to both 8787 and 8788.
2. Choose the internal authority bind addresses for listeners 8787 and 8788.
3. Choose the HTTPS hostname and certificate for the writable paths, or confirm
   that port 8788 stays on an encrypted private network.
4. Choose the first project and first collaborator.
5. Choose whether hidden tasks require explicit `external_visible: true` for
   every task. Recommended default is yes.

The first external agent token includes `read` and `comment` in one credential.
This is a recorded product decision from 2026-12-09.

The public port 8787 read-only surface is anonymous but can expose only
explicitly published data. This is the requested read-only Web behavior. Port
8788 always requires authentication.

Implementation starts only after these choices are recorded as a new execution
subtask.
