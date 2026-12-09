# Project Registry Phase 0

## Goal and background

Agent Ops needs a project registry anchored to an existing human `main` task.
The registry gives coordinators a stable project ID, root, status, and task
route without adding a second coordination database.

This phase provides:

- `ao project register <project> --root <path> --main <main-id>`
- `ao project current`
- `ao project list [--active]`
- `ao project inherit <project> --session <new-session>`

Registration stores project metadata on the human main task. Current-project
discovery uses the longest canonical root match. Project inheritance delegates
to the existing human-main coordinator inheritance implementation.

## Non-goals

- No project messages or pair locks. Those belong to Phase 1.
- No seven-day activity clock or retirement command. Those belong to Phase 2.
- No cross-machine root synchronization beyond passing the client working
  directory through `ao`.
- No replacement of worker or reviewer routes.
- No second database, daemon, or project configuration file.

## Technical stack

- Python 3 standard library
- Existing POSIX `ao` wrapper and SSH authority routing
- Existing human-main metadata and authority route vault
- Offline fake-`bd` and wrapper tests

## Tasks

### Task 1: Implement the project registry

Files:

- `scripts/agentops_project.py`
- `scripts/tests/project_cases.py`
- `scripts/tests/run_all.sh`
- `scripts/tests/public_release_audit.sh`

Changes:

- Validate human main ownership, open status, project ID, and canonical root.
- Reject duplicate project IDs and roots.
- Store `project`, `project_root`, `project_status`, and registration time.
- Resolve current projects by longest root match.
- List project anchors and filter active status.
- Delegate project inheritance to `agentops_inherit.py`.
- Require an audit actor only for register and inherit.

Verification:

```sh
python3 scripts/tests/project_cases.py
```

Expected: registration, duplicate rejection, current-root selection, active
listing, and inheritance delegation pass without touching a real task database.

### Task 2: Route the command through `ao`

Files:

- `scripts/agentops_bd.sh`
- `scripts/tests/cli_cases.sh`

Changes:

- Add the `ao project` help surface.
- Route project commands through the authority in client mode.
- Pass the client working directory without exposing a session.
- Keep `project current` and `project list` actor-free.
- Require an actor for `project register` and `project inherit`.

Verification:

```sh
sh -n scripts/agentops_bd.sh
bash scripts/tests/cli_cases.sh
```

Expected: authority and client routing tests pass, read commands need no actor,
and write commands still do.

### Task 3: Document and verify

Files:

- `skills/agent-ops/SKILL.md`
- `skills/agent-dispatch/SKILL.md`
- `README.md`
- `README.zh-CN.md`
- `ROADMAP.md`

Changes:

- Document project registration, root discovery, listing, and inheritance.
- Clearly separate the Phase 0 registry from message and lifecycle behavior.
- Keep one human main responsible for one project.

Verification:

```sh
bash scripts/tests/skill_protocol_cases.sh
PYTHONDONTWRITEBYTECODE=1 bash scripts/tests/run_all.sh
git diff --check
```

Expected: functional suites pass. The public release audit may retain the
pre-existing `.DS_Store` and historical commit-identity findings; report them
separately.

## Change summary

| Area | Change |
| --- | --- |
| Project CLI | Add register, current, list, and inherit |
| Wrapper | Route project commands and client cwd |
| Metadata | Add project ID, root, status, and registration time |
| Skills | Document coordinator project boundaries |
| Public docs | Document Phase 0 commands and non-goals |
| Tests | Add registry unit and CLI routing coverage |

## Rollback

Revert the implementation commit to remove the command group, project metadata
updates, wrapper route, and focused tests. Existing task metadata remains
readable when the command group is absent.
