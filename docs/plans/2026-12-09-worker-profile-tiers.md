# Claude Worker Profiles and Tiers

## Goal and background

Agent Ops coordinates external Claude Code workers. A coordinator should choose
a capability profile and a reasoning tier, without choosing a provider model.
All profiles must include `agent-ops` and `agent-worker`; role-specific skills
and MCP servers remain minimal.

The first release provides:

- curated profiles for backend development, testing, frontend development,
  frontend browser testing, Penpot design, Open Design prototyping, and
  research;
- a machine-local `low`, `high`, and `max` model map;
- `ao workers check` probes using a minimal `hi` request;
- profile-and-tier dispatch that resolves a healthy model locally;
- cached successful probes for ten minutes.

## Non-goals

- Do not register or dispatch native Codex subagents.
- Do not silently fall back to an unlisted model or a non-Claude client.
- Do not modify failed web MCP endpoints in this change; report them as
  unavailable or warning states.
- Do not bypass Claude permissions, copy credentials, or add a daemon.
- Do not rewrite historical task metadata.

## Technical stack

- Python 3 standard library
- Existing `ao` shell wrapper and Claude executor profile layout
- JSON configuration and offline fake-CLI tests

## Tasks

### Task 1: Add tier configuration contract

Files:

- `scripts/agentops_worker_tiers.py`
- `config/agentops-workers.json.example`

Changes:

- Load a versioned local worker config containing `tiers` and `workers`.
- Validate `low`, `high`, and `max` as ordered model lists.
- Keep the config local; no credentials or provider secrets in the repository.

Verification:

```sh
python3 -m py_compile scripts/agentops_worker_tiers.py
```

Expected: `rc=0`; malformed or missing tier maps fail closed.

### Task 2: Add Claude worker checks

Files:

- `scripts/agentops_workers.py`
- `scripts/tests/dispatch_reply_cases.sh`

Changes:

- Add `ao workers check [--tier low|high|max] [--json]`.
- Probe each mapped model with `claude -p hi`, `--model`, `--effort`,
  `--output-format json`, and a bounded turn/timeout.
- Treat 429, 405, MCP connection failures, and timeout as failures even when
  the process exits zero. Treat `unrecognized_model` as a usable warning only
  when Claude returns a non-empty result; otherwise treat it as a failure.
- Cache successful probes for ten minutes in local state; use a short
  failure backoff and a minimum interval between probes.
- Return success when every requested tier has at least one healthy model.

Verification:

```sh
bash scripts/tests/dispatch_reply_cases.sh
```

Expected: fake Claude probes cover cached success, duplicate suppression,
rate-limit/unrecognized-model classification, and interval behavior.

### Task 3: Resolve profiles and tiers during dispatch

Files:

- `scripts/agentops_workers.py`
- `scripts/tests/dispatch_reply_cases.sh`

Changes:

- Allow `ao dispatch <task> --profile <profile> --tier <tier>`.
- Keep `--worker` as a compatibility path; new profile dispatch requires
  Claude and a tier.
- Resolve one enabled Claude worker entry per profile and select the first
  healthy model from the tier map.
- Record `worker_profile`, `worker_tier`, and `worker_model` without exposing
  raw sessions.

Verification:

```sh
bash scripts/tests/dispatch_reply_cases.sh
```

Expected: dispatch rejects missing tier, unknown profiles, and non-Claude
profile entries; successful dispatch passes the tier to the executor command.

### Task 4: Add tier-aware executor execution

Files:

- `scripts/agentops_executor.py`
- `scripts/tests/executor_cases.py`

Changes:

- Add `ao executor exec <profile> --tier <tier>`.
- Resolve the model and pass `--model` plus `--effort` to Claude.
- Keep direct `--model` forwarding available only as an explicit low-level
  Claude argument; profile dispatch does not use it.
- Preserve existing isolation, auth, tool, skill, and MCP behavior.

Verification:

```sh
python3 scripts/tests/executor_cases.py
```

Expected: fake Claude records the selected model and effort; no tier means no
implicit model change.

### Task 5: Add the curated profiles

Files:

- `config/executor-presets.json`
- `scripts/tests/executor_cases.py`

Changes:

- Add `backend-dev`, `qa`, `frontend-dev`, `frontend-test`,
  `design-penpot`, `prototype-open-design`, and `research`.
- Include `agent-ops` and `agent-worker` in every profile.
- Keep role-specific skills and MCP servers minimal:
  - frontend-test: `ego-browser`;
  - design-penpot: `penpot`;
  - prototype-open-design: `open-design`;
  - research: `xai-search`, `web-search-prime`, `web-reader`.
- Preserve `front-debug` as a compatibility alias for `frontend-test`.

Verification:

```sh
python3 scripts/tests/executor_cases.py
```

Expected: every preset validates against the installed inventory and each
profile contains exactly its selected skills, plugins, and MCP servers.

### Task 6: Document the contract and local setup

Files:

- `README.md`
- `README.zh-CN.md`
- `config/agentops-workers.json.example`

Changes:

- Document profile selection, tier selection, model mapping, health cache, and
  the Claude-only external worker boundary.
- Show the actual local mapping keys without putting machine-local state in Git.
- Explain that failed MCP endpoints are warnings until repaired.

Verification:

```sh
rg -n "profile|tier|workers check|agent-ops" README.md README.zh-CN.md
```

Expected: all commands and boundaries are discoverable from the public docs.

### Task 7: Validate the release

Files:

- `scripts/tests/run_all.sh`

Verification:

```sh
PYTHONDONTWRITEBYTECODE=1 bash scripts/tests/run_all.sh
git diff --check
```

Expected: functional suites pass. The public release audit may retain the
pre-existing historical personal-identity finding; report it separately.

## Change summary

| Area | Change |
| --- | --- |
| Worker config | Add tier map and health state |
| Worker CLI | Add `check` and profile/tier dispatch |
| Executor CLI | Add tier-aware model/effort resolution |
| Profiles | Add role-scoped Claude presets |
| Docs | Document the two-axis profile/tier contract |
| Tests | Add offline probe, dispatch, preset, and executor coverage |
