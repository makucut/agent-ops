# External Collaborator Web Access

## Goal

Give invited external developers a secure browser and API path into selected
Agent Ops projects without SSH and without requiring them to remember task IDs.

The core product problem is task discoverability. External developers should
open a project workspace, see work assigned to them, search by title and
context, follow recent activity, and share stable links. The task ID remains the
canonical identifier behind each URL, while human collaboration uses names,
cards, filters, and clickable links.

The browser workspace and JSON API are co-equal clients. External agents should
bootstrap from the base URL and a scoped token, discover projects and assigned
work, follow stable links, and request the next permitted action without a human
first collecting or translating task IDs.

## Recommended Direction

Add a small authority-local web gateway in front of the existing authority. The
gateway exposes a project workspace and a versioned typed HTTP API, then calls
an internal Agent Ops service layer. Both interfaces use the same collaborator
identity, project memberships, visibility rules, and mutation permissions.

Use this first deployment shape when Cloudflare is available:

```text
External browser or agent
        |
      HTTPS
        |
Cloudflare Access performs identity and optional 2FA
        |
Cloudflare Tunnel reaches the authority without an inbound public port
        |
127.0.0.1:8787 ao web serve
        |
Agent Ops authorization and visibility filters
        |
existing ao service layer and beads authority
```

If the deployment requires a directly opened port, expose HTTPS through Caddy
or another reviewed reverse proxy on port 443. Keep `ao web serve` bound to
loopback unless the operator explicitly opts into a trusted-lab configuration.

Do not expose the beads database, Dolt port, SSH, or an arbitrary command
endpoint to collaborators.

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
8. The JSON API is a first-class collaboration surface for external agents,
   with the same data boundaries as the browser workspace.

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
- Caddy or Cloudflare for TLS termination and trusted identity assertions.

The CLI package stays usable without the web extra. `deploy/install.sh` should
install or validate the optional web dependencies only when the operator
enables web access.

## Primary User Journeys

### Agent bootstrap

An external agent receives a base URL and scoped token through the approved
invitation process. Its first request reads its identity, memberships, active
tokens, and links to the project and “My work” endpoints.

The agent can call “My work” and search without knowing a task ID. Responses
include a canonical ID, title, status, stable Web URL, API URL, ETag, and the
allowed next actions. Mutations use an idempotency key and conditional update
when required.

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

A contributor submits a project proposal or comments on a visible task. The
coordinator sees the same record in `ao` with a Web actor and an external
visibility marker. The coordinator can turn a proposal into a first-level
subtask through the normal task flow.

### Work on an assigned subtask

An external worker opens “My work”, selects an external-claimable subtask, and
records a claim or result through the web gateway. The coordinator reviews and
closes. The collaborator cannot close a human main task.

### Share work with another person or agent

The task page has a copy-link action. A notification or API response can include
the task title, stable HTTPS URL, and API URL. The canonical task ID remains in
the URL and API record.

## Network Options

| Option | Security | Operational cost | Recommendation |
| --- | --- | --- | --- |
| Cloudflare Tunnel plus Access | Strong identity boundary, no inbound app port, central revocation | Requires a domain and Cloudflare configuration | Recommended |
| Caddy or NGINX on 443 with OIDC | Direct port with TLS and identity proxy | Requires certificate, identity-provider, and proxy operations | Alternative |
| VPN or Tailscale plus localhost web | Small internet attack surface | External collaborator needs network setup | Good for a small trusted group |
| Direct unauthenticated HTTP port | Unsafe for task data | Low | Reject |

The application should support any trusted HTTPS proxy. Deployment templates
and documentation should ship for the recommended path first.

## Identity Model

External identity comes from a trusted edge proxy, for example an authenticated
email or subject from Cloudflare Access. The gateway trusts that header only
when the request arrives from a configured loopback or proxy address.

Local collaborator records live in the authority route vault or another
existing `0600` authority state file. Raw external API tokens are shown once,
stored only as hashes, and recorded with creation and revocation timestamps.

Agent tokens include collaborator ID, project scope, role, optional expiry, and
revocation state. Token values never appear in task data, logs, URLs, or API
responses after creation.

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

