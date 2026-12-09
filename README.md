# Agent Ops

[简体中文](README.zh-CN.md)

Open-source tooling from [Makucut](https://makucut.com), a creative engine for
AI-assisted production.

Agent Ops is a lightweight task board for coordinating work across AI agents,
clients, and machines. It keeps one authoritative [beads](https://github.com/gastownhall/beads)
database on an authority host. Clients use SSH to read and update that same
database, so there is no second task store or copied protocol to drift.

The board is intentionally simple. It answers:

- Which task is moving?
- Is it a human main task, a coordinator-owned subtask, a standalone task, or a
  private record?
- Who owns it?
- Which worker is doing it?
- Is it `todo`, `doing`, `review`, `blocked`, or `closed`?

There is no hourly polling and no automatic dispatch.

Agent Ops also has a small post office. A coordinator can send only a task ID
to another agent session on the same machine or through SSH. The receiving
agent reads the task and decides whether to claim it. Cross-model review is
encouraged for uncertain plans, core business changes, and security work, but
review remains advisory.

## Model

```text
                         Git: one canonical repository
                    ┌────────────────────────────────┐
                    │ AGENTS.md  SOUL.md  scripts/   │
                    └───────────────┬────────────────┘
                                    │
              ┌─────────────────────┴─────────────────────┐
              │                                           │
      authority host                              client host
  .beads database + maintenance                 same files, client role
              │                                           │
              └────────────── SSH through `ao` ───────────┘
```

Both roles use the same checkout and the same `agent-ops` skill. The difference
is local configuration only:

```sh
cp config/agentops.conf.example config/agentops.conf
# edit config/agentops.conf
```

`config/agentops.conf` is ignored by Git. Never commit machine names, usernames,
SSH aliases, tokens, or keys.

## Install

Read [INSTALL.md](INSTALL.md). The intended flow is interactive and small:

1. An agent reads `INSTALL.md`.
2. It asks whether this is a local or cross-machine setup.
3. For a cross-machine setup it asks whether this host is the authority or a
   client.
4. A client only needs the SSH address of the authority.
5. The authority runs the full installation.

The installer links skills and the `ao` command back to the Git checkout. It
does not copy them into another directory. All skills live under `skills/`;
`npx skills add` from the repository root discovers `agent-ops`,
`agent-dispatch`, and `agent-worker`.

For the NPX distribution, the CLI and Skills update separately:

```sh
npx @viqun/agent-ops@latest --help
npx skills update
```

Updating the Skills does not update the CLI. Publish and verify the npm package
before updating installed Skills. Read [`SOUL.md`](SOUL.md) for the project's
non-technical collaboration and reporting agreement.

Release notes and human acceptance checks live in
[`CHANGELOG.md`](CHANGELOG.md). A CLI release is complete only after a clean
NPX invocation, an installed-skills update, and the version-specific checks in
the changelog pass.

The accepted project-coordinator messaging direction is recorded in
[`ROADMAP.md`](ROADMAP.md). It is not part of the 0.3.0 implementation.

## Daily use

```sh
ao board
ao --readonly ready
ao claim <issue-id> --worker gpt-5/codex@agent-ops-server.local \
  --session <client-session-id>
ao private <issue-id> --owner gpt-5/codex@agent-ops-server.local \
  --session <client-session-id>
ao handoff-close <issue-id> --notes "evidence and conclusion"
```

The claim work window is one hour. A completed task gets a `handoff result`; a
paused task gets a `handoff release`. After one hour without either, maintenance
marks the task `blocked` and preserves the assignee. The owner then decides what
to do next.

The owner or a human decides whether a task closes, with or without an external
verdict. Any actor may execute that decision after writing a `handoff close`
record with the owner, actual closer, worker, reason, evidence, and checker
result. Closing does not proceed if that record cannot be written. When there
is no verdict, the owner or human supplies the conclusion and evidence. A human
request to close must not be rejected. Review is optional, and the checker only
reports diagnostics; it is not a closure gate.

When a human sends only a task ID and no intent, inspect it read-only with
`ao --readonly show <id> --json` and read the board, then ask what they want.
A bare task ID is not permission to claim, edit, or close.

Worker and owner signatures use `model/client@machine`, for example
`deepseek-flash/codex@client-a.local`. Human-created tasks use `owner: human`.
For self-owned work, `ao private` records the same signature as owner and
worker. Private tasks are grouped under that signature on the board, need no
coordinator, and are left unchanged by maintenance and daily close.

## Task hierarchy

Keep the responsibility chain visible without turning it into a closure gate:

| Kind | Owner | Meaning |
| --- | --- | --- |
| `main` | `human` | A human outcome delegated to one coordinator |
| `subtask` | Coordinator | Work published by that coordinator for an executor |
| `task` | Ordinary owner | Standalone work |
| `private` | The agent doing the work | A self-owned board record |

A human main task names one registered `coordinator`. The coordinator works on
the human's behalf, reports progress and conclusions back, and may close the
main task. It can finish the work directly or create and own subtasks. Executors
are workers on those subtasks.

There is only one subtask level. A subtask points directly to a human main
task. An executor cannot use its subtask as a parent for more work; it reports
back to the coordinator, who can create another subtask under the main task.
A standalone `task` cannot dispatch. Register the coordinator on a
human-owned `main` task first.

`ao private <issue-id> --owner model/client@machine` atomically claims a task
as a private record. It has no coordinator, no external worker, and no verdict
requirement. The owner writes the result and closing evidence and closes it
when the work is done.

The board shows `Kind` next to the task. An explicit metadata `kind` wins; a
task with `parent` is shown as `subtask`; unclassified tasks are shown as
`task`.

## Project registry and messages

Register an existing human main task as a project anchor:

```sh
ao project register makucut --root /path/to/makucut --main ao-main
ao project current
ao project list [--active]
ao project inherit makucut --session <new-session-id>
```

Registration requires the current registered coordinator actor and unique
project ID and root. `ao project current` selects the longest containing root.
`ao project inherit` delegates to human-main inheritance.

Registered active projects can exchange coordinator handshakes:

```sh
ao message makucut-ui --text "Can we confirm the shared API contract?"
ao message show <message-id>
ao message reply <message-id> --text "Confirmed. We use version two."
```

Messages are signed envelopes with `human-decision: false` and
`authority: none`. A top-level message locks the unordered project pair for one
hour, and a reply clears the lock. The recipient receives only
`ao message show <message-id>`. Messages create no task, approval, result, or
closure state. Project inactivity transitions and retirement remain Phase 2.

## Coordinator handoff

Long coordinator sessions eventually lose useful context. The old coordinator
updates the roadmap, closes completed work, updates the handoff document, leaves
its session reference on the human main task, and stops. The human opens a new
session and gives the new coordinator the handoff document.

The new coordinator reads `SOUL.md` when present, the roadmap, the handoff
document, task details, and the live board, then runs:

```sh
ao handoff-inherit <main-id> --session <new-session-id>
```

The command replaces coordinator routing on the main task and active subtasks.
It does not close the main task or change worker, reviewer, or closed-task
history. The old coordinator does not need to be online.

Public handoff documents include the main task ID, old actor, visible
signature, session fingerprint, and lookup command. Raw session IDs stay in
the authority route vault; issue metadata contains only an opaque route ID.

For a manual three-party session, the coordinator creates a task with its
coordinator route, gives the task ID to the human, and lets the executor claim
it. The two agents use `reply` for rounds and include a short `BRIEF` block for
the human. The protocol is described in the coordinator and worker Skills.

`ao notify` writes a signed Agent Ops notification comment and permits one
pending notification per direction. Repeating it while the recipient has not
replied returns `duplicate_suppressed` without a second adapter call. A human
gate uses `ao wait-human`; only a human actor can record `ao decide`. Closing
the task revokes its authority routes and ends the channel.

## Cross-session work

Choose the smallest collaboration mode that adds real confidence:

- Do small, tightly coupled work in the current session.
- Use a native subagent for parallel internal work. It is not an independent
  review because it shares the parent agent's perspective.
- Use a Claude external worker for another machine, browser or GUI work, design
  comparison, security review, or review of a core change.

External workers are Claude Code sessions. Native Codex subagents are a separate
execution mode and are not registered in the worker catalog. A coordinator
chooses a capability profile and a tier, not a provider model:

```sh
ao create "Fix install layout" \
  --type task \
  --parent ao-main

ao dispatch ao-main.1 \
  --profile frontend-test \
  --tier high

ao notify ao-xxxx --to coordinator
ao notify ao-xxxx --to worker
ao notify ao-xxxx --to reviewer
ao stats
```

The message body is only `ao-xxxx`. The target runs `ao show ao-xxxx`, reads
the latest owner instruction, and acts only when that context is clear; a claim
or status change is the acknowledgement. Delivery failure is reported as
`no-route`, `machine-unreachable`, `client-not-installed`,
`session-not-found`, or `queue-rejected`. Reliability can downrank a node, but
never blocks task closure.

The local worker config maps `low`, `high`, and `max` to ordered model lists.
`ao workers check --tier high` sends a minimal `hi` probe to each mapped model,
caches successful probes for ten minutes, and distinguishes rate limits,
provider errors, unrecognized models, and timeouts. An `unrecognized_model`
warning is usable when Claude still returns a result; it remains visible in
the check output. `--worker` remains a
compatibility path for an already registered launcher; profile dispatch is the
normal coordinator path.

After writing a `handoff result`, the executor reports back by notifying the
owner with that task ID. The owner may add a `handoff instruction` comment and
notify the worker again as many times as useful. To stop, the owner writes a
`handoff end` block with `status: the end` and sends the task ID once. The
worker does not acknowledge, reply, or edit again; it ends silently. The owner
then decides whether to close the task.

`dispatch` sends to an existing or resumable client session held by the
authority route vault. It deliberately does not guess how to start an arbitrary
client process; process creation
semantics differ between Codex, OpenCode, Claude Code, and Antigravity.
Only the registered coordinator actor can dispatch, and `--parent` must name a
fully registered human main task. The new task is always a coordinator-owned
`subtask`. A standalone or human-owned task cannot be converted into a subtask.

The ignored `config/agentops-routes.json` maps display machine names to SSH
aliases. Start from
[`config/agentops-routes.json.example`](config/agentops-routes.json.example).

## Claude profiles

Claude profiles launch a narrow worker for one kind of task, such as backend
implementation, testing, browser QA, Penpot design, or Open Design
prototyping. They are part of `ao`, not a separate skill. Every profile includes
both `agent-ops` and `agent-worker`; role-specific skills and MCP servers stay
minimal. The coordinator selects a profile and tier, not a model.

Refresh the machine-local inventory before creating a profile:

```sh
ao executor inventory refresh
ao executor inventory show
ao executor presets list
```

The inventory includes installed Claude Code skills and plugins plus configured
MCP servers. `show` redacts MCP headers and environment secrets. Profiles are
stored under `~/.local/share/agent-ops/executor/` with private file permissions
and are never committed.
If a selected MCP server needs credentials, they are written only to that
profile's private MCP config.

Create and verify a profile from a preset:

```sh
ao executor create frontend-test --preset frontend-test
ao executor doctor frontend-test
```

Preset references must exist locally or creation fails without leaving a partial
profile. A profile contains only its selected skills, MCP servers, plugin paths,
and explicit tool permissions. It does not inherit unrelated user skills,
plugins, hooks, or project settings.

Launch the profile from a neutral workspace and add an explicit target only when
needed:

```sh
ao executor exec frontend-test \
  --target-dir /path/to/project \
  --tier high \
  -- --print "Inspect the page and return evidence."
```

`--` separates Agent Ops options from Claude Code arguments. `exec` uses an
isolated `CLAUDE_CONFIG_DIR`, explicit `--mcp-config` with
`--strict-mcp-config`, user settings only, and a neutral working directory.
Provider authentication can be bridged at launch from the current Claude
settings with an allowlist; credentials are not copied into the profile or
displayed.

If the main Claude profile uses CC Switch or another gateway, the profile reads
the main `~/.claude/settings.json` at each launch and injects the gateway base
URL and auth token into the isolated Claude process. There is no periodic copy
of the full settings file: a CC Switch change applies on the next profile
launch. Tier execution passes an explicit model, so gateway model aliases do
not need to be written into the profile.

To use a profile through the worker registry, register its launcher on this
machine:

```sh
ao workers add frontend-test/claude@<machine> \
  --profile frontend-test \
  --command "/path/to/agent-ops/scripts/agentops_bd.sh executor exec frontend-test" \
  --model frontend-test --client claude --machine <machine>
```

The local registry also contains the tier map:

```json
{
  "tiers": {
    "low": ["glm-5"],
    "high": ["deepseek-v4.1-flash", "glm-5.3-flash", "deepseek-flash"],
    "max": ["glm-5.4", "deepseek-v4-pro"]
  }
}
```

Use `ao workers check --tier high` before a real dispatch. MCP endpoint health
is a separate check and may report unavailable services until they are repaired;
the model-tier probe does not block the profile catalog itself.

## Apple Reminders (optional)

The reminder bridge is server-side and optional. If enabled, it mirrors only the
recent board into Reminders and never writes back to beads. Apple Reminders is
a flat list, so each title starts with the visible `model/client@machine` and
rows stay grouped by that signature. Do not enable two writers for the same
Reminders account. See
[deploy/reminders/README.md](deploy/reminders/README.md).

## License

MIT. See [LICENSE](LICENSE).

Contribution and test guidance is in [CONTRIBUTING.md](CONTRIBUTING.md).
Report security issues through [SECURITY.md](SECURITY.md), not a public issue.
