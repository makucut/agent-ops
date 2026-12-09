# Install Agent Ops

This file is the canonical installation guide. It is safe for an agent to read
and follow line by line.

## Agent flow

Ask one question at a time:

1. Will this be used on one machine, or across machines?
2. If across machines, is this host the authority or a client?
3. If this is a client, what SSH address reaches the authority?

Do not ask for a username, IP address, or private key when an existing SSH alias
already works. Tailscale, frp, LAN SSH, and ordinary SSH are transport choices,
not different Agent Ops modes.

## Clone

Use any checkout path. These examples use `~/agent-ops`; scripts derive their
own repository root and do not require that exact path.

```sh
git clone <repository-url> ~/agent-ops
cd ~/agent-ops
```

## Authority host

The authority owns the beads database and runs maintenance. Install `bd`
first; the installer checks that it runs, initializes `.beads` when missing,
and verifies the new database with a read-only query:

```sh
sh deploy/install.sh --authority
```

Enable the optional Apple Reminders bridge only on one authority host:

```sh
sh deploy/install.sh --authority --with-reminders
```

The authority initialization uses `bd init --init-if-missing`, skips generated
agent instructions and git hooks, and keeps the `ao-` issue prefix. Installation
fails if the task database cannot be initialized or read. The reminder bridge
is never enabled on a client and must not have two writers.

## Client host

Use an SSH host alias or a `user@host` address that already works in a
non-interactive shell:

```sh
sh deploy/install.sh --client --ssh-host agent-ops-server
```

The client keeps the same Git checkout, but its `config/agentops.conf` says
`role=client` and points at the authority's repository path.

## Configuration

The installer creates:

```text
config/agentops.conf
```

It is deliberately ignored by Git. The public example is
`config/agentops.conf.example`.

Relevant fields:

| Field | Purpose |
| --- | --- |
| `role` | `authority` or `client` |
| `ssh_host` | Client SSH alias or `user@host` |
| `remote_repo` | Repository path on the authority host |

For cross-session notification, create optional machine routes:

```sh
cp config/agentops-routes.json.example config/agentops-routes.json
```

The file is ignored by Git. Set `machine` to this host's display name and map
other display names to SSH aliases. A route may also set the target client
working directory:

```json
{
  "machine": "this-machine",
  "ssh": {
    "another-machine": {
      "host": "agent-ops-client",
      "repo": "~/workspace"
    }
  }
}
```

No route is needed when every session runs on the same machine. The built-in
adapters currently target Codex, OpenCode, Claude Code, and Antigravity.

Environment overrides are available for temporary diagnostics:

```sh
AGENTOPS_CONFIG=/path/to/agentops.conf
AGENTOPS_SSH_HOST=agent-ops-server
AGENTOPS_SSH_REPO='~/agent-ops'
```

## Executor profiles

Agent Ops can create machine-local, role-scoped Claude Code profiles from
resources that are already installed. Inventory and profiles are not synced
between machines.

```sh
ao executor inventory refresh
ao executor presets list
ao executor create front-debug --preset front-debug
ao executor doctor front-debug
ao executor exec front-debug --target-dir /path/to/project -- --print "task"
```

Preset references fail closed. Profiles contain only selected skills, MCP
servers, plugin paths, and explicit tool permissions; `exec` uses an isolated
Claude config directory and neutral workspace. Profile files can contain
machine-local credentials and must never be committed or copied between
machines.

## Updates

For the NPX distribution, update the CLI and Skills separately. Publishing or
fetching a new CLI does not update already installed Skill files:

```sh
npx @viqun/agent-ops@latest --help
npx skills update
```

For a development checkout that the installer links locally, update the
checkout as before:

```sh
git pull --ff-only
```

Do not copy skill files or protocol files between machines. Read
[`SOUL.md`](SOUL.md) before planning or handing off a coordinator session.
Machine-specific values belong only in the ignored `config/agentops.conf` and
`config/agentops-routes.json`; they are not maintained in a second skill or
protocol copy.

## Contract

- Skills live under `skills/`: `agent-ops` is the universal base; `agent-dispatch`
  and `agent-worker` define role boundaries.
- Agents that also have the upstream `beads` skill still route task work
  through `ao`.
- All task commands go through `ao`, which is
  `scripts/agentops_bd.sh`.
- The authority owns `.beads`; clients never create a local task database.
- Executor inventory and profiles are machine-local state; only curated preset
  definitions are shared through Git.
- `TASKS.md` is a generated view, not the source of truth.
- The owner or a human decides closure. Any actor may execute it after writing
  a `handoff close` record with the owner, actual closer, worker, reason,
  evidence, and checker diagnostic. A human closure request must not be
  refused.
- A private record is self-owned work shown on the board. It needs no
  coordinator, external worker, verdict, or automatic close. Its owner writes
  the result and closing evidence and closes it directly.
- A human main task registers one coordinator before dispatching. That
  coordinator owns first-level subtasks; an executor cannot dispatch another
  level under its subtask.
- A standalone task cannot dispatch. A subtask owner cannot create a second
  delegation level.
- External review is optional, and the checker is diagnostic only.
- A message between sessions contains only the task ID.
- Raw session routes live in the authority route vault; task metadata and
  normal `ao show` output expose only opaque route IDs.
- `ao notify` is single-pending per direction and `ao decide` is human-only.
- Closing a task revokes its routes and closes the notification channel.
- An executor reports a completed `handoff result` to the owner. The owner may
  send further instructions until writing `handoff end` with
  `status: the end`; the executor then stops silently without acknowledgement.
- A human message containing only a task ID is not an instruction. Inspect the
  task read-only and ask what the human wants before changing anything.
- Session routing metadata is internal and is not displayed on the board.
- Board rows are grouped by visible owner signature. Private records therefore
  appear under the agent that is doing the work.
