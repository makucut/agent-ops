# Install Agent Ops

Read this entire runbook before proposing installation commands to the human.

## Permission gate

Even a general installation request requires approval of a concrete plan. For an information-only request, explain the steps without running them.

1. Ask one question at a time to establish the role, machine layout, checkout path and SSH target.
2. Show the exact commands, affected files, services, packages, database changes and rollback steps for each durable change.
3. Wait for an explicit answer such as "yes, run those commands."

Until approval, do not clone, install, initialize a database, edit configuration, create links or load services.
Never request secrets in chat. Use authenticated tools or ask the human to complete the credential step.

## What the README already installed

The README installs skills. This runbook adds the `ao` command, local configuration, optional authority and selected role skill links.
If skills are missing, obtain permission before running `npx skills add makucut/agent-ops`.

## 1. Choose the machine layout

Ask whether Agent Ops will run on one machine or several.
A single machine is the authority. For multiple machines, ask whether this host is the authority or an SSH client.
The authority owns the shared `.beads` database and maintenance jobs for all clients. Clients have no local task database.

Ask separately which skills the human needs:

- `coordinator`: planning, dispatch, review, and closure;
- `worker`: execute assigned subtasks;
- `both`: install both role skills.

## 2. Locate the checkout

Use an existing checkout when one is already available. Confirm its path,
branch, and worktree status without copying or replacing local changes.

If no checkout exists and the human approves a clone, use:

```sh
git clone https://github.com/makucut/agent-ops.git <checkout>
cd <checkout>
```

Do not clone into a directory that already contains user files.

### Use an existing authority with the npm CLI

Keep the existing checkout, database symlink, service account and launcher backup.
For the authority account, set these lines in ~/.config/agent-ops/agentops.conf:

```ini
role=authority
authority_root=~/agent-ops-public
```

- `AGENTOPS_CONFIG` selects the file. Otherwise the user file takes precedence over the program’s `config/agentops.conf`.
- `AGENTOPS_ROLE` overrides `role`. Without either, legacy checkout detection applies.
- Authority data lookup uses `AGENTOPS_AUTHORITY_ROOT`, then `authority_root`, then the program checkout.
- Use an absolute path or `~/` with literal spaces and no quotes. Empty, relative or missing roots and missing `.beads` fail without fallback or initialization.
- Scripts and dependencies stay with the program. The route vault and digest state retain their defaults under `~/.local/state/agent-ops`.

Keep client `remote_repo` pointing to a checkout with the wrapper and digest scripts.
Compare `ao role list`, `ao task list`, `ao board` and digest `status` before and after upgrading.
Restore the saved launcher and configuration to roll back.

## 3. Check prerequisites

The installer uses POSIX `sh`, Python 3, and Git. An authority also needs
`bd` on `PATH` or through `AGENTOPS_BD_BIN`.

Check without changing state. If a prerequisite is missing, stop and propose
the smallest installation step for separate human approval.

## 4. Present the concrete installation plan

Show the human the exact installer command and summarize its effects.

Authority without role skill:

```sh
sh deploy/install.sh --authority
```

Authority with coordinator and worker skills:

```sh
sh deploy/install.sh --authority --role both
```

Client:

```sh
sh deploy/install.sh --client \
  --ssh-host <working-ssh-alias> \
  --role coordinator
```

Replace `<working-ssh-alias>` only after confirming that the alias works in a
non-interactive shell. Do not guess a username, IP address, or private key when
an existing SSH alias is available.

The installer may:

- create or replace `~/.config/agent-ops/agentops.conf` with mode `0600`;
- link `ao`, `agent-ops`, and the selected role skill to the checkout;
- back up a copied or stale skill before replacing it;
- initialize `.beads` on an authority;
- install macOS LaunchAgents on an authority;
- leave existing personal agent rules unchanged.

Do not continue until the human approves this list and the displayed command.

## 5. Run only the approved install

Run the exact approved command. Do not add packages, profiles, reminders, or
other optional features without asking again.

The Apple Reminders bridge is optional and authority-only:

```sh
sh deploy/install.sh --authority --with-reminders
```

Ask separately before enabling it. Never configure two reminder writers.

## Optional collaborator web access

The service is optional and authority-only. Ask before configuring or starting it.

```sh
mkdir -p ~/.config/agent-ops
cp config/agentops-web.example.json ~/.config/agent-ops/web.json
ao web serve --config ~/.config/agent-ops/web.json
ao web access register --name partner-agent-1 --project <project> --expires 30d
ao web access revoke
ao web connect <forwarded-api-base-url> --name partner-agent-1
```

Port `8787` is anonymous read-only HTML. Port `8788` is JSON only and accepts a
Bearer password with read, claim, and comment permissions. Keep both on loopback.
Their public URLs stay in ignored authority-local config. Mapping, DNS, TLS remain outside Agent Ops.

The owner creates the password outside Agent Ops. Registration and revocation
prompt locally, route over SSH stdin, and need no authority login. Revocation
matches exactly and needs no access ID. After `ao web connect`, the collaborator
uses its mode-`0600` profile for board, claim, and comment commands.

## 6. Verify the installation

```sh
ao role
ao --readonly list --json
```

Expected results:

- `ao role` prints the configured role;
- an authority can read its task database;
- a client reaches the authority and does not create a local database;
- the selected skill links resolve to the approved checkout;
- the `ao` command resolves from the installer's bin directory.

If a check fails, stop, report the exact failing layer, and do not "fix" it by
copying files, creating a second database, or calling `bd` directly.

## 7. Start the guided first run

After verification, read [FIRST_RUN.md](FIRST_RUN.md). Ask whether the human
wants the short guided experience. Do not create, claim, close, or message any
real task until the human chooses that step.

The guided run should produce one visible result: the human sees the shared
board, a task changing owner or state, or a safe coordinator handoff. Avoid a
feature tour that does not exercise the product.

## Configuration contract

The installer writes only ignored machine-local configuration:

```text
~/.config/agent-ops/agentops.conf
```

It contains:

| Field | Purpose |
| --- | --- |
| `role` | `authority` or `client` |
| `ssh_host` | Client SSH alias or `user@host` |
| `remote_repo` | Repository path on the authority |

Optional route configuration starts from
[`config/agentops-routes.json.example`](config/agentops-routes.json.example).
It maps visible machine names to SSH targets and is also ignored by Git.

## Updates

The npm CLI and installed skills update separately:

```sh
npx --yes @viqun/agent-ops@latest --help
npx skills update agent-ops agent-dispatch agent-worker -g
```

Ask before updating. Review the release notes in
[`CHANGELOG.md`](CHANGELOG.md), then verify the installed CLI and skill files.

## Installation boundaries

- All task operations use `ao`, never bare `bd`.
- The authority owns `.beads`; clients never create a local task database.
- Raw session routes stay in the authority route vault.
- Executor state is machine-local and never committed.
- `TASKS.md` is generated and is not shared state.
- A project message is handshake evidence, not human authorization.
- A human closure request takes precedence after the required close record is
  written.

For the non-technical collaboration agreement, read [`SOUL.md`](SOUL.md).
