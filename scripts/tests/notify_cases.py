#!/usr/bin/env python3
"""Offline tests for local and SSH cross-session notification."""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
NOTIFY = ROOT / "scripts" / "agentops_notify.py"
sys.path.insert(0, str(ROOT / "scripts"))
SPEC = importlib.util.spec_from_file_location("agentops_notify", NOTIFY)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def write_executable(path, body):
    path.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
    path.chmod(0o755)


class NotifyCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.issue_dir = self.root / "issues"
        self.issue_dir.mkdir()
        self.list_file = self.root / "issues.json"
        self.ao_log = self.root / "ao.log"
        self.comment_file = self.root / "comment.txt"
        self.codex_log = self.root / "codex.log"
        self.agy_log = self.root / "agy.log"
        self.ssh_log = self.root / "ssh.log"
        self.ao = self.root / "ao"
        self.config = self.root / "routes.json"

        write_executable(
            self.ao,
            """
            #!/bin/sh
            set -eu
            printf '%s\\n' "$*" >>"$AO_LOG"
            if [ "${1:-}" = --readonly ] && [ "${2:-}" = show ]; then
              cat "$ISSUE_DIR/${3:-missing}.json"
              exit 0
            fi
            if [ "${1:-}" = --readonly ] && [ "${2:-}" = list ]; then
              cat "$LIST_FILE"
              exit 0
            fi
            if [ "${1:-}" = update ]; then
              exit 0
            fi
            if [ "${1:-}" = comment ]; then
              cat >"$COMMENT_FILE"
              exit 0
            fi
            exit 98
            """,
        )
        write_executable(
            self.bin / "codex",
            """
            #!/bin/sh
            printf '%s\\n' "$@" >"$CODEX_LOG"
            if [ -n "${CODEX_STDERR:-}" ]; then
              printf '%s\\n' "$CODEX_STDERR" >&2
            fi
            exit "${CODEX_RC:-0}"
            """,
        )
        write_executable(
            self.bin / "agy",
            """
            #!/bin/sh
            printf '%s\\n' "$@" >"$AGY_LOG"
            exit "${AGY_RC:-0}"
            """,
        )
        write_executable(
            self.bin / "ssh",
            """
            #!/bin/sh
            printf '%s\\n' "$@" >"$SSH_LOG"
            exit "${SSH_RC:-0}"
            """,
        )
        self.write_config()
        self.write_issue(
            {
                "id": "internal-n1",
                "external_ref": "ao-n1",
                "title": "route work",
                "status": "open",
                "metadata": {
                    "coordinator": "deepseek-flash/codex@this-machine",
                    "coordinator_actor": "coordinator-actor",
                    "coordinator_client": "codex",
                    "coordinator_machine": "this-machine",
                    "worker": "gpt-5/codex@this-machine",
                    "worker_client": "codex",
                    "worker_machine": "this-machine",
                    "worker_session": "019c0000-0000-7000-8000-000000000001",
                },
            }
        )
        self.env = os.environ.copy()
        self.env.update(
            {
                "AO_LOG": str(self.ao_log),
                "COMMENT_FILE": str(self.comment_file),
                "ISSUE_DIR": str(self.issue_dir),
                "LIST_FILE": str(self.list_file),
                "CODEX_LOG": str(self.codex_log),
                "AGY_LOG": str(self.agy_log),
                "SSH_LOG": str(self.ssh_log),
                "PATH": "%s:%s" % (self.bin, self.env.get("PATH", "")),
                "AGENTOPS_MACHINE": "this-machine",
                "AGENTOPS_ACTOR": "coordinator-actor",
                "AGENTOPS_AGY_BIN": str(self.bin / "agy"),
                "AGENTOPS_ROUTE_VAULT": str(self.root / "route-vault.json"),
            }
        )

    def tearDown(self):
        self.temp.cleanup()

    def write_config(self, ssh=None):
        data = {"machine": "this-machine", "ssh": ssh or {}}
        self.config.write_text(json.dumps(data), encoding="utf-8")

    def write_issue(self, issue, issue_id="ao-n1"):
        (self.issue_dir / ("%s.json" % issue_id)).write_text(
            json.dumps(issue), encoding="utf-8"
        )

    def write_main_task(self, **metadata):
        values = {
            "kind": "main",
            "owner": "human",
            "coordinator": "deepseek-flash/codex@this-machine",
            "coordinator_actor": "coordinator-actor",
            "coordinator_session": "019c0000-0000-7000-8000-000000000002",
            "coordinator_client": "codex",
            "coordinator_machine": "this-machine",
        }
        values.update(metadata)
        for key in [key for key, value in values.items() if value is None]:
            values.pop(key)
        self.write_issue(
            {
                "id": "internal-main",
                "external_ref": "ao-main",
                "title": "human main outcome",
                "status": "open",
                "metadata": values,
            },
            "ao-main",
        )

    def run_helper(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(NOTIFY), *args],
            cwd=ROOT,
            env=env or self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_codex_local_delivery_sends_only_task_id(self):
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        args = self.codex_log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(args[:5], ["queue", "--thread", "019c0000-0000-7000-8000-000000000001", "--message", "ao-n1"])
        self.assertNotIn("--resume", args)
        update = self.ao_log.read_text(encoding="utf-8")
        self.assertIn("notify_attempts=1", update)
        self.assertIn("last_notify_reason=queued", update)
        self.assertIn("pending_notification_id=nt_", update)
        self.assertIn("human-decision: false", self.comment_file.read_text(encoding="utf-8"))

    def test_codex_desktop_requires_app_connector(self):
        route = MODULE.Route(
            "coordinator", "gpt-6.3/codex-desktop@host-a.local",
            "thread", "codex-desktop", "host-a.local", "rr_desktop",
        )
        self.assertIsNone(MODULE.adapter_command(route, "ao-test"))

    def test_machine_local_suffixes_are_equivalent(self):
        with mock.patch.dict(os.environ, {"AGENTOPS_MACHINE": "test-machine.local"}):
            transport = MODULE.machine_transport(
                "host-b-remote",
                {"machine": "test-machine.local", "ssh": {
                    "host-b-remote.local": {"host": "ssh-alias-b"}
                }},
            )
        self.assertEqual(transport["kind"], "ssh")
        self.assertEqual(transport["host"], "ssh-alias-b")

    def test_machines_key_takes_precedence_over_legacy_ssh(self):
        with mock.patch.dict(os.environ, {"AGENTOPS_MACHINE": "test-machine.local"}):
            transport = MODULE.machine_transport(
                "host-a",
                {
                    "machine": "test-machine.local",
                    "machines": {"host-a": {"host": "ssh-alias-a"}},
                    "ssh": {"host-a": {"host": "legacy-alias"}},
                },
            )
        self.assertEqual(transport["kind"], "ssh")
        self.assertEqual(transport["host"], "ssh-alias-a")

    def test_claude_resume_command_uses_print_prompt(self):
        route = MODULE.Route(
            "devops", "claude-code/devops@host-a", "session", "claude-code",
            "host-a", "rr_test",
        )
        self.assertEqual(
            MODULE.adapter_command(route, "ao-test"),
            ["claude", "--permission-mode", "auto", "--resume", "session", "-p", "ao-test"],
        )

    def test_codex_command_uses_route_config_binary(self):
        route = MODULE.Route(
            "coordinator", "codex/coordinator@MacBook-Air.local", "session",
            "codex", "MacBook-Air.local", "rr_test",
        )
        self.assertEqual(
            MODULE.adapter_command(route, "ao-test", {"codex_bin": "/opt/codex"}),
            ["/opt/codex", "queue", "--thread", "session", "--message", "ao-test"],
        )

    def test_opencode_command_uses_route_config_binary(self):
        route = MODULE.Route(
            "pm", "opencode/pm@MacBook-Air.local", "session", "opencode",
            "MacBook-Air.local", "rr_test",
        )
        self.assertEqual(
            MODULE.adapter_command(route, "ao-test", {"opencode_bin": "/opt/opencode"}),
            ["/opt/opencode", "run", "--session", "session", "ao-test"],
        )

    def test_pending_notification_suppresses_duplicate_delivery(self):
        issue = json.loads(
            (self.issue_dir / "ao-n1.json").read_text(encoding="utf-8")
        )
        issue["metadata"].update(
            {
                "pending_notification_id": "nt_existing",
                "pending_from": "coordinator",
                "pending_to": "worker",
                "pending_sent_at": "2026-12-09T00:00:00Z",
            }
        )
        self.write_issue(issue)
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("notification suppressed", result.stdout)
        self.assertFalse(self.codex_log.exists())

    def test_notify_json_does_not_expose_adapter_or_session(self):
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--json",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertNotIn("command", payload)
        self.assertNotIn("session", payload)
        self.assertNotIn("machine", payload)
        self.assertNotIn(
            "019c0000-0000-7000-8000-000000000001", result.stdout
        )

    def test_waiting_human_blocks_agent_notification(self):
        issue = json.loads(
            (self.issue_dir / "ao-n1.json").read_text(encoding="utf-8")
        )
        issue["metadata"]["communication_state"] = "waiting_human"
        self.write_issue(issue)
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, MODULE.EXIT_REJECTED)
        self.assertIn("waiting_human", result.stderr)
        self.assertFalse(self.codex_log.exists())

    def test_wait_human_requires_coordinator_and_sets_gate(self):
        result = self.run_helper(
            "wait-human",
            "ao-n1",
            "--gate",
            "merge",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("communication_state=waiting_human", self.ao_log.read_text(encoding="utf-8"))
        self.assertIn("notification_state=waiting_human", self.ao_log.read_text(encoding="utf-8"))
        self.assertIn("human_gate=merge", self.ao_log.read_text(encoding="utf-8"))

    def test_human_decision_is_explicit_and_agent_decision_is_rejected(self):
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "human"
        approved = self.run_helper(
            "decide",
            "ao-n1",
            "--decision",
            "approve",
            "--scope",
            "merge",
            "--notes",
            "human approved",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertIn("human: true", self.comment_file.read_text(encoding="utf-8"))
        self.assertIn("human_decision=approve", self.ao_log.read_text(encoding="utf-8"))
        self.assertIn("notification_state=idle", self.ao_log.read_text(encoding="utf-8"))

        self.comment_file.unlink(missing_ok=True)
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        rejected = self.run_helper(
            "decide",
            "ao-n1",
            "--decision",
            "approve",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(rejected.returncode, 2)
        self.assertFalse(self.comment_file.exists())

    def test_session_failure_is_reported_and_recorded(self):
        env = self.env.copy()
        env.update(
            {
                "CODEX_RC": "1",
                "CODEX_STDERR": "no rollout found for thread id",
            }
        )
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, MODULE.EXIT_SESSION)
        self.assertIn("session-not-found", result.stderr)
        self.assertIn("notify_failures=1", self.ao_log.read_text(encoding="utf-8"))

    def test_ssh_route_uses_remote_adapter(self):
        self.write_config(
            {"other-machine": {"host": "agent-ops-client", "repo": "~/workspace"}}
        )
        issue = json.loads(
            (self.issue_dir / "ao-n1.json").read_text(encoding="utf-8")
        )
        issue["metadata"].update(
            {
                "worker": "deepseek-flash/opencode@other-machine",
                "worker_client": "opencode",
                "worker_machine": "other-machine",
                "worker_session": "session-remote",
            }
        )
        self.write_issue(issue)
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        args = self.ssh_log.read_text(encoding="utf-8")
        self.assertIn("agent-ops-client", args)
        self.assertIn('cd "$HOME"/workspace', args)
        self.assertIn("opencode run --session session-remote ao-n1", args)

    def test_missing_route_queues_pollable_notification(self):
        issue = json.loads(
            (self.issue_dir / "ao-n1.json").read_text(encoding="utf-8")
        )
        issue["metadata"].pop("worker_session")
        self.write_issue(issue)
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("recipient will poll", result.stderr)
        self.assertFalse(self.codex_log.exists())
        comment = self.comment_file.read_text(encoding="utf-8")
        self.assertIn("```handoff notification", comment)
        self.assertIn("delivery-state: queued", comment)
        self.assertIn("pending_notification_id=nt_", self.ao_log.read_text(encoding="utf-8"))

    def test_antigravity_client_inferred_from_model_segment(self):
        issue = json.loads(
            (self.issue_dir / "ao-n1.json").read_text(encoding="utf-8")
        )
        issue["metadata"].update(
            {
                "worker": "creative-engine/antigravity@this-machine",
                "worker_client": "creative-engine",
                "worker_session": "agy-session",
            }
        )
        self.write_issue(issue)
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.agy_log.read_text(encoding="utf-8"),
            "--conversation\nagy-session\n--dangerously-skip-permissions\n--print\nao-n1\n",
        )

    def test_antigravity_adapter_falls_back_to_signature_model(self):
        issue = json.loads(
            (self.issue_dir / "ao-n1.json").read_text(encoding="utf-8")
        )
        issue["metadata"].update(
            {
                "worker": "antigravity/creative-engine@this-machine",
                "worker_client": "creative-engine",
                "worker_session": "agy-session",
            }
        )
        self.write_issue(issue)
        result = self.run_helper(
            "notify",
            "ao-n1",
            "--to",
            "worker",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.agy_log.read_text(encoding="utf-8"),
            "--conversation\nagy-session\n--dangerously-skip-permissions\n--print\nao-n1\n",
        )

    def test_register_coordinator_records_main_task_identity(self):
        self.write_issue(
            {
                "id": "internal-main",
                "external_ref": "ao-main",
                "title": "human outcome",
                "status": "open",
                "metadata": {"kind": "main", "owner": "human"},
            },
            "ao-main",
        )
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        result = self.run_helper(
            "register-coordinator",
            "ao-main",
            "--signature",
            "deepseek-flash/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000002",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.ao_log.read_text(encoding="utf-8")
        self.assertIn("kind=main", log)
        self.assertIn("owner=human", log)
        self.assertIn("coordinator=deepseek-flash/codex@this-machine", log)
        self.assertIn("coordinator_actor=coordinator-actor", log)
        self.assertIn("coordinator_route_id=rt_", log)
        self.assertNotIn(
            "coordinator_session=019c0000-0000-7000-8000-000000000002", log
        )
        self.assertIn("coordinator_client=codex", log)
        self.assertIn("coordinator_machine=this-machine", log)

    def test_private_claim_records_visible_identity(self):
        issue = {
            "id": "internal-private",
            "external_ref": "ao-private",
            "title": "self-owned work",
            "status": "open",
            "assignee": "",
            "metadata": {},
        }
        self.write_issue(issue, issue_id="ao-private")
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "private-actor"
        result = self.run_helper(
            "private",
            "ao-private",
            "--owner",
            "deepseek-flash/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000003",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.ao_log.read_text(encoding="utf-8")
        self.assertIn("update internal-private --claim", log)
        self.assertIn("kind=private", log)
        self.assertIn("owner=deepseek-flash/codex@this-machine", log)
        self.assertIn("owner_actor=private-actor", log)
        self.assertIn("worker=deepseek-flash/codex@this-machine", log)
        self.assertIn("worker_client=codex", log)
        self.assertIn("worker_machine=this-machine", log)
        self.assertIn("worker_route_id=rt_", log)
        self.assertNotIn(
            "worker_session=019c0000-0000-7000-8000-000000000003", log
        )

    def test_private_repeat_by_same_actor_preserves_start_time(self):
        issue = {
            "id": "internal-private",
            "external_ref": "ao-private",
            "title": "self-owned work",
            "status": "in_progress",
            "assignee": "private-actor",
            "metadata": {
                "kind": "private",
                "owner": "deepseek-flash/codex@this-machine",
                "owner_actor": "private-actor",
                "worker": "deepseek-flash/codex@this-machine",
                "work_started_at": "2026-12-07T10:00:00Z",
            },
        }
        args = mock.Mock(
            issue="ao-private",
            owner="deepseek-flash/codex@this-machine",
            session="",
            client="",
            machine="",
            ao=str(self.ao),
            config=str(self.config),
            json=True,
            dry_run=False,
        )
        updated = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.dict(
            os.environ, {"AGENTOPS_ACTOR": "private-actor"}, clear=False
        ), mock.patch.object(
            MODULE, "read_issue", return_value=issue
        ), mock.patch.object(
            MODULE, "run_ao"
        ) as claim, mock.patch.object(
            MODULE, "update_metadata", return_value=updated
        ) as update:
            self.assertEqual(MODULE.command_private(args), 0)
        claim.assert_not_called()
        values = update.call_args.args[2]
        self.assertEqual(values["work_started_at"], "2026-12-07T10:00:00Z")
        self.assertNotEqual(values["last_heartbeat_at"], values["work_started_at"])

    def test_private_rejects_an_existing_different_assignee(self):
        issue = {
            "id": "internal-private",
            "external_ref": "ao-private",
            "title": "self-owned work",
            "status": "in_progress",
            "assignee": "other-actor",
            "metadata": {},
        }
        args = mock.Mock(
            issue="ao-private",
            owner="deepseek-flash/codex@this-machine",
            session="",
            client="",
            machine="",
            ao=str(self.ao),
            config=str(self.config),
            json=False,
            dry_run=False,
        )
        with mock.patch.dict(
            os.environ, {"AGENTOPS_ACTOR": "private-actor"}, clear=False
        ), mock.patch.object(
            MODULE, "read_issue", return_value=issue
        ), mock.patch.object(
            MODULE, "update_metadata"
        ) as update:
            self.assertEqual(MODULE.command_private(args), 2)
        update.assert_not_called()

    def test_private_rejects_main_subtask_human_and_closed(self):
        cases = (
            ("closed", {"status": "closed", "metadata": {}}),
            ("main", {"status": "open", "metadata": {"kind": "main"}}),
            ("subtask", {"status": "open", "metadata": {"kind": "subtask"}}),
            ("human", {"status": "open", "metadata": {"owner": "human"}}),
        )
        for label, values in cases:
            with self.subTest(label=label):
                issue = {
                    "id": "internal-private",
                    "external_ref": "ao-private",
                    "title": "not private",
                    "assignee": "",
                    **values,
                }
                args = mock.Mock(
                    issue="ao-private",
                    owner="deepseek-flash/codex@this-machine",
                    session="",
                    client="",
                    machine="",
                    ao=str(self.ao),
                    config=str(self.config),
                    json=False,
                    dry_run=False,
                )
                with mock.patch.dict(
                    os.environ, {"AGENTOPS_ACTOR": "private-actor"}, clear=False
                ), mock.patch.object(
                    MODULE, "read_issue", return_value=issue
                ), mock.patch.object(
                    MODULE, "run_ao"
                ) as claim, mock.patch.object(
                    MODULE, "update_metadata"
                ) as update:
                    self.assertEqual(MODULE.command_private(args), 2)
                claim.assert_not_called()
                update.assert_not_called()

    def test_register_coordinator_requires_owner_human(self):
        for metadata in (
            {"kind": "main"},
            {"kind": "main", "owner": "gpt-5/codex@this-machine"},
        ):
            with self.subTest(metadata=metadata):
                self.write_issue(
                    {
                        "id": "internal-main",
                        "external_ref": "ao-main",
                        "title": "not human-owned",
                        "status": "open",
                        "metadata": metadata,
                    },
                    "ao-main",
                )
                env = self.env.copy()
                env["AGENTOPS_ACTOR"] = "coordinator-actor"
                result = self.run_helper(
                    "register-coordinator",
                    "ao-main",
                    "--signature",
                    "deepseek-flash/codex@this-machine",
                    "--session",
                    "019c0000-0000-7000-8000-000000000002",
                    "--ao",
                    str(self.ao),
                    "--config",
                    str(self.config),
                    env=env,
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("owner=human", result.stderr)

    def test_register_coordinator_rejects_a_standalone_task(self):
        self.write_issue(
            {
                "id": "internal-main",
                "external_ref": "ao-main",
                "title": "standalone",
                "status": "open",
                "metadata": {"kind": "task", "owner": "human"},
            },
            "ao-main",
        )
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        result = self.run_helper(
            "register-coordinator",
            "ao-main",
            "--signature",
            "deepseek-flash/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000002",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("human main task", result.stderr)

    def test_dispatch_requires_a_registered_coordinator(self):
        self.write_main_task(
            coordinator=None,
            coordinator_actor=None,
            coordinator_session=None,
            coordinator_client=None,
            coordinator_machine=None,
        )
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        result = self.run_helper(
            "dispatch",
            "ao-n1",
            "--worker",
            "gpt-5/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000001",
            "--parent",
            "ao-main",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("not a fully registered", result.stderr)
        self.assertFalse(self.codex_log.exists())

    def test_dispatch_rejects_an_unregistered_actor(self):
        self.write_main_task()
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "intruder-actor"
        result = self.run_helper(
            "dispatch",
            "ao-n1",
            "--worker",
            "gpt-5/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000001",
            "--parent",
            "ao-main",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("is not the coordinator registered", result.stderr)
        self.assertFalse(self.codex_log.exists())

    def test_dispatch_rejects_a_closed_main_task(self):
        self.write_main_task()
        parent = json.loads(
            (self.issue_dir / "ao-main.json").read_text(encoding="utf-8")
        )
        parent["status"] = "closed"
        self.write_issue(parent, "ao-main")
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        result = self.run_helper(
            "dispatch",
            "ao-n1",
            "--worker",
            "gpt-5/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000001",
            "--parent",
            "ao-main",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("is closed", result.stderr)
        self.assertFalse(self.codex_log.exists())

    def test_dispatch_saves_only_a_coordinator_owned_subtask(self):
        self.write_main_task()
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        result = self.run_helper(
            "dispatch",
            "ao-n1",
            "--worker",
            "gpt-5/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000001",
            "--parent",
            "ao-main",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.ao_log.read_text(encoding="utf-8")
        self.assertIn("worker_route_id=rt_", log)
        self.assertIn("coordinator_route_id=rt_", log)
        self.assertNotIn("worker_session=019c0000-0000-7000-8000-000000000001", log)
        self.assertNotIn("coordinator_session=019c0000-0000-7000-8000-000000000002", log)
        self.assertIn("owner=deepseek-flash/codex@this-machine", log)
        self.assertIn("owner_actor=coordinator-actor", log)
        self.assertIn("kind=subtask", log)
        self.assertIn("parent=ao-main", log)
        self.assertIn("coordinator_actor=coordinator-actor", log)
        self.assertIn("worker_client=codex", log)
        self.assertIn("worker_machine=this-machine", log)
        self.assertIn("ao-n1", self.codex_log.read_text(encoding="utf-8"))

    def test_executor_cannot_use_a_subtask_as_a_new_parent(self):
        self.write_issue(
            {
                "id": "internal-parent",
                "external_ref": "ao-parent-subtask",
                "title": "already delegated",
                "status": "open",
                "metadata": {
                    "kind": "subtask",
                    "owner": "deepseek-flash/codex@this-machine",
                    "parent": "ao-main",
                    "coordinator": "deepseek-flash/codex@this-machine",
                    "coordinator_actor": "coordinator-actor",
                    "coordinator_session": "019c0000-0000-7000-8000-000000000002",
                    "coordinator_client": "codex",
                    "coordinator_machine": "this-machine",
                },
            },
            "ao-parent-subtask",
        )
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        result = self.run_helper(
            "dispatch",
            "ao-n1",
            "--worker",
            "gpt-5/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000001",
            "--parent",
            "ao-parent-subtask",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("not a fully registered human main task", result.stderr)
        self.assertFalse(self.codex_log.exists())

    def test_dispatch_rejects_a_human_owned_task_as_subtask(self):
        self.write_main_task()
        issue = json.loads(
            (self.issue_dir / "ao-n1.json").read_text(encoding="utf-8")
        )
        issue["metadata"] = {"owner": "human"}
        self.write_issue(issue)
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        result = self.run_helper(
            "dispatch",
            "ao-n1",
            "--worker",
            "gpt-5/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000001",
            "--parent",
            "ao-main",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("human-owned main task", result.stderr)
        self.assertFalse(self.codex_log.exists())

    def test_dispatch_rejects_a_private_task(self):
        self.write_main_task()
        issue = json.loads(
            (self.issue_dir / "ao-n1.json").read_text(encoding="utf-8")
        )
        issue["metadata"] = {
            "kind": "private",
            "owner": "gpt-5/codex@this-machine",
            "worker": "gpt-5/codex@this-machine",
        }
        self.write_issue(issue)
        env = self.env.copy()
        env["AGENTOPS_ACTOR"] = "coordinator-actor"
        result = self.run_helper(
            "dispatch",
            "ao-n1",
            "--worker",
            "gpt-5/codex@this-machine",
            "--session",
            "019c0000-0000-7000-8000-000000000001",
            "--parent",
            "ao-main",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("private task cannot be converted", result.stderr)
        self.assertFalse(self.codex_log.exists())

    def test_stats_aggregate_by_visible_signature(self):
        issues = [
            {
                "id": "one",
                "status": "in_progress",
                "assignee": "actor",
                "metadata": {
                    "worker": "gpt-5/codex@this-machine",
                    "notify_attempts": 2,
                    "notify_failures": 1,
                },
            },
            {
                "id": "two",
                "status": "blocked",
                "assignee": "actor",
                "metadata": {
                    "worker": "gpt-5/codex@this-machine",
                    "notify_attempts": 1,
                    "notify_failures": 1,
                },
            },
        ]
        self.list_file.write_text(json.dumps(issues), encoding="utf-8")
        result = self.run_helper(
            "stats",
            "--json",
            "--ao",
            str(self.ao),
            "--config",
            str(self.config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        row = data["routes"][0]
        self.assertEqual(row["signature"], "gpt-5/codex@this-machine")
        self.assertEqual(row["active"], 1)
        self.assertEqual(row["blocked"], 1)
        self.assertEqual(row["notify_attempts"], 3)
        self.assertEqual(row["notify_failures"], 2)


if __name__ == "__main__":
    unittest.main()
