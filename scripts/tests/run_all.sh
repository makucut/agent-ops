#!/usr/bin/env bash
# Run every offline public test. The release audit runs last on a clean tree.
set -euo pipefail

ROOT=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd)
cd "$ROOT"

export PYTHONDONTWRITEBYTECODE=1

bash scripts/tests/install_layout_cases.sh
bash scripts/tests/cli_cases.sh
python3 scripts/tests/executor_cases.py
python3 scripts/tests/worker_tiers_cases.py
python3 scripts/tests/worker_check_cases.py
python3 scripts/tests/worker_dispatch_cases.py
bash scripts/tests/dispatch_reply_cases.sh
bash scripts/tests/handoff_cases.sh
python3 scripts/tests/handoff_check_cases.py
python3 scripts/tests/inherit_cases.py
python3 scripts/tests/notify_cases.py
python3 scripts/tests/message_cases.py
python3 scripts/tests/project_cases.py
python3 scripts/tests/web_read_cases.py
python3 scripts/tests/web_access_cases.py
python3 scripts/tests/web_auth_cases.py
python3 scripts/tests/web_http_cases.py
python3 scripts/tests/web_api_cases.py
python3 scripts/tests/web_claim_cases.py
python3 scripts/tests/web_comment_cases.py
python3 scripts/tests/web_server_cases.py
python3 scripts/tests/web_client_cases.py
bash scripts/tests/web_deploy_cases.sh
python3 scripts/tests/route_vault_cases.py
bash scripts/tests/tasks_view_cases.sh
bash scripts/tests/maintenance_cases.sh
bash scripts/tests/daily_close_cases.sh
bash scripts/tests/heartbeat_cases.sh
python3 -m unittest deploy/reminders/test_sync_tasks_to_reminders.py
bash scripts/tests/public_release_audit.sh

git diff --check
