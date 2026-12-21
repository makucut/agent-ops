#!/usr/bin/env python3
"""Offline tests for isolated Claude executor profiles."""

import json
import importlib.util
import os
import shutil
import stat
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
        self.npx = os.path.join(self.bin, "npx")
        self.claude = os.path.join(self.bin, "claude")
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

    def write_custom_presets(self):
        tools = {
            "allow": ["Read", "Bash"],
            "deny": ["Bash(git push *)"],
        }
        write_json(
            self.presets,
            {
                "version": 1,
                "presets": {
                    "custom": {
                        "description": "custom",
                        "skills": ["ego-browser"],
                        "plugins": ["playwright@market"],
                        "mcp_servers": ["demo"],
                        "auth": {"source": "default-settings"},
                        "tools": tools,
                    },
                    "missing-skill": {
                        "description": "bad",
                        "skills": ["not-installed"],
                        "plugins": [],
                        "mcp_servers": [],
                        "tools": tools,
                    },
                    "missing-plugin": {
                        "description": "bad",
                        "skills": [],
                        "plugins": ["missing@market"],
                        "mcp_servers": [],
                        "tools": tools,
                    },
                    "disabled-plugin": {
                        "description": "bad",
                        "skills": [],
                        "plugins": ["disabled@market"],
                        "mcp_servers": [],
                        "tools": tools,
                    },
                    "invalid-auth": {
                        "description": "bad",
                        "skills": [],
                        "plugins": [],
                        "mcp_servers": [],
                        "auth": {"source": "not-supported"},
                        "tools": tools,
                    },
                    "missing-mcp": {
                        "description": "bad",
                        "skills": [],
                        "plugins": [],
                        "mcp_servers": ["missing-mcp"],
                        "tools": tools,
                    },
                },
            },
        )

    def create_custom(self, name="front-worker"):
        process = self.run_cli("create", name, "--preset", "custom")
        self.assertEqual(process.returncode, 0, process.stderr or process.stdout)
        return os.path.join(self.profiles, name)

    def test_plan_has_required_sections(self):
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

    def test_preset_validation_fails_closed(self):
        self.refresh()
        self.write_custom_presets()
        for preset, profile in (
            ("not-a-preset", "missing-preset-profile"),
            ("missing-skill", "missing-skill-profile"),
            ("missing-plugin", "missing-plugin-profile"),
            ("disabled-plugin", "disabled-plugin-profile"),
            ("invalid-auth", "invalid-auth-profile"),
            ("missing-mcp", "missing-mcp-profile"),
        ):
            process = self.run_cli("create", profile, "--preset", preset)
            self.assertNotEqual(process.returncode, 0, preset)
            self.assertFalse(os.path.exists(os.path.join(self.profiles, profile)), preset)

    def test_profile_layout_is_isolated(self):
        self.refresh()
        self.write_custom_presets()
        profile = self.create_custom()
        manifest = read_json(os.path.join(profile, "manifest.json"))
        skills_dir = os.path.join(profile, "claude-config", "skills")
        self.assertEqual(os.listdir(skills_dir), ["ego-browser"])
        self.assertTrue(os.path.islink(os.path.join(skills_dir, "ego-browser")))
        self.assertFalse(os.path.exists(os.path.join(skills_dir, "agent-worker")))
        self.assertFalse(os.path.exists(os.path.join(skills_dir, "unrelated")))

        mcp = read_json(os.path.join(profile, "mcp.json"))
        self.assertEqual(list(mcp["mcpServers"]), ["demo"])
        settings = read_json(os.path.join(profile, "claude-config", "settings.json"))
        self.assertEqual(
            settings["permissions"],
            {"allow": ["Read", "Bash"], "deny": ["Bash(git push *)"]},
        )
        self.assertEqual(manifest["plugins"][0]["id"], "playwright@market")
        self.assertFalse(os.path.exists(os.path.join(profile, "claude-config", "hooks")))
        for name in ("manifest.json", "mcp.json", "claude-config/settings.json"):
            mode = stat.S_IMODE(os.stat(os.path.join(profile, name)).st_mode)
            self.assertEqual(mode, 0o600, name)

        duplicate = self.run_cli("create", "front-worker", "--preset", "custom")
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn("already exists", duplicate.stderr)

    def test_doctor_detects_broken_skill(self):
        self.refresh()
        self.write_custom_presets()
        profile = self.create_custom()
        healthy = self.run_cli("doctor", "front-worker")
        self.assertEqual(healthy.returncode, 0, healthy.stderr or healthy.stdout)
        self.assertIn("doctor: ok", healthy.stdout)

        os.unlink(os.path.join(profile, "claude-config", "skills", "ego-browser"))
        broken = self.run_cli("doctor", "front-worker")
        self.assertNotEqual(broken.returncode, 0)
        self.assertIn("FAIL skill ego-browser", broken.stdout)

    def test_doctor_checks_settings_mcp_plugin_and_claude(self):
        self.refresh()
        self.write_custom_presets()

        tools_profile = self.create_custom("doctor-tools")
        write_json(
            os.path.join(tools_profile, "claude-config", "settings.json"),
            {"permissions": {"allow": [], "deny": []}},
        )
        tools = self.run_cli("doctor", "doctor-tools")
        self.assertNotEqual(tools.returncode, 0)
        self.assertIn("FAIL explicit tool permissions", tools.stdout)

        mcp_profile = self.create_custom("doctor-mcp")
        write_json(
            os.path.join(mcp_profile, "mcp.json"),
            {"mcpServers": {}},
        )
        mcp = self.run_cli("doctor", "doctor-mcp")
        self.assertNotEqual(mcp.returncode, 0)
        self.assertIn("FAIL selected MCP server set", mcp.stdout)

        plugin_profile = self.create_custom("doctor-plugin")
        shutil.rmtree(self.plugin_path)
        plugin = self.run_cli("doctor", "doctor-plugin")
        self.assertNotEqual(plugin.returncode, 0)
        self.assertIn("FAIL plugin playwright@market", plugin.stdout)

        self.env["AGENTOPS_CLAUDE_BIN"] = os.path.join(self.bin, "missing-claude")
        claude = self.run_cli("doctor", "doctor-plugin")
        self.assertNotEqual(claude.returncode, 0)
        self.assertIn("FAIL Claude executable", claude.stdout)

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

    def test_create_stores_default_target_directory(self):
        self.refresh()
        self.write_custom_presets()
        target = os.path.join(self.temp, "default-target")
        os.makedirs(target)
        process = self.run_cli(
            "create", "default-target", "--preset", "custom", "--target-dir", target
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        manifest = read_json(os.path.join(self.profiles, "default-target", "manifest.json"))
        self.assertEqual(manifest["default_target_dir"], os.path.abspath(target))

    def test_legacy_flags_do_not_override_client(self):
        self.env["ANTHROPIC_MODEL"] = "old"
        result = self.run_cli("exec", "test", "--tier", "high", "--",
                              "--model=old", "--effort", "max", "-p", "describe --model")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = read_json(self.exec_log)
        self.assertIsNone(record["model"])
        self.assertEqual(record["args"][:2], ["--permission-mode", "auto"])
        self.assertEqual(record["args"][4:], ["-p", "describe --model"])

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

    def test_role_has_default_target_directory(self):
        self.assertEqual(
            MODULE.role_target_dir("qa"), "~/makucut-workspace/qa"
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
        with subprocess.Popen([sys.executable, EXECUTOR, "exec", "qa",
                               "--target-dir", self.temp], env=self.env) as child:
            try:
                for _ in range(100):
                    if os.path.exists(record) or child.poll() is not None:
                        break
                    time.sleep(0.05)
                self.assertTrue(os.path.exists(record))
                result = self.run_cli("rm", "qa")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("route_removed", result.stdout)
                child.wait(timeout=3)
                self.assertFalse(os.path.exists(record))
                role = read_json(self.env["AGENTOPS_ROUTE_VAULT"])["role_routes"]["qa"]
                self.assertNotIn("current", role)
                self.assertEqual(len(role["history"]), 1)
                self.assertTrue(MODULE.role_target_dir("qa"))
                self.assertIn("No local", self.run_cli("delete", "qa").stdout)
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
