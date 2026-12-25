# Claude Executor Profiles

> **Historical plan (not the current command surface).**
> `ao executor create` and `ao executor doctor` described below are **not**
> implemented in the current CLI. Current implemented commands are
> `ao executor exec <role> [--machine <host>] [--target-dir <path>] [--session <id>] [--client claude|agy] [--model <name>] [--] [client args...]`
> and `ao executor rm|delete <role> [--machine <host>]`.

## Goal and background

Agent Ops needs a coordinator-friendly way to launch a narrow Claude Code
executor with only the skills, plugins, MCP servers, and tool permissions that
one task requires. The executor profile is local machine state: it discovers
resources already installed by the user, validates a curated preset against
that inventory, writes an isolated Claude configuration, and launches Claude
without inheriting unrelated project or user customizations.

The MVP provides:

- `ao executor inventory refresh`
- `ao executor inventory show`
- `ao executor presets list`
- `ao executor create <name> --preset <preset>`
- `ao executor doctor <name>`
- `ao executor exec <name> [--] [claude args...]`

Non-goals:

- No package installation from presets.
- No cloud service, daemon, database, or runtime dependency.
- No automatic permission bypass, workspace trust, plugin hook approval, or
  credential copying.
- No editing `TASKS.md`, beads data, user configuration, or unrelated project
  state.
- No guarantee that a preset is usable when its referenced resources are
  missing from the local inventory; creation fails closed instead.

## Technical stack

- POSIX `sh` wrapper in `scripts/agentops_bd.sh`
- Python 3 standard library only
- JSON manifests and Claude Code CLI configuration
- Offline shell/Python tests with fake `npx` and `claude` executables

## Environment overrides

The implementation uses these testable overrides:

- `AGENTOPS_EXECUTOR_HOME`: executor state root; default
  `~/.local/share/agent-ops/executor`
- `AGENTOPS_EXECUTOR_INVENTORY`: inventory file override
- `AGENTOPS_EXECUTOR_PROFILES_DIR`: profiles directory override
- `AGENTOPS_EXECUTOR_PRESETS`: preset file override
- `AGENTOPS_NPX_BIN`: `npx` executable; default `npx`
- `AGENTOPS_CLAUDE_BIN`: `claude` executable; default `claude`
- `AGENTOPS_EXECUTOR_WORKDIR`: neutral launch directory override

## Tasks

### Task 1: Route the executor command

Files:

- `scripts/agentops_bd.sh`

Changes:

- Add `executor` to command help.
- Route `executor` locally without requiring `AGENTOPS_ACTOR` and without
  sending it through the authority SSH path.
- Preserve all existing command routing and help text.

Verification:

```sh
sh -n scripts/agentops_bd.sh
python3 scripts/tests/executor_cases.py
```

Expected: wrapper syntax passes and executor subcommands reach the Python CLI
without an actor.

### Task 2: Add inventory discovery

Files:

- `scripts/agentops_executor.py`

Changes:

- Discover skills with
  `npx --yes skills ls -g -a claude-code --json`.
- Discover plugins with `claude plugin list --json`.
- Discover MCP names with `claude mcp list`, then read selected server details
  with `claude mcp get <name>`.
- Normalize all resources into a versioned inventory with a refresh timestamp.
- Reject malformed skills output; record plugin/MCP discovery failures as
  warnings when those sources are unavailable.
- Write inventory atomically with mode `0600`.

Verification:

```sh
python3 -m compileall -q scripts/agentops_executor.py
python3 scripts/tests/executor_cases.py
```

Expected: fake binaries produce a complete inventory, invocation arguments are
asserted, and refresh failures do not write a partial inventory.

### Task 3: Add curated presets and fail-closed validation

Files:

- `config/executor-presets.json`
- `scripts/agentops_executor.py`

Changes:

- Add `front-debug` using the `ego-browser` skill.
- Add `backend-dev` using the Agent Ops worker skill.
- Define explicit skill, plugin, MCP server, allow-tool, and deny-tool fields.
- Validate every preset reference against the inventory before creating a
  profile. Missing or disabled resources return nonzero and leave no profile.

Verification:

```sh
python3 scripts/tests/executor_cases.py
```

Expected: valid presets create profiles; missing presets, skills, plugins, and
MCP servers fail closed.

### Task 4: Materialize isolated profiles

Files:

- `scripts/agentops_executor.py`

Changes:

- Write `manifest.json`, `mcp.json`, `claude-config/settings.json`,
  `claude-config/skills/`, and a neutral `workspace/` under the profile.
- Symlink only selected skill directories by default.
- Write only selected MCP servers to `mcp.json`.
- Write explicit allow and deny tool lists in Claude settings.
- Record selected plugin directories without copying or inheriting unrelated
  plugins or hooks.

Verification:

```sh
python3 scripts/tests/executor_cases.py
```

Expected: profile layout contains selected resources only, file modes protect
local configuration, and unrelated inventory resources are absent.

### Task 5: Add doctor and isolated launch

Files:

- `scripts/agentops_executor.py`

Changes:

- Doctor checks profile, manifest, selected skill targets, MCP config, plugin
  paths, tool rules, and Claude availability.
- `exec` validates the profile, sets `CLAUDE_CONFIG_DIR`, launches from a
  neutral workspace, passes `--mcp-config`, `--strict-mcp-config`,
  `--setting-sources user`, `--settings`, and selected `--plugin-dir` entries.
- Add `--target-dir` as an explicit `--add-dir` option without changing the
  launch cwd.
- Never add trust, permission bypass, or project/local setting-source flags.
- Allow a preset to select `default-settings` auth. At launch, read only an
  allowlist of provider variables from the user's current Claude settings and
  inject them into the child environment; never copy or display them.

Verification:

```sh
python3 scripts/tests/executor_cases.py
```

Expected: fake Claude captures the exact config path, environment, working
directory, target directory, and forwarded arguments; doctor detects broken
profile resources.

### Task 6: Integrate and verify

Files:

- `scripts/tests/run_all.sh`

Changes:

- Add the focused executor suite to the standard offline regression run.

Verification:

```sh
python3 scripts/tests/executor_cases.py
bash scripts/tests/run_all.sh
git diff --check
sh -n deploy/install.sh
bash -n scripts/tests/*.sh
python3 -m compileall -q scripts
```

Expected: every command returns `rc=0` except any pre-existing release audit
failure caused by immutable commit metadata, which must be reported with exact
evidence rather than hidden.

## Change summary

| Area | New | Deleted | Modified |
| --- | ---: | ---: | ---: |
| Plan | 1 | 0 | 0 |
| Executor implementation | 1 | 0 | 0 |
| Presets | 1 | 0 | 0 |
| Wrapper | 0 | 0 | 1 |
| Package manifest | 0 | 0 | 1 |
| Tests | 1 | 0 | 1 |

## Rollback

Each task is a separate logical change. Revert the implementation commit to
remove the executor command group and presets. Generated profiles and inventory
remain under the user's local data directory and are never committed.
