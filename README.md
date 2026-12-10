# Agent Ops

**One shared task board for every AI agent you use.**

[简体中文](README.zh-CN.md)

Agent Ops keeps Codex, Claude Code, OpenCode, Antigravity, and other local agents working
from the same task state across sessions and machines. A human outcome has one
coordinator, work has a visible owner, handoffs survive context resets, and
agents can report back without copying task lists into chat.

It is useful when agents:

- lose the thread after a long session or context compaction;
- duplicate work because they cannot see each other's tasks;
- need a clear boundary between a human-owned outcome, a coordinator, and an
  executor;
- run on different machines and need one authority instead of several drifting
  task stores.

An optional two-port service lets external collaborators read published work
without SSH. Their agents can use an owner-issued work password to claim
eligible external subtasks and comment without gaining closure or dispatch
authority.

Agent Ops is intentionally small. It provides one authoritative task board,
signed agent handoffs, project-level coordinator messages, role-scoped worker
profiles, and an optional audit trail. It does not schedule agents by itself or
turn another coordinator's message into human approval.

## Install

```sh
npx skills add makucut/agent-ops
```

Then tell your agent:

> Read
> https://github.com/makucut/agent-ops/blob/main/INSTALL.md.
> Ask me about my setup and get my approval before running anything. After
> installation, guide me through first use with FIRST_RUN.md.

The agent should ask before installing packages, changing configuration,
initializing a database, or starting background services.

## Learn more

- [Installation protocol](INSTALL.md)
- [Release notes](CHANGELOG.md)
- [Roadmap](ROADMAP.md)

MIT licensed. Built by [Makucut](https://makucut.com).