## Human Web and Agent API Surfaces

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
POST /api/v1/projects/<project>/proposals
POST /api/v1/projects/<project>/tasks/<task-id>/comments
POST /api/v1/projects/<project>/tasks/<task-id>/claim
POST /api/v1/projects/<project>/tasks/<task-id>/result
```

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
ao web collaborator add <identity> --project <project> --role viewer
ao web collaborator list
ao web collaborator revoke <identity>
ao web token create --collaborator <identity> --role viewer --scope read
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

- HTTPS at the edge and loopback-only application binding by default.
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
- Define read, comment, propose, claim, and result token scopes.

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

### Task 4. Add comments and proposals

Files:

- `scripts/agentops_web.py`
- `scripts/agentops_web_server.py`
- `scripts/tests/web_write_cases.py`

Work:

- Add external comments and project proposals.
- Record actor, request, and visibility audit fields.
- Expose pending proposals to coordinators through `ao`.
- Implement the corresponding `/api/v1` mutations with idempotency keys.
- Enforce CSRF for cookies, bearer-token scopes, rate limits, body limits, and
  role checks.

Verification:

```sh
python3 scripts/tests/web_write_cases.py
```

Expected: contributors can discuss visible work, viewers cannot mutate, and
internal comments remain hidden.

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

### Task 6. Complete the authenticated agent API

Files:

- `scripts/agentops_web_server.py`
- `scripts/agentops_web_auth.py`
- `scripts/tests/web_agent_cases.py`
- `skills/agent-ops/SKILL.md`

Work:

- Add mutation-capable scoped bearer tokens after the read-only API is stable.
- Finish conditional writes, idempotency replay, cursor activity, and stable
  machine-readable errors.
- Return stable task URLs, links, ETags, and allowed actions.
- Document a minimal bootstrap, discovery, comment, claim, and result workflow
  for agents.
- Rate-limit and revoke read and work tokens independently.

Verification:

```sh
python3 scripts/tests/web_agent_cases.py
```

Expected: an external agent can discover its work and submit evidence without
SSH or access to another project.

### API ergonomics check

Before implementation closes the API phase, run one external-style agent
fixture that receives only the base URL, project slug, and a read-only token.
It must discover “My work”, find a task by title, follow the stable link, and
identify the permitted next action without receiving a task ID from a human.

### Task 7. Deployment and operations

Files:

- `deploy/web/`
- `deploy/install.sh`
- `scripts/tests/web_deploy_cases.sh`
- `config/agentops-web.example.json`
- `.gitignore`

Work:

- Add the recommended tunnel and identity-proxy template.
- Add the direct HTTPS reverse-proxy alternative.
- Add service templates, health checks, log rotation, and kill switch.
- Verify secrets and generated config stay outside Git.

Verification:

```sh
bash scripts/tests/web_deploy_cases.sh
```

Expected: deployment fails closed without TLS, identity, and visibility
configuration.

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

Expected: public documentation matches the shipped capability and does not
promise anonymous or unrestricted access.

## Acceptance Tests

- An invited collaborator reaches “My work” in three interactions after login.
- An agent given only a base URL, project slug, and token reaches “My work”.
- A task can be found by title, status, label, owner, and recent activity.
- Every task page has a stable shareable HTTPS URL.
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
- Claim races resolve through one authoritative winner.
- Pagination cursors are stable and activity polling does not duplicate writes.
- Idempotent retries cannot create duplicate comments, proposals, claims, or
  results.
- Conditional writes reject stale task revisions with a stable error code.
- OpenAPI, Web UI, and API tests agree on visibility and role capabilities.
- The authority remains usable through `ao` when the web service is stopped.

## Rollout

1. Enable web access for one project with viewer-only access.
2. Issue a read-only token and verify the agent bootstrap through “My work”,
   search, stable links, and OpenAPI.
3. Invite one external developer and verify human task discovery by title and
   links.
4. Enable external comments and proposals through the Web UI and API.
5. Enable delegated claim and result actions through both surfaces.
6. Issue a work-scoped token only after the browser workflow and read API are
   stable.

Each stage has an independent feature flag and rollback.

## Rollback

- Set project `web_access` to `disabled`.
- Revoke collaborator sessions and agent tokens.
- Stop the web service or detach the public proxy.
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

1. Choose the first public edge. Recommended is Cloudflare Tunnel plus Access.
2. Choose the first project and first collaborator.
3. Approve viewer-only as the first release. Recommended default is yes.
4. Approve a read-only API token alongside the first viewer release.
   Mutation-capable work tokens remain in the later delegated-work phase.
5. Choose whether hidden tasks require explicit `external_visible: true` for
   every task. Recommended default is yes.

Implementation starts only after these choices are recorded as a new execution
subtask.
