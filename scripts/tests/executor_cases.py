#!/usr/bin/env python3
"""Offline tests for isolated Claude executor profiles."""

import json
import importlib.util
import os
import shutil
import shlex
import stat
from unittest import mock
import subprocess
import sys
import tempfile
import unittest
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXECUTOR = os.path.join(ROOT, "scripts", "agentops_executor.py")
WRAPPER = os.path.join(ROOT, "scripts", "agentops_bd.sh")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
PLAN = os.path.join(
    ROOT, "docs", "plans", "2026-12-08-claude-executor-profiles.md"
)
_spec = importlib.util.spec_from_file_location("agentops_executor_under_test", EXECUTOR)
MODULE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MODULE)


def write(path, content, mode=0o600):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(path, mode)


def write_json(path, value):
    write(path, json.dumps(value, indent=2) + "\n")


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


class ExecutorCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="agentops-executor.")
        self.home = os.path.join(self.temp, "home")
        self.executor_home = os.path.join(self.home, "executor")
        self.inventory = os.path.join(self.executor_home, "inventory.json")
        self.profiles = os.path.join(self.executor_home, "profiles")
        self.skills_root = os.path.join(self.temp, "skills")
        self.plugins_root = os.path.join(self.temp, "plugins")
        self.bin = os.path.join(self.temp, "bin")
        self.logs = os.path.join(self.temp, "logs")
        os.makedirs(self.bin)
        os.makedirs(self.logs)
        self.auth_settings = os.path.join(self.temp, "claude-settings.json")
        write_json(
            self.auth_settings,
            {
                "env": {
                    "ANTHROPIC_AUTH_TOKEN": "placeholder",
                    "ANTHROPIC_BASE_URL": "https://provider.invalid",
                }
            },
        )

        self.ego = self.make_skill("ego-browser")
        self.worker = self.make_skill("agent-worker")
        self.unrelated = self.make_skill("unrelated")
        self.plugin_path = os.path.join(self.plugins_root, "playwright")
        os.makedirs(self.plugin_path)
        write(
            os.path.join(self.plugin_path, ".claude-plugin", "plugin.json"),
            '{"name":"playwright"}\n',
        )
        self.disabled_plugin_path = os.path.join(self.plugins_root, "disabled")
        os.makedirs(self.disabled_plugin_path)

        self.skills_json = os.path.join(self.temp, "skills.json")
        write_json(
            self.skills_json,
            [
                {
                    "name": "ego-browser",
                    "path": self.ego,
                    "scope": "global",
                    "agents": ["Claude Code"],
                    "status": "untracked",
                    "source": None,
                },
                {
                    "name": "agent-worker",
                    "path": self.worker,
                    "scope": "global",
                    "agents": ["Claude Code"],
                    "status": "tracked",
                    "source": "agent-ops",
                },
                {
                    "name": "unrelated",
                    "path": self.unrelated,
                    "scope": "global",
                    "agents": ["Claude Code"],
                    "status": "tracked",
                    "source": "other",
                },
            ],
        )
        self.plugins_json = os.path.join(self.temp, "plugins.json")
        write_json(
            self.plugins_json,
            [
                {
                    "id": "playwright@market",
                    "version": "1.0.0",
                    "scope": "user",
                    "enabled": True,
                    "installPath": self.plugin_path,
                    "mcpServers": {
                        "plugin-playwright": {
                            "command": "plugin-server",
                            "args": ["--stdio"],
                        }
                    },
                },
                {
                    "id": "disabled@market",
                    "version": "1.0.0",
                    "scope": "user",
                    "enabled": False,
                    "installPath": self.disabled_plugin_path,
                },
            ],
        )
        self.mcp_list = os.path.join(self.temp, "mcp-list.txt")
        write(
            self.mcp_list,
            "Checking MCP server health...\n\n"
            "demo: demo-server --flag - connected\n"
            "remote: https://example.invalid/mcp?token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.signature123 (HTTP) - connected\n",
            mode=0o600,
        )
        self.mcp_get = os.path.join(self.temp, "mcp-get.json")
        write_json(
            self.mcp_get,
            {
                "demo": (
                    "demo:\n"
                    "  Scope: User config\n"
                    "  Type: stdio\n"
                    "  Command: demo-server\n"
                    "  Args: --flag \"two words\"\n"
                    "  Environment:\n"
                    "    TOKEN=placeholder\n"
                ),
                "remote": (
                    "remote:\n"
                    "  Scope: User config\n"
                    "  Type: http\n"
                    "  URL: https://example.invalid/mcp?userToken=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.signature123.extraSegment.tagValue\n"
                    "  Headers:\n"
                    "    Authorization: Bearer placeholder\n"
                ),
            },
        )

        self.npx_log = os.path.join(self.logs, "npx.log")
        self.exec_log = os.path.join(self.logs, "exec.json")
        self.oc_log = os.path.join(self.logs, "opencode.json")
        self.npx = os.path.join(self.bin, "npx")
        self.claude = os.path.join(self.bin, "claude")
        self.make_fake_agy()
        self.ao = os.path.join(self.bin, "ao")
        self.make_fake_npx()
        self.make_fake_claude()
        write(self.ao, "#!/bin/sh\nexit 0\n", mode=0o700)

        self.presets = os.path.join(self.temp, "presets.json")
        shutil.copyfile(
            os.path.join(ROOT, "config", "executor-presets.json"),
            self.presets,
        )
        self.env = os.environ.copy()
        self.env.update(
            {
                "AGENTOPS_EXECUTOR_HOME": self.executor_home,
                "AGENTOPS_EXECUTOR_INVENTORY": self.inventory,
                "AGENTOPS_EXECUTOR_PROFILES_DIR": self.profiles,
                "AGENTOPS_EXECUTOR_PRESETS": self.presets,
                "AGENTOPS_EXECUTOR_AUTH_SETTINGS": self.auth_settings,
                "AGENTOPS_NPX_BIN": self.npx,
                "AGENTOPS_CLAUDE_BIN": self.claude,
                "AGENTOPS_AGY_BIN": self.agy,
                "FAKE_AGY_LOG": self.agy_log,
                "AGENTOPS_AO_BIN": self.ao,
                "AGENTOPS_NOW": "2026-12-08T12:00:00Z",
                "AGENTOPS_EXECUTOR_TIMEOUT": "5",
                "FAKE_NPX_LOG": self.npx_log,
                "FAKE_NPX_JSON_PATH": self.skills_json,
                "FAKE_CLAUDE_PLUGINS": self.plugins_json,
                "FAKE_CLAUDE_MCP_LIST": self.mcp_list,
                "FAKE_CLAUDE_MCP_GET": self.mcp_get,
                "FAKE_CLAUDE_EXEC_LOG": self.exec_log,
            }
        )

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)

    def make_skill(self, name):
        path = os.path.join(self.skills_root, name)
        os.makedirs(path)
        write(os.path.join(path, "SKILL.md"), "# %s\n" % name)
        write(os.path.join(path, "helper.txt"), "helper\n")
        return path

    def make_fake_npx(self):
        source = """#!%s
import json
import os
import sys

with open(os.environ["FAKE_NPX_LOG"], "a", encoding="utf-8") as handle:
    handle.write(" ".join(sys.argv[1:]) + "\\n")
with open(os.environ["FAKE_NPX_JSON_PATH"], encoding="utf-8") as handle:
    sys.stdout.write(handle.read())
""" % sys.executable
        write(self.npx, source, mode=0o700)

    def make_fake_claude(self):
        source = """#!%s
import json
import os
import sys

args = sys.argv[1:]
if args == ["plugin", "list", "--json"]:
    with open(os.environ["FAKE_CLAUDE_PLUGINS"], encoding="utf-8") as handle:
        sys.stdout.write(handle.read())
    raise SystemExit(0)
if args == ["mcp", "list"]:
    with open(os.environ["FAKE_CLAUDE_MCP_LIST"], encoding="utf-8") as handle:
        sys.stdout.write(handle.read())
    raise SystemExit(0)
if len(args) >= 3 and args[:2] == ["mcp", "get"]:
    with open(os.environ["FAKE_CLAUDE_MCP_GET"], encoding="utf-8") as handle:
        values = json.load(handle)
    if args[2] not in values:
        print("missing fake MCP server", file=sys.stderr)
        raise SystemExit(17)
    sys.stdout.write(values[args[2]])
    raise SystemExit(0)

with open(os.environ["FAKE_CLAUDE_EXEC_LOG"], "w", encoding="utf-8") as handle:
    json.dump(
        {
            "args": args,
            "cwd": os.getcwd(),
            "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
            "model": os.environ.get("ANTHROPIC_MODEL"),
            "auth_identity_present": bool(
                os.environ.get("ANTHROPIC_AUTH_TOKEN")
                or os.environ.get("ANTHROPIC_API_KEY")
            ),
            "base_url_present": bool(os.environ.get("ANTHROPIC_BASE_URL")),
        },
        handle,
        indent=2,
    )
    handle.write("\\n")
raise SystemExit(int(os.environ.get("FAKE_CLAUDE_EXEC_RC", "0")))
""" % sys.executable
        write(self.claude, source, mode=0o700)

    def make_fake_agy(self):
        self.agy = os.path.join(self.bin, "agy")
        self.agy_log = os.path.join(self.logs, "agy.json")
        source = """#!%s
import json
import os
import sys

with open(os.environ["FAKE_AGY_LOG"], "w", encoding="utf-8") as handle:
    json.dump({"args": sys.argv[1:], "cwd": os.getcwd()}, handle, indent=2)
    handle.write("\\n")
raise SystemExit(int(os.environ.get("FAKE_AGY_EXEC_RC", "0")))
""" % sys.executable
        write(self.agy, source, mode=0o700)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, EXECUTOR, *args],
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def refresh(self):
        process = self.run_cli("inventory", "refresh")
        self.assertEqual(process.returncode, 0, process.stderr or process.stdout)

    def test_plan_has_required_sections(self):
        if not os.path.isfile(PLAN) and not os.path.exists(os.path.join(ROOT, ".git")):
            # A distribution includes the worker contract, not repository plans.
            with open(os.path.join(ROOT, "skills", "agent-worker", "SKILL.md"), encoding="utf-8") as handle:
                contract = handle.read()
            self.assertIn("executor exec <role>", contract)
            self.assertIn("does not create a profile or choose a model", contract)
            return
        with open(PLAN, encoding="utf-8") as handle:
            plan = handle.read()
        for marker in (
            "## Goal and background",
            "Non-goals:",
            "## Technical stack",
            "## Tasks",
            "Verification:",
            "Expected:",
            "## Change summary",
        ):
            self.assertIn(marker, plan)

    def test_inventory_refresh_parses_fake_resources(self):
        self.refresh()
        inventory = read_json(self.inventory)
        with open(self.npx_log, encoding="utf-8") as handle:
            npx_args = handle.read().strip()
        self.assertEqual(
            npx_args, "--yes skills ls -g -a claude-code --json"
        )
        self.assertEqual(inventory["generated_at"], "2026-12-08T12:00:00Z")
        self.assertIn("ego-browser", inventory["skills"])
        self.assertTrue(inventory["plugins"]["playwright@market"]["enabled"])
        self.assertEqual(
            inventory["mcp_servers"]["demo"]["config"],
            {
                "type": "stdio",
                "command": "demo-server",
                "args": ["--flag", "two words"],
                "env": {"TOKEN": "placeholder"},
            },
        )
        self.assertEqual(
            inventory["mcp_servers"]["remote"]["config"]["headers"],
            {"Authorization": "Bearer placeholder"},
        )
        self.assertIn("plugin-playwright", inventory["mcp_servers"])
        self.assertEqual(stat.S_IMODE(os.stat(self.inventory).st_mode), 0o600)

        shown = self.run_cli("inventory", "show")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(json.loads(shown.stdout)["version"], 1)
        shown_value = json.loads(shown.stdout)
        self.assertEqual(
            shown_value["mcp_servers"]["demo"]["config"]["env"]["TOKEN"],
            "[redacted]",
        )
        self.assertEqual(
            shown_value["mcp_servers"]["remote"]["config"]["headers"][
                "Authorization"
            ],
            "[redacted]",
        )
        self.assertNotIn("placeholder", shown.stdout)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", shown.stdout)
        self.assertNotIn("signature123", shown.stdout)
        self.assertNotIn("extraSegment", shown.stdout)
        self.assertNotIn("tagValue", shown.stdout)
        self.assertIn("userToken=[redacted]", shown.stdout)

    def test_inventory_redactor_replaces_jwt_jwe_and_token_queries(self):
        value = {
            "jwt": "aaaabbbb.ccccdddd.eeeeffff",
            "jwe": "aaaabbbb.ccccdddd.eeeeffff.gggghhhh.iiiijjjj",
            "url": "https://example.invalid/?access_token=secret-value&userToken=other-value",
            "safe": "keep this field",
        }
        shown = json.dumps(MODULE.redact_inventory_value(value))
        self.assertNotIn("aaaabbbb", shown)
        self.assertNotIn("iiiijjjj", shown)
        self.assertNotIn("secret-value", shown)
        self.assertNotIn("other-value", shown)
        self.assertIn("keep this field", shown)

    def test_inventory_refresh_failure_preserves_existing_file(self):
        self.refresh()
        with open(self.inventory, encoding="utf-8") as handle:
            before = handle.read()
        write(self.skills_json, "{invalid\n")
        failed = self.run_cli("inventory", "refresh")
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("invalid JSON", failed.stderr)
        with open(self.inventory, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_inventory_refresh_keeps_skills_when_plugin_listing_fails(self):
        self.env["FAKE_CLAUDE_PLUGINS"] = os.path.join(self.temp, "missing.json")
        self.refresh()
        inventory = read_json(self.inventory)
        self.assertIn("ego-browser", inventory["skills"])
        self.assertTrue(inventory["warnings"])
        self.assertIn("Claude plugin inventory", inventory["warnings"][0])

    def test_curated_presets_list_expected_roles(self):
        listed = self.run_cli("presets", "list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("front-debug", listed.stdout)
        self.assertIn("backend-dev", listed.stdout)
        for preset in (
            "qa",
            "frontend-dev",
            "frontend-test",
            "design-penpot",
            "prototype-open-design",
            "research",
        ):
            self.assertIn(preset, listed.stdout)
        with open(self.presets, encoding="utf-8") as handle:
            self.assertIn("ego-browser", handle.read())

    def test_all_curated_profiles_include_worker_contract(self):
        presets = read_json(os.path.join(ROOT, "config", "executor-presets.json"))
        for preset_id, preset in presets["presets"].items():
            self.assertIn("agent-ops", preset["skills"], preset_id)
            self.assertIn("agent-worker", preset["skills"], preset_id)

    def test_executor_preset_is_published_by_npm_package(self):
        package = read_json(os.path.join(ROOT, "package.json"))
        self.assertIn("config/executor-presets.json", package.get("files", []))

    def test_create_is_retired(self):
        self.assertEqual(self.run_cli("create", "qa", "--preset", "qa").returncode, 2)
        self.assertFalse(os.path.exists(self.profiles))

    def test_role_machine_and_override(self):
        cfg_path = os.path.join(self.temp, "routes.json")
        write(cfg_path, json.dumps({
            "machines": {
                "host-a": {"host": "ssh-alias-a"},
                "host-b": {"host": "ssh-alias-b"},
            },
            "roles": {
                "infra": {"default_machine": "host-a", "target_dir": "~/workspace/infra"},
                "qa": {"default_machine": "host-b", "target_dir": "~/workspace/example"},
            },
        }))
        with mock.patch.dict(os.environ, {"AGENTOPS_ROUTE_CONFIG": cfg_path}):
            with mock.patch.object(MODULE.socket, "gethostname", return_value="host-b.local"):
                self.assertEqual(MODULE.executor_host("infra", ""), "ssh-alias-a")
                self.assertEqual(MODULE.executor_host("infra", "local"), "")
                self.assertEqual(MODULE.executor_host("custom", ""), "")
            with mock.patch.object(MODULE.socket, "gethostname", return_value="host-a"):
                self.assertEqual(MODULE.executor_host("infra", ""), "")
                self.assertEqual(MODULE.executor_host("qa", ""), "ssh-alias-b")

    def test_remote_argv_and_failure_no_local_fallback(self):
        for op in ("exec", "rm", "delete"):
            args = [op, "sample", "--machine", "ssh-alias-a"]
            if op == "exec":
                args += ["--target-dir", "~/a b", "--", "-p", "don't expand $(pwd)"]
            with mock.patch.object(MODULE.subprocess, "call", return_value=255) as call:
                self.assertEqual(MODULE.main(args), 255)
                command = call.call_args[0][0]
                self.assertEqual(command[-2], "ssh-alias-a")
                self.assertEqual(shlex.split(command[-1].split("&& exec ")[1]),
                                 ["ao", "executor", op, "sample", "--machine", "local", *args[4:]])

    def test_declaration_passes_workspace_as_one_argument(self):
        target = os.path.join(self.temp, "worker directory")
        result = subprocess.CompletedProcess([], 0, '{"route_id":"rr_test"}')
        with mock.patch.object(MODULE.subprocess, "run", return_value=result) as run:
            MODULE.declare_executor_role("science", "synthetic", target)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--executor-cwd") + 1], target)

    def test_exec_builds_direct_command(self):
        target = os.path.join(self.temp, "target")
        os.makedirs(target)
        process = self.run_cli(
            "exec",
            "front-worker",
            "--session",
            "agent-ops-worker-session",
            "--target-dir",
            target,
            "--",
            "--print",
            "hello",
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        record = read_json(self.exec_log)
        args = record["args"]
        self.assertIn("--session-id", args)
        self.assertEqual(
            args[args.index("--session-id") + 1], "agent-ops-worker-session"
        )
        self.assertEqual(args[-2:], ["--print", "hello"])
        self.assertNotIn("--dangerously-skip-permissions", args)
        self.assertEqual(
            os.path.realpath(record["cwd"]),
            os.path.realpath(target),
        )

    def test_legacy_flags_do_not_override_client(self):
        self.env["ANTHROPIC_MODEL"] = "old"
        result = self.run_cli("exec", "test", "--tier", "high", "--",
                              "--model=old", "--effort", "max", "-p", "describe --model")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_exec_does_not_add_model_or_effort(self):
        process = self.run_cli(
            "exec",
            "front-worker",
            "--",
            "--print",
            "hello",
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        args = read_json(self.exec_log)["args"]
        self.assertNotIn("--model", args)
        self.assertNotIn("--effort", args)
        self.assertEqual(args[-2:], ["--print", "hello"])

    def test_remote_exec_forwards_client_selection(self):
        recorded = []
        with mock.patch.object(MODULE.subprocess, "call",
                               side_effect=lambda v, **k: recorded.append(v) or 0):
            args = MODULE.parse_cli_args(
                MODULE.build_parser(),
                ["exec", "researcher", "--machine", "ssh-alias-a",
                 "--client", "agy", "--", "--print", "hi"],
            )
            self.assertEqual(MODULE.remote_executor("ssh-alias-a", args), 0)
        command = recorded[0][-1]
        self.assertIn("--client agy", command)

    def test_exec_agy_builds_sandbox_free_command(self):
        target = os.path.join(self.temp, "agy-target")
        os.makedirs(target)
        process = self.run_cli(
            "exec",
            "researcher",
            "--machine",
            "local",
            "--client",
            "agy",
            "--session",
            "agy-session-1",
            "--target-dir",
            target,
            "--",
            "--print",
            "hello",
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        record = read_json(self.agy_log)
        self.assertEqual(
            record["args"],
            ["--conversation", "agy-session-1",
             "--dangerously-skip-permissions", "--print", "hello"],
        )
        self.assertEqual(os.path.realpath(record["cwd"]),
                         os.path.realpath(target))

    def test_exec_agy_new_session_uses_json_and_declares_real_id(self):
        target = os.path.join(self.temp, "agy-new")
        os.makedirs(target)
        fake_agy = os.path.join(self.temp, "fake-agy-json")
        write(fake_agy, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            f"open({self.agy_log!r}, 'w').write(json.dumps({{'args': sys.argv[1:]}}))\n"
            "print(json.dumps({'conversation_id': 'real-agy-conv-42', 'result': 'ok'}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "agy",
             "--model", "gemini-helium", "--target-dir", target, "--", "-p", "hi"],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_AGY_BIN": fake_agy, "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role", return_value="rr_real") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        recorded = read_json(self.agy_log)["args"]
        self.assertNotIn("--conversation", recorded)
        self.assertIn("--output-format", recorded)
        self.assertEqual(recorded[recorded.index("--output-format") + 1], "json")
        self.assertEqual(recorded[recorded.index("--model") + 1], "gemini-helium")
        declare.assert_called_once_with("researcher", "real-agy-conv-42", os.path.abspath(target), "agy")

    def test_exec_agy_nonzero_exit_does_not_declare_route(self):
        target = os.path.join(self.temp, "agy-fail")
        os.makedirs(target)
        fake_agy = os.path.join(self.temp, "fake-agy-fail")
        write(fake_agy, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "print(json.dumps({'conversation_id': 'should-not-register'}))\n"
            "sys.exit(3)\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "agy",
             "--target-dir", target, "--", "-p", "hi"],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_AGY_BIN": fake_agy, "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 3)
        declare.assert_not_called()

    def test_exec_agy_missing_session_id_does_not_declare_route(self):
        target = os.path.join(self.temp, "agy-noid")
        os.makedirs(target)
        fake_agy = os.path.join(self.temp, "fake-agy-noid")
        write(fake_agy, (
            "#!/usr/bin/env python3\n"
            "import json\n"
            "print(json.dumps({'result': 'no session id'}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "agy",
             "--target-dir", target, "--", "--print", "hi"],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_AGY_BIN": fake_agy, "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 1)
        declare.assert_not_called()

    def test_exec_agy_long_running_without_session_does_not_declare_route(self):
        target = os.path.join(self.temp, "agy-long")
        os.makedirs(target)
        fake_agy = os.path.join(self.temp, "fake-agy-long")
        write(fake_agy, "#!/bin/sh\nsleep 0.4\n", 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "agy",
             "--target-dir", target],
        )
        with mock.patch.dict(os.environ, {
            "AGENTOPS_AGY_BIN": fake_agy,
            "AGENTOPS_EXECUTOR_HOME": self.executor_home,
            "AGENTOPS_EXECUTOR_TIMEOUT": "0.1",
        }), mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        declare.assert_not_called()

    def test_exec_agy_explicit_session_resumes_with_model(self):
        target = os.path.join(self.temp, "agy-resume")
        os.makedirs(target)
        fake_agy = os.path.join(self.temp, "fake-agy-resume")
        write(fake_agy, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            f"open({self.agy_log!r}, 'w').write(json.dumps({{'args': sys.argv[1:]}}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "agy",
             "--session", "agy-real-123", "--model", "gemini-helium",
             "--target-dir", target, "--", "-p", "continue"],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_AGY_BIN": fake_agy, "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        recorded = read_json(self.agy_log)["args"]
        self.assertEqual(
            recorded,
            ["--conversation", "agy-real-123", "--dangerously-skip-permissions",
             "--model", "gemini-helium", "-p", "continue"],
        )
        self.assertNotIn("--output-format", recorded)
        declare.assert_not_called()

    def test_exec_agy_prompt_option_allows_ao_flags_after_p(self):
        target = os.path.join(self.temp, "agy-prompt")
        os.makedirs(target)
        fake_agy = os.path.join(self.temp, "fake-agy-prompt")
        write(fake_agy, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            f"open({self.agy_log!r}, 'w').write(json.dumps({{'args': sys.argv[1:]}}))\n"
            "print(json.dumps({'conversation_id': 'real-agy-prompt-1'}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "-p", "hello", "--client", "agy",
             "--model", "gemini-helium", "--target-dir", target],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_AGY_BIN": fake_agy, "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role", return_value="rr_prompt") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        recorded = read_json(self.agy_log)["args"]
        self.assertEqual(
            recorded,
            ["--dangerously-skip-permissions", "--model", "gemini-helium",
             "--output-format", "json", "-p", "hello"],
        )
        declare.assert_called_once_with("researcher", "real-agy-prompt-1", os.path.abspath(target), "agy")

    def test_exec_agy_rejects_continue_flag(self):
        target = os.path.join(self.temp, "agy-continue")
        os.makedirs(target)
        for flag in ("-c", "--continue"):
            args = MODULE.parse_cli_args(
                MODULE.build_parser(),
                ["exec", "researcher", "--client", "agy", "--target-dir", target, "--", flag],
            )
            with self.assertRaises(MODULE.ExecutorError) as ctx:
                MODULE.command_exec(args)
            self.assertIn("-c/--continue", str(ctx.exception))

    def test_exec_opencode_new_session_uses_json_and_declares_real_id(self):
        target = os.path.join(self.temp, "oc-new")
        os.makedirs(target)
        fake_oc = os.path.join(self.temp, "fake-opencode-json")
        write(fake_oc, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            f"open({self.oc_log!r}, 'w').write(json.dumps({{'args': sys.argv[1:]}}))\n"
            "print(json.dumps({'type': 'step_start', 'sessionID': 'ses_real_oc_42', 'part': {'type': 'step-start'}}))\n"
            "print(json.dumps({'type': 'text', 'sessionID': 'ses_real_oc_42', 'part': {'type': 'text', 'text': 'ok'}}))\n"
            "print(json.dumps({'type': 'step_finish', 'sessionID': 'ses_real_oc_42', 'part': {'type': 'step-finish'}}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "opencode",
             "--model", "example-provider/sample-model", "--target-dir", target,
             "-p", "hi"],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_OPENCODE_BIN": fake_oc,
                                          "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role", return_value="rr_oc") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        recorded = read_json(self.oc_log)["args"]
        self.assertEqual(recorded, [
            "run", "--model", "example-provider/sample-model",
            "--format", "json", "--auto", "hi",
        ])
        declare.assert_called_once_with(
            "researcher", "ses_real_oc_42", os.path.abspath(target), "opencode"
        )
        self.assertEqual(read_json(os.path.join(
            self.executor_home, "instances", "researcher.json"
        )), {"route_id": "rr_oc"})

    def test_exec_opencode_nonzero_exit_does_not_declare_route(self):
        target = os.path.join(self.temp, "oc-fail")
        os.makedirs(target)
        fake_oc = os.path.join(self.temp, "fake-opencode-fail")
        write(fake_oc, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "print(json.dumps({'type': 'step_start', 'sessionID': 'ses_should_not_register'}))\n"
            "sys.exit(4)\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "opencode",
             "--target-dir", target, "-p", "hi"],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_OPENCODE_BIN": fake_oc,
                                          "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 4)
        declare.assert_not_called()

    def test_exec_opencode_missing_session_id_does_not_declare_route(self):
        target = os.path.join(self.temp, "oc-noid")
        os.makedirs(target)
        fake_oc = os.path.join(self.temp, "fake-opencode-noid")
        write(fake_oc, (
            "#!/usr/bin/env python3\n"
            "import json\n"
            "print(json.dumps({'error': {'type': 'unknown', 'message': 'failed'}, 'content': []}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "opencode",
             "--target-dir", target, "-p", "hi"],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_OPENCODE_BIN": fake_oc,
                                          "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 1)
        declare.assert_not_called()

    def test_exec_opencode_explicit_session_resumes_with_model(self):
        target = os.path.join(self.temp, "oc-resume")
        os.makedirs(target)
        fake_oc = os.path.join(self.temp, "fake-opencode-resume")
        write(fake_oc, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            f"open({self.oc_log!r}, 'w').write(json.dumps({{'args': sys.argv[1:]}}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "opencode",
             "--session", "ses_existing_1", "--model", "example-provider/sample-model",
             "--target-dir", target, "--", "-p", "continue"],
        )
        with mock.patch.dict(os.environ, {"AGENTOPS_OPENCODE_BIN": fake_oc,
                                          "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        recorded = read_json(self.oc_log)["args"]
        self.assertEqual(recorded, [
            "run", "--session", "ses_existing_1",
            "--model", "example-provider/sample-model", "--format", "json",
            "--auto", "continue",
        ])
        declare.assert_not_called()

    def test_exec_route_id_resumes_opencode_without_redeclaring(self):
        target = os.path.join(self.temp, "oc-route-resume")
        os.makedirs(target)
        fake_oc = os.path.join(self.temp, "fake-opencode-route")
        write(fake_oc, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            f"open({self.oc_log!r}, 'w').write(json.dumps({{'args': sys.argv[1:]}}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--route-id", "rr_oc_1", "-p", "follow up"],
        )
        resolved = {"role": "researcher", "route_id": "rr_oc_1",
                    "session": "ses_secret_oc_1", "client": "opencode",
                    "executor_cwd": target}
        with mock.patch.dict(os.environ, {"AGENTOPS_OPENCODE_BIN": fake_oc,
                                          "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "resolve_route_session", return_value=resolved) as resolve, \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        resolve.assert_called_once_with("researcher", "rr_oc_1")
        declare.assert_not_called()
        recorded = read_json(self.oc_log)["args"]
        self.assertEqual(recorded[:2], ["run", "--session"])
        self.assertEqual(recorded[2], "ses_secret_oc_1")
        self.assertEqual(recorded[-1], "follow up")

    def test_exec_opencode_uses_route_config_binary(self):
        target = os.path.join(self.temp, "oc-config")
        os.makedirs(target)
        fake_oc = os.path.join(self.temp, "configured-opencode")
        write(fake_oc, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            f"open({self.oc_log!r}, 'w').write(json.dumps({{'args': sys.argv[1:]}}))\n"
            "print(json.dumps({'type': 'step_start', 'sessionID': 'ses_cfg_1'}))\n"
        ), 0o700)
        cfg_path = os.path.join(self.temp, "routes.json")
        write(cfg_path, json.dumps({"opencode_bin": fake_oc}))
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--machine", "local", "--client", "opencode",
             "--target-dir", target, "-p", "hi"],
        )
        env = {key: value for key, value in os.environ.items()
               if key != "AGENTOPS_OPENCODE_BIN"}
        env.update(AGENTOPS_ROUTE_CONFIG=cfg_path,
                   AGENTOPS_EXECUTOR_HOME=self.executor_home)
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(MODULE, "declare_executor_role", return_value="rr_cfg"):
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        self.assertEqual(read_json(self.oc_log)["args"], ["run", "--format", "json", "--auto", "hi"])

    def test_declaration_for_opencode_omits_executor_flags(self):
        target = os.path.join(self.temp, "oc directory")
        result = subprocess.CompletedProcess([], 0, '{"route_id":"rr_opencode"}')
        with mock.patch.object(MODULE.subprocess, "run", return_value=result) as run:
            route = MODULE.declare_executor_role("researcher", "synthetic",
                                                 target, client="opencode")
        args = run.call_args.args[0]
        self.assertEqual(route, "rr_opencode")
        self.assertEqual(args[args.index("--client") + 1], "opencode")
        self.assertNotIn("--executor", args)
        self.assertNotIn("--executor-cwd", args)

    def test_exec_opencode_help_lists_client(self):
        parser = MODULE.build_parser()
        execute = parser._subparsers._group_actions[0].choices["exec"]
        self.assertIn("opencode", execute._option_string_actions["--client"].choices)
        help_process = subprocess.run(
            [sys.executable, EXECUTOR, "--help"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(help_process.returncode, 0)
        self.assertIn("claude|agy|opencode", help_process.stdout)

    def test_exec_route_id_resumes_claude_without_redeclaring(self):
        target = os.path.join(self.temp, "claude-route-resume")
        os.makedirs(target)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "devops", "--route-id", "rr_claude_1", "-p", "follow up"],
        )
        resolved = {"role": "devops", "route_id": "rr_claude_1",
                    "session": "sess-secret-1", "client": "claude-code",
                    "executor_cwd": target}
        with mock.patch.dict(os.environ, {"AGENTOPS_CLAUDE_BIN": self.claude,
                                          "AGENTOPS_EXECUTOR_HOME": self.executor_home,
                                          "FAKE_CLAUDE_EXEC_LOG": self.exec_log}), \
                mock.patch.object(MODULE, "resolve_route_session", return_value=resolved) as resolve, \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        resolve.assert_called_once_with("devops", "rr_claude_1")
        declare.assert_not_called()
        recorded = read_json(self.exec_log)
        self.assertIn("--resume", recorded["args"])
        self.assertEqual(recorded["args"][recorded["args"].index("--resume") + 1], "sess-secret-1")
        self.assertNotIn("--session-id", recorded["args"])
        self.assertEqual(os.path.realpath(recorded["cwd"]), os.path.realpath(target))

    def test_exec_route_id_resumes_agy_and_rejects_session_combo(self):
        target = os.path.join(self.temp, "agy-route-resume")
        os.makedirs(target)
        fake_agy = os.path.join(self.temp, "fake-agy-route")
        write(fake_agy, (
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            f"open({self.agy_log!r}, 'w').write(json.dumps({{'args': sys.argv[1:]}}))\n"
        ), 0o700)
        args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--route-id", "rr_agy_1", "-p", "follow up"],
        )
        resolved = {"role": "researcher", "route_id": "rr_agy_1",
                    "session": "agy-secret-1", "client": "agy",
                    "executor_cwd": target}
        with mock.patch.dict(os.environ, {"AGENTOPS_AGY_BIN": fake_agy, "AGENTOPS_EXECUTOR_HOME": self.executor_home}), \
                mock.patch.object(MODULE, "resolve_route_session", return_value=resolved), \
                mock.patch.object(MODULE, "declare_executor_role") as declare:
            rc = MODULE.command_exec(args)
        self.assertEqual(rc, 0)
        declare.assert_not_called()
        recorded = read_json(self.agy_log)["args"]
        self.assertEqual(recorded[:2], ["--conversation", "agy-secret-1"])
        self.assertNotIn("--output-format", recorded)

        bad_args = MODULE.parse_cli_args(
            MODULE.build_parser(),
            ["exec", "researcher", "--route-id", "rr_agy_1", "--session", "s1"],
        )
        with self.assertRaises(MODULE.ExecutorError) as ctx:
            MODULE.command_exec(bad_args)
        self.assertIn("cannot combine --session and --route-id", str(ctx.exception))

    def test_declaration_for_agy_omits_executor_flags(self):
        target = os.path.join(self.temp, "agy directory")
        result = subprocess.CompletedProcess([], 0, '{"route_id":"rr_agy"}')
        with mock.patch.object(MODULE.subprocess, "run", return_value=result) as run:
            route = MODULE.declare_executor_role("researcher", "synthetic",
                                                 target, client="agy")
        args = run.call_args.args[0]
        self.assertEqual(route, "rr_agy")
        self.assertEqual(args[args.index("--client") + 1], "agy")
        self.assertNotIn("--executor", args)
        self.assertNotIn("--executor-cwd", args)

    def test_declaration_for_claude_keeps_executor_flags(self):
        target = os.path.join(self.temp, "claude directory")
        result = subprocess.CompletedProcess([], 0, '{"route_id":"rr_claude"}')
        with mock.patch.object(MODULE.subprocess, "run", return_value=result) as run:
            MODULE.declare_executor_role("qa", "synthetic", target)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--client") + 1], "claude-code")
        self.assertIn("--executor", args)

    def test_role_has_default_target_directory(self):
        cfg_path = os.path.join(self.temp, "routes-dir.json")
        write(cfg_path, json.dumps({
            "roles": {"qa": {"target_dir": "~/workspace/example"}},
        }))
        with mock.patch.dict(os.environ, {"AGENTOPS_ROUTE_CONFIG": cfg_path}):
            self.assertEqual(
                MODULE.role_target_dir("qa"), "~/workspace/example"
            )
            self.assertEqual(MODULE.role_target_dir("unknown"), "")

    def test_remove_local_instance_preserves_preset_and_history(self):
        os.mkdir(os.path.join(self.temp, ".beads"))
        shutil.copytree(os.path.join(ROOT, "scripts"), os.path.join(self.temp, "scripts"))
        self.env.update(AGENTOPS_ROLE="authority",
                        AGENTOPS_AO_BIN=os.path.join(self.temp, "scripts", "agentops_bd.sh"),
                        AGENTOPS_ROUTE_VAULT=os.path.join(self.temp, "vault.json"),
                        AGENTOPS_EXECUTOR_TIMEOUT="0.1", AGENTOPS_ACTOR="executor-test")
        write(self.claude, "#!/bin/sh\nexec sleep 30\n", 0o700)
        record = os.path.join(self.executor_home, "instances", "qa.json")
        with subprocess.Popen([sys.executable, EXECUTOR, "exec", "qa", "--machine", "local",
                               "--target-dir", self.temp], env=self.env) as child:
            try:
                for _ in range(100):
                    if os.path.exists(record) or child.poll() is not None:
                        break
                    time.sleep(0.05)
                self.assertTrue(os.path.exists(record))
                result = self.run_cli("rm", "qa", "--machine", "local")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("route_removed", result.stdout)
                child.wait(timeout=3)
                self.assertFalse(os.path.exists(record))
                role = read_json(self.env["AGENTOPS_ROUTE_VAULT"])["role_routes"]["qa"]
                self.assertNotIn("current", role)
                self.assertEqual(len(role["history"]), 1)
                self.assertIn("No local", self.run_cli("delete", "qa", "--machine", "local").stdout)
            finally:
                if child.poll() is None:
                    child.terminate()

    def test_wrapper_routes_without_actor_or_ssh(self):
        env = self.env.copy()
        env.pop("AGENTOPS_ACTOR", None)
        env["AGENTOPS_ROLE"] = "client"
        env["AGENTOPS_CONFIG"] = os.path.join(self.temp, "missing.conf")
        env["AGENTOPS_SSH_HOST"] = "must-not-be-used.invalid"
        env["AGENTOPS_PYTHON_BIN"] = sys.executable
        process = subprocess.run(
            [WRAPPER, "executor", "--help"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("exec", process.stdout)
        self.assertNotIn("create", process.stdout)
        self.assertNotIn("profile", process.stdout)

        help_process = subprocess.run(
            [WRAPPER, "--help"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_process.returncode, 0, help_process.stderr)
        self.assertIn("executor exec <role>", help_process.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
