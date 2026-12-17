# Apple Reminders bridge

<!-- markdownlint-disable MD013 -->

This optional authority-only bridge mirrors the recent Agent Ops board into a
macOS Reminders list. The data flow is one-way: checking a reminder does not
update beads, and the next sync restores the authoritative state.

Enable it on only one Mac:

```sh
sh deploy/install.sh --authority --with-reminders
```

The list name defaults to `Agent Ops · 近期`. Set
`AGENTOPS_REMINDERS_LIST` before building the app to use another list name.

Apple Reminders exposes a flat list, not nested agent folders. Each reminder
uses the human five-line preview format:

```text
ao-123 : project | Task title
状态: doing
owner: registered duty@machine.local
worker: worker/codex@machine.local
brief: latest standard result or owner close reason
```

The owner is resolved from the registered duty on the parent human main task and
is shown as a short duty name plus the registered machine. The owner duty reads
`metadata.coordinator_duty` first, then legacy `metadata.duty`, then the task
title prefix. Two coordinators on the same machine remain separate duty
identities. An unclaimed task says `待认领`, and an identity that cannot be
resolved from a trusted registration says `待核实`. Session IDs and route
secrets are never rendered. The worker comes from the registered claim
metadata, and rows for the same visible worker stay grouped by status and
recent activity.

The preview does not call a model. Closed rows use `issue.close_reason`; open
rows refresh `row.brief` from the newest standard fenced `handoff result`,
matching `task` and reading `status`, `notes`, and `evidence`.

## Safety invariant

The sync is incremental. The stable key is the visible ID at the start of the
new title, such as `ao-123 : project |`. The legacy body marker
`agentops-id: <issue-id>` is still accepted so an existing reminder can be
upgraded once in place. The sync updates only the visible title, body, or
completion state when it changes.

It never deletes reminders, clears a list, or rebuilds a list. Tasks that leave
the recent-board window are left in place. This is intentional: rebuilding a
large list creates thousands of entries in Apple's "Recently Deleted" area.

Names, bodies, and completion states are read in three batch Apple Events.
There are no per-reminder reads. Heartbeat and other internal metadata changes
do not trigger AppleScript writes.

Offline regression tests:

```sh
python3 -m unittest deploy/reminders/test_sync_tasks_to_reminders.py
```

## Components

| File | Purpose |
| --- | --- |
| `sync_tasks_to_reminders.py` | Read recent issues from beads and incrementally update Reminders. |
| `watch_tasks.py` | Poll the authority database, compare a visible-field fingerprint, render the board, and sync only on a visible change. |
| `build_app.sh` | Build `AgentOpsReminders.app` with the current checkout path injected. |
| `app/` | App launcher and `Info.plist` templates. |
| `agentops-watch.command` | Foreground fallback for debugging. |

The `.app` exists because macOS attributes automation permission to an app
identity. Running Python directly from launchd commonly fails with `-1743`.

## Manual checks

```sh
python3 deploy/reminders/sync_tasks_to_reminders.py --dry-run
python3 deploy/reminders/sync_tasks_to_reminders.py --fingerprint
python3 deploy/reminders/sync_tasks_to_reminders.py
```

`--dry-run` renders the five-line preview only and never sends an Apple Event.
It refreshes briefs only for the selected recent rows. Closed tasks prefer the
owner close reason; open tasks prefer the latest standard fenced
`handoff result`. A missing installed app or LaunchAgent is a deployment gap,
not a Reminders failure. An AppleScript permission or timeout error is a
runtime failure and should be handled with the troubleshooting table.

Check the installed app process:

```sh
P=$(pgrep -f 'watch_tasks[.]py' | head -1)
ps -o ppid= -p "$P"
tail -n 3 "$HOME/Library/Logs/agentops-tasks-sync.log"
```

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `-1743`, `not authorized`, or `not allowed` | In System Settings, Automation, allow `AgentOpsReminders` to control Reminders. |
| `-1712` or AppleEvent timeout | Stop the watcher and inspect list size. Do not repeatedly retry whole-list operations. |
| The watcher is absent | Relaunch `AgentOpsReminders.app`; confirm its parent process is launchd. |
| The list exists only on the Mac | Wait for iCloud, or check whether it was created in a local account. |
| A local and an iCloud copy both exist | Keep the intended list and remove the accidental local copy manually. |

Do not enable two Macs as writers for the same iCloud reminders list.
