#!/usr/bin/env bash
# Run against an isolated npm install or the checkout, never the operator's state.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if [[ -z ${AO_ISOLATED_TEST:-} ]]; then
  env -i PATH="$PATH" HOME="$tmp" AO_ISOLATED_TEST=1 bash "$0" "$@"
  exit
fi
export HOME="$tmp/home" PYTHONDONTWRITEBYTECODE=1 AGENTOPS_ACTOR=test
ao="$root/bin/ao.js"
digest="$root/scripts/agentops_offline_digest.py"
if [[ $# == 1 ]]; then ao=$1; fi
cd "$tmp"
state="$HOME/.local/state/agent-ops"
config="$HOME/.config/agent-ops/agentops.conf"
data="$HOME/authority space"
mkdir -p "$state" "$(dirname "$config")" "$data" "$HOME/db/.beads" bin
ln -s ../db/.beads "$data/.beads"
printf 'role=authority\nauthority_root=~/authority space\n' > "$config"
echo '{"routes":{},"role_routes":{"probe":{"current":{"role":"probe","route_id":"rr_probe"}}}}' > "$state/route-vault.json"
echo '{"version":1,"status":"offline","recipient":"test@example.invalid","cursor":"2025-01-01T00:00:00Z"}' > "$state/offline-digest.json"
cp "$state/offline-digest.json" before
echo '[{"id":"ao-probe","title":"Fixture","status":"open","priority":2,"updated_at":"2026-01-02T00:00:00Z","metadata":{"project":"demo"}}]' > "$data/.beads/issues"
cat > bin/storage <<'SH'
#!/bin/sh
set -eu
test "$PWD" = "$HOME/authority space" || exit 91
case " $* " in
  *" comments "*) echo '[]' ;;
  *) cat .beads/issues ;;
esac
SH
printf '#!/bin/sh\necho "$*" >> "$HOME/ssh.log"\n' > bin/ssh
chmod +x bin/*
export PATH="$tmp/bin:$PATH" AGENTOPS_BD_BIN="$tmp/bin/storage"
for mode in local remote; do
  flag=
  if [[ $mode == remote ]]; then flag=--authority; fi
  "$ao" $flag role list | grep rr_probe
  "$ao" $flag task list | grep ao-probe
  "$ao" $flag board | grep 未关闭
  "$ao" $flag board --detail | grep '| ao-probe |'
  "$ao" $flag board --snapshot missing --since initial --offset 2 --compact --limit 2 | grep '"restart":true'
  "$ao" $flag board --limit 2 --compact | grep '"items"'
  "$ao" $flag board --offset 0 --since initial | grep '"items"'
  if "$ao" $flag board --invalid >out 2>err; then exit 1; fi
  if "$ao" $flag board --limit -1 >out 2>err; then exit 1; fi
  "$ao" $flag brief authority --project demo --task ao-probe | grep ao-probe
  python3 "$digest" $flag send --dry-run |
    python3 -c 'import email,sys; print(email.message_from_file(sys.stdin).get_payload(decode=True))' | grep ao-probe
done
(cd "$root" && /bin/sh ./scripts/agentops_bd.sh --authority role list) | grep rr_probe
cmp before "$state/offline-digest.json"
test ! -e "$HOME/ssh.log"
for invalid in relative "$HOME/missing" "$HOME" ""; do
  export AGENTOPS_AUTHORITY_ROOT="$invalid"
  if "$ao" task list 2>err; then exit 1; fi
  grep authority_root err
  if python3 "$digest" --authority status 2>err; then exit 1; fi
  grep authority_root err
done
test ! -e "$HOME/missing"
printf 'role=authority\nauthority_root=/missing\n' > "$config"
if "$ao" --authority role list 2>err; then exit 1; fi
grep authority_root err
export AGENTOPS_AUTHORITY_ROOT="$data"
"$ao" task list | grep ao-probe
unset AGENTOPS_AUTHORITY_ROOT
printf 'role=client\nssh_host=fake\nremote_repo=~/checkout\n' > "$config"
"$ao" role list
python3 "$digest" status
grep 'fake.*agentops_bd.sh --authority' "$HOME/ssh.log"
grep 'fake.*agentops_offline_digest.py --authority' "$HOME/ssh.log"
rm "$config"
cp -R "$root/scripts" "$data/"
"$data/scripts/agentops_bd.sh" task list | grep ao-probe
python3 "$data/scripts/agentops_offline_digest.py" status | grep offline
echo 'PASS: authority root'
