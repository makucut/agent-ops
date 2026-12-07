#!/bin/sh
# Reload the authority maintenance LaunchAgent without using sudo.
set -u

LABEL="com.agentops.bd-maintenance"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UID_NUM=$(id -u)
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)

if [ "$(id -u)" -eq 0 ]; then
  echo "Run as the logged-in user, without sudo." >&2
  exit 2
fi

[ -f "$PLIST" ] || {
  echo "LaunchAgent not found: $PLIST" >&2
  exit 2
}
plutil -lint "$PLIST" >/dev/null || {
  echo "Invalid plist: $PLIST" >&2
  exit 2
}

echo "1) Remove any previous registration"
launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null || true

echo "2) Register the job"
if ! launchctl bootstrap "gui/$UID_NUM" "$PLIST" 2>/tmp/agentops-bootstrap.err; then
  echo "   bootstrap failed: $(cat /tmp/agentops-bootstrap.err)"
  echo "   Falling back to launchctl load"
  launchctl unload "$PLIST" 2>/dev/null || true
  launchctl load -w "$PLIST" || {
    echo "   load also failed" >&2
    exit 3
  }
fi

echo "3) Registration status"
launchctl print "gui/$UID_NUM/$LABEL" 2>/dev/null | sed -n '1,12p' ||
  echo "   Not visible through launchctl print; check launchctl list."
launchctl list | grep "$LABEL" || true

echo "4) Run once and show the latest log lines"
launchctl kickstart -k "gui/$UID_NUM/$LABEL" 2>/dev/null || true
sleep 3
tail -n 5 "$HOME/Library/Logs/agentops-bd-maintenance.log" 2>/dev/null ||
  echo "   No log yet. Wait for the next interval or run scripts/bd_maintenance.sh."
echo "   launchd stdout/stderr: /tmp/agentops-bd-maintenance.{out,err}.log"
echo "   Checkout: $ROOT"
