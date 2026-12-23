# Agent Ops repository conventions

Agent Ops serves one personal workflow and has no external-user policy. Do not
add visibility, approval, permission, or closure gates that the human did not
request. Keep protocol details here and in the published skills, without adding
a second policy layer.

Each role has one current session contact. `ao role declare` registers that
contact and the latest declaration wins. `--role` supplies the work role and
scope for the development QA command. These are personal workflow conventions,
not enterprise identity or approval controls. If a role session is disconnected,
use `ao-dev executor exec <role>` to create a temporary replacement. Do not use
historical handoff records as the daily replacement mechanism.

This repository is the internal development checkout for the Agent Ops
coordination layer. It contains the `ao` client/authority wrapper, board and
handoff tooling, deployment templates, installation tests, and public skill
deliverables. It is not a product application repository.

The authority host owns the beads database. Client checkouts route task
operations through SSH; they do not contain a local task database.

Read `SOUL.md` before planning, delegating, or preparing a coordinator handoff.
It contains the project's non-technical conventions: the human's role, reporting
style, decision boundaries, delegation preference, and explicit non-goals.
Keep `SOUL.md` as the single non-technical agreement; do not copy its contents
into every Markdown file.

## Human task board

The web board is for the human owner. Make every project and task browsable,
including unclassified work and closed history. Never split projects into
public and private lists or require registration, a main task or `web_access`
for display. Project names and labels only organize and filter work.
Show status, owner, worker, brief and discussion in readable pages without
requiring JSON or CLI access. If requested later, protect the whole site
with Basic Auth. Keep secrets out of task records.

## Repository structure

| Path | Purpose |
| --- | --- |
| `scripts/` | `ao` wrapper, board rendering, handoff, close, and maintenance tools |
| `scripts/tests/` | Shell and Python suites for offline behavior checks |
| `skills/agent-ops/` | Published universal base skill |
| `skills/agent-dispatch/` | Published coordinator skill |
| `skills/agent-worker/` | Published worker skill |
| `deploy/` | Installer, host configuration examples, launchd templates, and reminders |
| `config/` | Public configuration examples; local config files are ignored |
| `.beads/` | Authority-only beads database and runtime state |
| `TASKS.md` | Generated read-only board |
| `handoffs/` | Synchronized handoff documents |
| `reports/` | Authority-local operational reports |
| `SOUL.md` | Non-technical project character and collaboration agreement |

For Agent Ops protocol and usage, see the installed skills: `agent-ops` (base),
`agent-dispatch` (coordinator), and `agent-worker` (worker). Those skills are
the external deliverables; this file describes how we develop the repository.

## Development setup

Use POSIX `sh` compatible with macOS and Linux. Python tooling targets the
system `python3`. Keep public files free of personal names, machine-specific
secrets, private addresses, and runtime artifacts.

Run the development checks:

```sh
bash scripts/tests/run_all.sh
git diff --check
sh -n deploy/install.sh
bash -n scripts/tests/*.sh
python3 -m compileall -q scripts
```

For QA of the current checkout, `~/.local/bin/ao-dev` is a local symlink to
`scripts/agentops_bd.sh`. It exercises the development command directly and is
not part of the published package or the normal `ao` command surface. Keep
published guidance and release checks centered on `ao`.

Run a focused change with the matching suite; for skill or installer changes,
also run `scripts/tests/skill_protocol_cases.sh` and
`scripts/tests/install_layout_cases.sh`. Add or update a test when changing
behavior. A documentation change needs a structural test only when it changes a
published skill boundary, required heading, template, or installer contract.

## Deployment development

`deploy/install.sh` is the quick-setup path. It configures authority or client
mode, links the selected skills, and installs the `ao` command. Managed skill
installation uses `npx skills add` from the repository root. Keep the installer
idempotent, safe for an existing copied skill, and testable in a temporary
`HOME`.

Skill deliverables live independently from internal project conventions. A
published skill must be usable without reading this repository's developer
rules. Keep command syntax and behavioral boundaries in the skill files.

## Maintenance rules

- The beads database is the authority. Treat issue comments as handoff and
  audit evidence.
- `TASKS.md` is generated. Do not hand-edit it; change data through `ao`, then
  regenerate the view on the authority.
- Do not commit local configuration, logs, databases, caches, backup archives,
  or generated launchd plists.
- Maintenance recomputes native dependencies only. Never change task status
  or post a comment because a claim or heartbeat is old.
- If protocol and implementation disagree, reproduce the behavior in a test or
  reproduction command before changing either side.
- Public release changes must pass `scripts/tests/public_release_audit.sh`.

## Git discipline

Use `<type>: <description>` with `feat`, `fix`, `refactor`, `docs`, `test`,
`chore`, or `build`. Keep descriptions lowercase, imperative, and without a
trailing period.

One commit is one logical change. Do not mix cleanup with behavior, and do not
bundle unrelated projects. Commit each completed, independently verified unit.
Keep generated runtime state out of commits.

Never push a local client database or overwrite authority state from a client
checkout.

## Agent Ops Task Tracking

Use `ao` for all Agent Ops task operations. The complete command and handoff
protocol lives in the installed `agent-ops` skill. The Beads database is an
internal implementation detail of Agent Ops. Do not call `bd` directly from an
agent session or follow upstream Beads command examples for coordination.

Do not create markdown TODO lists as shared project state. Do not expose raw
session IDs, secrets, credentials, provider keys, handoff codes, or publish
tokens in task metadata, comments, or logs.

- Resolve a bare task ID from the task record and current effective instructions, not from the message source: read the task and latest comments, then claim or continue only when the current role has a clear instruction.

## Makucut team role

The canonical role name is `agent-ops`. This repository is the Agent Ops role. It owns the shared task, route, handoff, notification, and coordination implementation used by Makucut agents. It does not own Makucut product decisions or business runtime behavior.
