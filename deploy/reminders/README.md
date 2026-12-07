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

Apple Reminders exposes a flat list, not nested agent folders. To keep the
recent board scannable, every title starts with the visible
`model/client@machine` signature, such as
`⏳ [deepseek-flash/codex@client-a.local] ao-123 Task title`. Rows for the same
agent are sorted next to each other, active agents come first, and each group
is ordered by status and recent activity. Private tasks use the owner signature
as their visible group.

## Safety invariant

The sync is incremental. It uses the stable body marker
`agentops-id: <issue-id>` to find an existing reminder and updates only the
visible title, body, or completion state when they change.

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
