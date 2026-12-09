#!/usr/bin/env bash
# Fail when a public checkout contains likely private data or release debris.
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT" || exit 2

PASS=0
FAIL=0
SELF="scripts/tests/public_release_audit.sh"

ok() {
  PASS=$((PASS + 1))
  printf '  ok   %s\n' "$1"
}

fail() {
  FAIL=$((FAIL + 1))
  printf '  FAIL %s\n' "$1"
}

for required in README.md README.zh-CN.md ROADMAP.md INSTALL.md FIRST_RUN.md \
  LICENSE CONTRIBUTING.md \
  SECURITY.md skills/agent-ops/SKILL.md skills/agent-dispatch/SKILL.md \
  skills/agent-worker/SKILL.md AGENTS.md SOUL.md config/agentops.conf.example \
  config/agentops-routes.json.example config/agentops-workers.json.example \
  config/agentops-web.example.json deploy/install.sh \
  scripts/agentops_bd.sh scripts/agentops_executor.py \
  scripts/agentops_web.py scripts/agentops_web_access.py \
  scripts/agentops_web_api.py scripts/agentops_web_client.py \
  scripts/agentops_web_http.py scripts/agentops_web_read.py \
  scripts/agentops_web_server.py \
  scripts/agentops_inherit.py scripts/agentops_message.py \
  scripts/agentops_notify.py \
  scripts/agentops_project.py scripts/agentops_route_vault.py \
  scripts/agentops_show.py \
  scripts/agentops_worker_tiers.py scripts/agentops_workers.py \
  scripts/tests/run_all.sh .github/workflows/tests.yml; do
  if [ -f "$required" ]; then
    ok "required file: $required"
  else
    fail "required file missing: $required"
  fi
done

for executable in deploy/install.sh deploy/reminders/build_app.sh \
  deploy/web/start.sh \
  scripts/agentops_bd.sh scripts/agentops_heartbeat.sh \
  scripts/bd_maintenance.sh scripts/bd_sync.sh scripts/close_verified.py \
  scripts/close_verified.sh scripts/agentops_inherit.py \
  scripts/agentops_message.py \
  scripts/handoff_check.py scripts/handoff_close.py \
  scripts/tasks_view.py scripts/tests/run_all.sh \
  scripts/tests/web_deploy_cases.sh \
  scripts/tests/public_release_audit.sh; do
  if [ -x "$executable" ]; then
    ok "executable file: $executable"
  else
    fail "file is not executable: $executable"
  fi
done

if grep -Fq 'MIT License' LICENSE; then
  ok "LICENSE is MIT"
else
  fail "LICENSE is not recognizable as MIT"
fi

for ignored in config/agentops.conf config/agentops-routes.json \
  config/agentops-web.json .beads/tasks.db TASKS.md; do
  if git check-ignore -q "$ignored" 2>/dev/null; then
    ok "ignored runtime path: $ignored"
  else
    fail "runtime path is not ignored: $ignored"
  fi
done

private_user="che""nyi"
private_host="Mac""mini"
private_remote="ali""yun"
private_domain="iwang""po"
private_mailbox="jacob""cy81"
private_mail_domain="gmail""\\.com"

scan_patterns=(
  "$private_user"
  "$private_host"
  "$private_remote"
  "$private_domain"
  '/Users/'
  '/home/[A-Za-z0-9._-]+/'
  '192\.168\.[0-9]{1,3}\.[0-9]{1,3}'
  '10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}'
  '172\.(1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}\.[0-9]{1,3}'
  'gh[pousr]_[A-Za-z0-9_]{20,}'
  'github_pat_[A-Za-z0-9_]{20,}'
  'sk-[A-Za-z0-9_-]{20,}'
  'AKIA[0-9A-Z]{16}'
  'BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY'
)

matches=$(mktemp "${TMPDIR:-/tmp}/agentops-public-scan.XXXXXX")
trap 'rm -f "$matches"' EXIT

