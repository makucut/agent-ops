# Contributing

Contributions are welcome under the MIT license.

## Before changing behavior

Keep these operating rules intact unless the change explicitly revisits them:

- Owners and humans can close tasks with or without an external verdict.
- A human request to close a task must not be rejected.
- Review and handoff diagnostics are advisory, not closure gates.
- Stale claims become `blocked`; they are not reclaimed or auto-dispatched.
- The Reminders bridge is incremental and never deletes or rebuilds a list.
- Machine-specific values belong in the ignored `config/agentops.conf` and
  `config/agentops-routes.json`.

Open an issue for behavior changes that affect claims, closure, task ownership,
or reminder synchronization. Include a reproduction command and the expected
observable result.

## Local checks

Run the complete public test suite before opening a pull request:

```sh
bash scripts/tests/run_all.sh
```

The suite is offline. It uses fake `bd`, `ssh`, and LaunchAgent commands where
needed and does not modify a real task database or Reminders account.

## Pull requests

- Keep changes focused and preserve unrelated user edits.
- Update both `README.md` and `README.zh-CN.md` when user-facing setup changes.
- Do not commit `config/agentops.conf`, `.beads`, `TASKS.md`, logs, app bundles,
  local paths, hostnames, tokens, keys, or other machine-specific data.
- Add or update a focused regression test for behavior changes.
- Keep the cross-session message body limited to the task ID.

## Security

Do not report secrets or exploitable issues in a public issue. Follow
[SECURITY.md](SECURITY.md).
