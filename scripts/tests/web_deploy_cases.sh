#!/usr/bin/env bash
# Structural tests for authority web configuration and service templates.
set -u

ROOT=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/agentops-web-deploy.XXXXXX")
PASS=0
FAIL=0

cleanup() {
  rm -rf "$TMP"
}
trap cleanup EXIT

ok() {
  PASS=$((PASS + 1))
  printf '  ok   %s\n' "$1"
}

fail() {
  FAIL=$((FAIL + 1))
  printf '  FAIL %s\n' "$1"
}

echo "== Web deployment templates =="
if python3 -m json.tool "$ROOT/config/agentops-web.example.json" >"$TMP/config.json"; then
  ok "example web config is valid JSON"
else
  fail "example web config is invalid JSON"
fi

if python3 - "$TMP/config.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    value = json.load(handle)
assert value["read_listen"] == "127.0.0.1:8787"
assert value["write_listen"] == "127.0.0.1:8788"
assert value["public_web_url"].startswith("https://")
assert value["public_api_url"].startswith("https://")
PY
then
  ok "example config uses separate loopback listeners"
else
  fail "example config listener boundary is wrong"
fi

if sh -n "$ROOT/deploy/install.sh" &&
   sh -n "$ROOT/deploy/web/start.sh" &&
   grep -q -- '--with-web' "$ROOT/deploy/install.sh" &&
   grep -q 'agentops_bd.sh web serve --config' "$ROOT/deploy/web/start.sh"; then
  ok "installer and foreground launcher are structurally valid"
else
  fail "installer or foreground launcher is incomplete"
fi

sed -e "s|__REPO__|$ROOT|g" -e "s|__HOME__|$TMP/home|g" \
  "$ROOT/deploy/launchd/com.agentops.web.plist.tmpl" >"$TMP/web.plist"
if python3 - "$TMP/web.plist" <<'PY'
import plistlib
import sys

with open(sys.argv[1], "rb") as handle:
    value = plistlib.load(handle)
assert value["Label"] == "com.agentops.web"
assert value["KeepAlive"] is True
assert value["ProgramArguments"][0] == "/bin/sh"
PY
then
  ok "LaunchAgent plist is valid and keeps the service alive"
else
  fail "LaunchAgent plist is invalid"
fi

if grep -q 'do not require additional Python' \
    "$ROOT/docs/plans/2026-12-09-external-collaborator-web-access.md" &&
   ! grep -Eq 'FastAPI|Uvicorn|pytest' \
    "$ROOT/deploy/README.md" "$ROOT/deploy/web/start.sh"; then
  ok "deployment does not introduce web framework dependencies"
else
  fail "deployment dependency boundary is unclear"
fi

printf '\nweb_deploy_cases: PASS=%s FAIL=%s\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