if command -v rg >/dev/null 2>&1; then
  rg -n -I --hidden \
    -g '!.git/**' \
    -g '!.git' \
    -g "!$SELF" \
    -g '!config/agentops.conf' \
    -g '!.beads/**' \
    -g '!TASKS.md' \
    -e "${scan_patterns[0]}" \
    -e "${scan_patterns[1]}" \
    -e "${scan_patterns[2]}" \
    -e "${scan_patterns[3]}" \
    -e "${scan_patterns[4]}" \
    -e "${scan_patterns[5]}" \
    -e "${scan_patterns[6]}" \
    -e "${scan_patterns[7]}" \
    -e "${scan_patterns[8]}" \
    -e "${scan_patterns[9]}" \
    -e "${scan_patterns[10]}" \
    -e "${scan_patterns[11]}" \
    -e "${scan_patterns[12]}" \
    -e "${scan_patterns[13]}" \
    . >"$matches" 2>/dev/null
  scan_rc=$?
else
  scan_args=()
  for pattern in "${scan_patterns[@]}"; do
    scan_args+=(-e "$pattern")
  done

  scan_rc=1
  while IFS= read -r file; do
    if grep -n -I -E "${scan_args[@]}" "$file" >>"$matches" 2>/dev/null; then
      scan_rc=0
    else
      grep_rc=$?
      if [ "$grep_rc" -gt 1 ]; then
        scan_rc=$grep_rc
        break
      fi
    fi
  done <<EOF
$(find . -type f \
  ! -path './.git' \
  ! -path './.git/*' \
  ! -path "./$SELF" \
  ! -path './config/agentops.conf' \
  ! -path './.beads/*' \
  ! -path './TASKS.md')
EOF
fi

if [ "$scan_rc" -eq 1 ] && [ ! -s "$matches" ]; then
  ok "no personal names, hostnames, private paths, IPs, or secret markers"
elif [ "$scan_rc" -eq 0 ]; then
  fail "possible private data found"
  sed 's/^/       /' "$matches"
else
  fail "private-data scan failed (rc=$scan_rc)"
fi

runtime_hits=$(find . -path './.git' -prune -o -path './.beads' -prune -o \
  \( -name '.beads' -o -name 'TASKS.md' -o -name '*.log' \
     -o -name '__pycache__' -o -name '*.app' \) -print)
if [ -z "$runtime_hits" ]; then
  ok "no runtime databases, generated boards, logs, caches, or app bundles"
else
  fail "runtime files are present in the release tree"
  printf '%s\n' "$runtime_hits" | sed 's/^/       /'
fi

large_hits=$(find . -path './.git' -prune -o -path './.beads' -prune -o -type f -size +1M -print)
if [ -z "$large_hits" ]; then
  ok "no files larger than 1 MB"
else
  fail "large files require an explicit release decision"
  printf '%s\n' "$large_hits" | sed 's/^/       /'
fi

is_public_text() {
  case "$1" in
    *text*|*JSON*|*XML*|*script*|*empty*) return 0 ;;
    *) return 1 ;;
  esac
}

binary_hits=$(
  find . -path './.git' -prune -o -path './.beads' -prune -o -type f -print |
    while IFS= read -r file; do
      if ! is_public_text "$(file -b "$file")"; then
        printf '%s\n' "$file"
      fi
    done
)
if [ -z "$binary_hits" ]; then
  ok "all release files are text"
else
  fail "binary files require an explicit release decision"
  printf '%s\n' "$binary_hits" | sed 's/^/       /'
fi

if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  if git diff --check; then
    ok "git diff has no whitespace errors"
  else
    fail "git diff contains whitespace errors"
  fi

  commit_metadata=$(git log --format='%s%n%b' HEAD)
  if printf '%s\n' "$commit_metadata" |
    grep -Eqi -e "$private_user" -e "$private_mailbox" -e "$private_mail_domain"
  then
    fail "commit messages contain a known personal identity"
  else
    ok "commit messages contain no known personal identity"
  fi
fi

printf '\npublic release audit: PASS=%s FAIL=%s\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
