#!/bin/sh
# Build a background app so macOS attributes Reminders automation permission to
# a stable app identity instead of Terminal or launchd.
set -eu

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
repo_root=$(CDPATH='' cd -- "$here/../.." && pwd)
dest=${AGENTOPS_REMINDERS_APP:-"$HOME/Applications/AgentOpsReminders.app"}

mkdir -p "$dest/Contents/MacOS"
cp "$here/app/Info.plist" "$dest/Contents/Info.plist"
repo_sed=$(printf '%s' "$repo_root" | sed 's/[\\&|]/\\&/g')
sed "s|__REPO__|$repo_sed|g" \
  "$here/app/AgentOpsReminders" >"$dest/Contents/MacOS/AgentOpsReminders"
chmod +x "$dest/Contents/MacOS/AgentOpsReminders"
plutil -lint "$dest/Contents/Info.plist" >/dev/null

# Ad-hoc signing gives TCC a stable identity. Rebuilds may require reapproval.
codesign --force --sign - "$dest" >/dev/null 2>&1 || true

echo "built $dest"
