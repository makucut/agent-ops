#!/usr/bin/env python3
"""Launch Claude Code directly for an Agent Ops role."""

import argparse
import copy
import fcntl
from contextlib import contextmanager
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
import socket
import time
from datetime import datetime, timezone

from agentops_worker_tiers import claude_launch_args

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
DEFAULT_HOME = os.path.expanduser("~/.local/share/agent-ops/executor")
DEFAULT_PRESETS = os.path.join(ROOT, "config", "executor-presets.json")
DEFAULT_TIMEOUT = 30.0
DEFAULT_AUTH_SETTINGS = os.path.expanduser("~/.claude/settings.json")
AUTH_ENV_KEYS = (
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_CUSTOM_HEADERS",
    "API_TIMEOUT_MS",
)
INVENTORY_VERSION = 1
PROFILE_VERSION = 1

ROLE_TARGET_DIRS = {
    "coordinator": "~/makucut-coordinator",
    "pm": "~/makucut-pm",
    "designer": "~/makucut-workspace/design",
    "engine": "~/makucut-workspace/creative-engine",
    "frontend": "~/makucut-workspace/makucut-ui",
    "backend": "~/makucut",
    "qa": "~/makucut-workspace/qa",
    "devops": "~/makucut-release",
    "infra": "~/scripts",
    "researcher": "~/cube/repo-research",
    "agent-ops": "~/agent-ops",
    "keyrotator": "~/keyrotator",
    "makucut-keys": "~/makucut-workspace/makucut-keys",
    "skills": "~/makucut-workspace/skills",
    "community": "~/social-publisher",
}

JWT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]{8,}){2,4}(?![A-Za-z0-9_.-])"
)
URL_SECRET_RE = re.compile(
    r"([?&](?:user[_-]?token|access[_-]?token|token|auth|authorization|api[_-]?key|secret|password)=)[^&#\s]+",
    re.IGNORECASE,
)


def redact_inventory_value(value):
    if isinstance(value, str):
        value = JWT_RE.sub("[redacted]", value)
        return URL_SECRET_RE.sub(r"\1[redacted]", value)
    if isinstance(value, list):
        return [redact_inventory_value(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_inventory_value(item) for key, item in value.items()}
    return value


class ExecutorError(Exception):
    """A user-facing executor command error."""


def text(value):
    return str(value or "").strip()


def now_utc():
    override = text(os.environ.get("AGENTOPS_NOW"))
    if override:
        return override
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def executor_home():
    configured = os.environ.get("AGENTOPS_EXECUTOR_HOME")
    return os.path.abspath(os.path.expanduser(configured or DEFAULT_HOME))


def inventory_path():
    configured = os.environ.get("AGENTOPS_EXECUTOR_INVENTORY")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    return os.path.join(executor_home(), "inventory.json")


def profiles_dir():
    configured = os.environ.get("AGENTOPS_EXECUTOR_PROFILES_DIR")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    return os.path.join(executor_home(), "profiles")


def presets_path():
    configured = os.environ.get("AGENTOPS_EXECUTOR_PRESETS")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    return DEFAULT_PRESETS


def auth_settings_path():
    configured = os.environ.get("AGENTOPS_EXECUTOR_AUTH_SETTINGS")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    return DEFAULT_AUTH_SETTINGS


def command_parts(env_name, default):
    raw = text(os.environ.get(env_name)) or default
    try:
        parts = shlex.split(raw)
    except ValueError as exc:
        raise ExecutorError("%s is not a valid command: %s" % (env_name, exc)) from exc
    if not parts:
        raise ExecutorError("%s must not be empty" % env_name)
    return parts


def npx_command():
    return command_parts("AGENTOPS_NPX_BIN", "npx")


def claude_command():
    return command_parts("AGENTOPS_CLAUDE_BIN", "claude")


def process_timeout():
    raw = text(os.environ.get("AGENTOPS_EXECUTOR_TIMEOUT"))
    if not raw:
        return DEFAULT_TIMEOUT
    try:
        value = float(raw)
    except ValueError as exc:
        raise ExecutorError("AGENTOPS_EXECUTOR_TIMEOUT must be a number") from exc
    if value <= 0:
        raise ExecutorError("AGENTOPS_EXECUTOR_TIMEOUT must be greater than zero")
    return value


def configured_workdir(default):
    configured = os.environ.get("AGENTOPS_EXECUTOR_WORKDIR")
    path = (
        os.path.abspath(os.path.expanduser(configured))
        if configured
        else default
    )
    try:
        os.makedirs(path, mode=0o700, exist_ok=True)
    except OSError as exc:
        raise ExecutorError("cannot create working directory %s: %s" % (path, exc)) from exc
    return path


def role_target_dir(role):
    return ROLE_TARGET_DIRS.get(text(role), "")


def discovery_workdir():
    return configured_workdir(os.path.join(executor_home(), "workspace"))


def read_json_file(path, label):
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
    except OSError as exc:
        raise ExecutorError("cannot read %s %s: %s" % (label, path, exc)) from exc
    except ValueError as exc:
        raise ExecutorError("cannot parse %s %s: %s" % (label, path, exc)) from exc
    return value


def write_json_file(path, value, mode=0o600):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, mode=0o700, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".agentops-executor.",
            delete=False,
        ) as handle:
            temporary = handle.name
            json.dump(value, handle, ensure_ascii=True, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.chmod(temporary, mode)
        os.replace(temporary, path)
    except OSError as exc:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise ExecutorError("cannot write %s: %s" % (path, exc)) from exc


def run_capture(args, label):
    try:
        process = subprocess.run(
            args,
            cwd=discovery_workdir(),
            capture_output=True,
            text=True,
            check=False,
            timeout=process_timeout(),
        )
    except FileNotFoundError as exc:
        raise ExecutorError("%s executable not found: %s" % (label, args[0])) from exc
    except PermissionError as exc:
        raise ExecutorError("%s executable is not runnable: %s" % (label, args[0])) from exc
    except subprocess.TimeoutExpired as exc:
        raise ExecutorError("%s timed out after %.1fs" % (label, process_timeout())) from exc
    if process.returncode != 0:
        detail = text(process.stderr or process.stdout) or "no output"
        raise ExecutorError(
            "%s failed (rc=%d): %s" % (label, process.returncode, detail[:500])
        )
    return process.stdout


def parse_json_output(output, label):
    try:
        return json.loads(output)
    except ValueError as exc:
        raise ExecutorError("%s returned invalid JSON" % label) from exc


def normalize_skills(value):
    if isinstance(value, dict):
        value = value.get("skills")
    if not isinstance(value, list):
        raise ExecutorError("skills inventory must be a JSON list")

    skills = {}
    for item in value:
        if not isinstance(item, dict):
            raise ExecutorError("skills inventory contains a non-object entry")
        name = text(item.get("name"))
        path = text(item.get("path"))
        if not name or not path:
            raise ExecutorError("skills inventory entry is missing name or path")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            raise ExecutorError("skills inventory contains unsafe name: %s" % name)
        if name in skills:
            raise ExecutorError("skills inventory contains duplicate name: %s" % name)
        agents = item.get("agents")
        skills[name] = {
            "name": name,
            "path": os.path.abspath(os.path.expanduser(path)),
            "scope": text(item.get("scope")) or "unknown",
            "agents": [text(agent) for agent in agents] if isinstance(agents, list) else [],
            "status": text(item.get("status")) or "unknown",
            "source": text(item.get("source")) or None,
        }
    return skills


def normalize_plugins(value):
    if isinstance(value, dict):
        value = value.get("plugins")
    if not isinstance(value, list):
        raise ExecutorError("plugin inventory must be a JSON list")

    plugins = {}
    for item in value:
        if not isinstance(item, dict):
            raise ExecutorError("plugin inventory contains a non-object entry")
        plugin_id = text(item.get("id"))
        if not plugin_id:
            raise ExecutorError("plugin inventory entry is missing id")
        if plugin_id in plugins:
            raise ExecutorError("plugin inventory contains duplicate id: %s" % plugin_id)
        install_path = text(item.get("installPath"))
        servers = item.get("mcpServers")
        plugins[plugin_id] = {
            "id": plugin_id,
            "enabled": item.get("enabled") is True,
            "scope": text(item.get("scope")) or "unknown",
            "install_path": (
                os.path.abspath(os.path.expanduser(install_path))
                if install_path
                else None
            ),
            "mcp_servers": servers if isinstance(servers, dict) else {},
        }
    return plugins


def mcp_names_from_list(output):
    names = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("Checking ") or stripped.startswith("No MCP "):
            continue
        match = re.match(r"^([^:\s]+):\s", line)
        if not match:
            continue
        name = match.group(1).strip()
        if name and name not in names:
            names.append(name)
    return names


def normalize_mcp_config(value):
    if not isinstance(value, dict):
        return None
    config = dict(value)
    if not text(config.get("type")):
        if text(config.get("url")):
            config["type"] = "http"
        elif text(config.get("command")):
            config["type"] = "stdio"
    if not text(config.get("type")):
        return None
    return config


def parse_mcp_get(output):
    config = {}
    section = None
    for line in output.splitlines():
        if line.startswith("    "):
            content = line[4:]
            indented = True
        elif line.startswith("  "):
            content = line[2:]
            indented = False
        else:
            continue
        if not content.strip():
            continue

        if indented and section in ("headers", "environment"):
            if section == "environment" and "=" in content:
                key, value = content.split("=", 1)
            elif ":" in content:
                key, value = content.split(":", 1)
            else:
                continue
            key = key.strip()
            if key:
                target = "headers" if section == "headers" else "env"
                config[target][key] = value.strip()
            continue

        key, separator, value = content.partition(":")
        if not separator:
            continue
        key = key.strip()
        value = value.strip()
        lowered = key.lower()
        if lowered == "type":
            config["type"] = value
            section = None
        elif lowered == "command":
            config["command"] = value
            section = None
        elif lowered == "args":
            try:
                config["args"] = shlex.split(value) if value else []
            except ValueError as exc:
                raise ExecutorError("MCP args are not parseable: %s" % exc) from exc
            section = None
        elif lowered == "url":
            config["url"] = value
            section = None
        elif lowered == "headers":
            config["headers"] = {}
            section = "headers"
        elif lowered == "environment":
            config["env"] = {}
            section = "environment"
        else:
            section = None
    return normalize_mcp_config(config)


def discover_mcp(claude, warnings):
    try:
        listing = run_capture(claude + ["mcp", "list"], "Claude MCP list")
    except ExecutorError as exc:
        warnings.append(str(exc))
        return {}

    servers = {}
    for name in mcp_names_from_list(listing):
        try:
            output = run_capture(
                claude + ["mcp", "get", name],
                "Claude MCP get %s" % name,
            )
        except ExecutorError as exc:
            warnings.append(str(exc))
            continue
        try:
            config = parse_mcp_get(output)
        except ExecutorError as exc:
            warnings.append("%s: %s" % (name, exc))
            continue
        if not config:
            warnings.append("MCP server %s has no supported configuration" % name)
            continue
        servers[name] = {
            "name": name,
            "enabled": True,
            "source": "claude",
            "config": config,
        }
    return servers


def add_plugin_mcp_servers(plugins, servers):
    for plugin_id, row in plugins.items():
        plugin_servers = row.get("mcp_servers")
        if not isinstance(plugin_servers, dict):
            continue
        for name, value in plugin_servers.items():
            config = normalize_mcp_config(value)
            if not config:
                continue
            servers.setdefault(
                text(name),
                {
                    "name": text(name),
                    "enabled": row.get("enabled") is True,
                    "source": "plugin:%s" % plugin_id,
                    "config": config,
                },
            )


def refresh_inventory():
    warnings = []
    skills_output = run_capture(
        npx_command() + ["--yes", "skills", "ls", "-g", "-a", "claude-code", "--json"],
        "skills inventory",
    )
    skills = normalize_skills(parse_json_output(skills_output, "skills inventory"))

    claude = claude_command()
    try:
        plugins_output = run_capture(
            claude + ["plugin", "list", "--json"],
            "Claude plugin inventory",
        )
        plugins = normalize_plugins(
            parse_json_output(plugins_output, "Claude plugin inventory")
        )
    except ExecutorError as exc:
        warnings.append(str(exc))
        plugins = {}

    mcp_servers = discover_mcp(claude, warnings)
    add_plugin_mcp_servers(plugins, mcp_servers)

    inventory = {
        "version": INVENTORY_VERSION,
        "generated_at": now_utc(),
        "skills": skills,
        "plugins": plugins,
        "mcp_servers": mcp_servers,
        "warnings": warnings,
    }
    write_json_file(inventory_path(), inventory)
    return inventory


def load_inventory():
    path = inventory_path()
    if not os.path.isfile(path):
        raise ExecutorError(
            "inventory not found: %s (run ao executor inventory refresh)" % path
        )
    value = read_json_file(path, "executor inventory")
    if not isinstance(value, dict):
        raise ExecutorError("executor inventory must be a JSON object")
    for key in ("skills", "plugins", "mcp_servers"):
        if not isinstance(value.get(key), dict):
            raise ExecutorError("executor inventory is missing %s" % key)
    return value


def load_presets():
    path = presets_path()
    value = read_json_file(path, "executor presets")
    if not isinstance(value, dict) or not isinstance(value.get("presets"), dict):
        raise ExecutorError("executor presets must contain a presets object")
    return value


def list_names(preset_id, preset, key):
    value = preset.get(key, [])
    if not isinstance(value, list):
        raise ExecutorError("preset %s field %s must be a list" % (preset_id, key))
    names = []
    for item in value:
        name = text(item)
        if not name:
            raise ExecutorError("preset %s field %s contains an empty value" % (preset_id, key))
        if name in names:
            raise ExecutorError("preset %s field %s contains duplicate %s" % (preset_id, key, name))
        names.append(name)
    return names


def validate_auth(preset_id, value):
    if value is None:
        return {"source": "none"}
    if not isinstance(value, dict):
        raise ExecutorError("preset %s auth must be an object" % preset_id)
    source = text(value.get("source")) or "none"
    if source not in ("none", "default-settings"):
        raise ExecutorError(
            "preset %s has unsupported auth source: %s" % (preset_id, source)
        )
    return {"source": source}


def auth_environment(manifest):
    auth = manifest.get("auth")
    source = text(auth.get("source")) if isinstance(auth, dict) else "none"
    if source == "none":
        return {}
    if source != "default-settings":
        raise ExecutorError("unsupported executor auth source: %s" % source)
    settings = read_json_file(auth_settings_path(), "executor auth settings")
    configured = settings.get("env") if isinstance(settings, dict) else None
    if not isinstance(configured, dict):
        raise ExecutorError(
            "executor auth settings have no env object: %s" % auth_settings_path()
        )
    values = {}
    for key in AUTH_ENV_KEYS:
        value = configured.get(key)
        if value is not None:
            values[key] = str(value)
    if not values.get("ANTHROPIC_AUTH_TOKEN") and not values.get(
        "ANTHROPIC_API_KEY"
    ):
        raise ExecutorError(
            "executor auth settings have no ANTHROPIC_AUTH_TOKEN or ANTHROPIC_API_KEY"
        )
    return values


def validate_preset(preset_id, preset, inventory):
    if not isinstance(preset, dict):
        raise ExecutorError("preset %s must be an object" % preset_id)

    skill_names = list_names(preset_id, preset, "skills")
    plugin_names = list_names(preset_id, preset, "plugins")
    mcp_names = list_names(preset_id, preset, "mcp_servers")

    tools = preset.get("tools")
    if not isinstance(tools, dict):
        raise ExecutorError("preset %s must define explicit tools" % preset_id)
    allow = list_names(preset_id, tools, "allow")
    deny = list_names(preset_id, tools, "deny") if "deny" in tools else []
    if not allow:
        raise ExecutorError("preset %s must allow at least one explicit tool" % preset_id)
    overlap = sorted(set(allow).intersection(deny))
    if overlap:
        raise ExecutorError(
            "preset %s allows and denies the same tool: %s"
            % (preset_id, ", ".join(overlap))
        )

    auth = validate_auth(preset_id, preset.get("auth"))

    selected_skills = []
    for name in skill_names:
        row = inventory["skills"].get(name)
        if not isinstance(row, dict):
            raise ExecutorError("preset %s requires missing skill: %s" % (preset_id, name))
        source = text(row.get("path"))
        if not os.path.isdir(source):
            raise ExecutorError("skill directory is missing for %s: %s" % (name, source))
        if not os.path.isfile(os.path.join(source, "SKILL.md")):
            raise ExecutorError("skill is missing SKILL.md: %s" % source)
        selected_skills.append({"name": name, "source_path": source})

    selected_plugins = []
    for plugin_id in plugin_names:
        row = inventory["plugins"].get(plugin_id)
        if not isinstance(row, dict):
            raise ExecutorError(
                "preset %s requires missing plugin: %s" % (preset_id, plugin_id)
            )
        if row.get("enabled") is not True:
            raise ExecutorError(
                "preset %s requires disabled plugin: %s" % (preset_id, plugin_id)
            )
        install_path = text(row.get("install_path"))
        if not install_path or not os.path.isdir(install_path):
            raise ExecutorError(
                "plugin path is missing for %s: %s" % (plugin_id, install_path or "unknown")
            )
        selected_plugins.append({"id": plugin_id, "path": install_path})

    selected_mcp = []
    for name in mcp_names:
        row = inventory["mcp_servers"].get(name)
        if not isinstance(row, dict):
            raise ExecutorError(
                "preset %s requires missing MCP server: %s" % (preset_id, name)
            )
        if row.get("enabled") is not True:
            raise ExecutorError(
                "preset %s requires disabled MCP server: %s" % (preset_id, name)
            )
        config = normalize_mcp_config(row.get("config"))
        if not config:
            raise ExecutorError(
                "preset %s has no usable MCP config for: %s" % (preset_id, name)
            )
        selected_mcp.append({"name": name, "config": config})

    return {
        "skills": selected_skills,
        "plugins": selected_plugins,
        "mcp_servers": selected_mcp,
        "tools": {"allow": allow, "deny": deny},
        "auth": auth,
    }


def profile_name(value):
    name = text(value)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
        raise ExecutorError(
            "profile name must use letters, digits, dot, underscore or hyphen"
        )
    return name


def profile_path(name):
    return os.path.join(profiles_dir(), profile_name(name))


def write_profile_component(path, value):
    write_json_file(path, value)


def create_profile(name, preset_id, target_dir=""):
    name = profile_name(name)
    inventory = load_inventory()
    presets_data = load_presets()
    presets = presets_data["presets"]
    preset = presets.get(preset_id)
    if not isinstance(preset, dict):
        raise ExecutorError("preset not found: %s" % preset_id)
    selected = validate_preset(preset_id, preset, inventory)

    target_dir = text(target_dir)
    if target_dir:
        target_dir = os.path.abspath(os.path.expanduser(target_dir))
        if not os.path.isdir(target_dir):
            raise ExecutorError("target directory not found: %s" % target_dir)

    destination = profile_path(name)
    if os.path.lexists(destination):
        raise ExecutorError("profile already exists: %s" % destination)

    parent = profiles_dir()
    os.makedirs(parent, mode=0o700, exist_ok=True)
    temporary = tempfile.mkdtemp(prefix=".%s." % name, dir=parent)
    os.chmod(temporary, 0o700)
    try:
        config_dir = os.path.join(temporary, "claude-config")
        skills_dir = os.path.join(config_dir, "skills")
        workspace = os.path.join(temporary, "workspace")
        os.makedirs(skills_dir, mode=0o700)
        os.makedirs(workspace, mode=0o700)

        copied_skills = text(os.environ.get("AGENTOPS_EXECUTOR_COPY_SKILLS"))
        copy_skills = copied_skills in ("1", "true", "yes")
        skills_manifest = []
        for row in selected["skills"]:
            target = os.path.join(skills_dir, row["name"])
            if copy_skills:
                shutil.copytree(row["source_path"], target, symlinks=True)
            else:
                os.symlink(row["source_path"], target)
            skills_manifest.append(
                {
                    "name": row["name"],
                    "source_path": row["source_path"],
                    "path": os.path.join("claude-config", "skills", row["name"]),
                }
            )

        mcp_servers = {row["name"]: row["config"] for row in selected["mcp_servers"]}
        mcp_path = os.path.join(temporary, "mcp.json")
        write_profile_component(mcp_path, {"mcpServers": mcp_servers})

        settings_path = os.path.join(config_dir, "settings.json")
        settings = {
            "permissions": {
                "allow": selected["tools"]["allow"],
                "deny": selected["tools"]["deny"],
            }
        }
        write_profile_component(settings_path, settings)

        manifest = {
            "version": PROFILE_VERSION,
            "name": name,
            "preset": preset_id,
            "description": text(preset.get("description")),
            "created_at": now_utc(),
            "claude_config_dir": "claude-config",
            "mcp_config": "mcp.json",
            "settings": "claude-config/settings.json",
            "workspace": "workspace",
            "default_target_dir": target_dir,
            "skills": skills_manifest,
            "plugins": selected["plugins"],
            "mcp_servers": [
                {"name": row["name"], "source": inventory["mcp_servers"][row["name"]].get("source")}
                for row in selected["mcp_servers"]
            ],
            "tools": selected["tools"],
            "auth": selected["auth"],
        }
        manifest_path = os.path.join(temporary, "manifest.json")
        write_profile_component(manifest_path, manifest)
        os.replace(temporary, destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return destination


def manifest_for(name):
    path = profile_path(name)
    if not os.path.isdir(path):
        raise ExecutorError("profile not found: %s" % path)
    manifest_path = os.path.join(path, "manifest.json")
    manifest = read_json_file(manifest_path, "executor manifest")
    if not isinstance(manifest, dict):
        raise ExecutorError("executor manifest must be a JSON object")
    return path, manifest


def member_path(profile, value):
    relative = text(value)
    if not relative or os.path.isabs(relative):
        raise ExecutorError("profile path must be relative: %s" % (value or "empty"))
    parts = relative.split("/")
    if ".." in parts:
        raise ExecutorError("profile path must not contain ..: %s" % relative)
    return os.path.join(profile, *parts)


def executable_available(parts):
    candidate = parts[0]
    if os.sep in candidate:
        return os.path.isfile(candidate) and os.access(candidate, os.X_OK)
    return shutil.which(candidate) is not None


def diagnose_profile(name):
    checks = []

    def check(label, condition, detail=None):
        checks.append((label, bool(condition), detail))

    try:
        profile, manifest = manifest_for(name)
    except ExecutorError as exc:
        return [("profile and manifest", False, str(exc))]

    check("profile directory", os.path.isdir(profile))
    check(
        "manifest version",
        manifest.get("version") == PROFILE_VERSION,
        "expected %s" % PROFILE_VERSION,
    )
    check("manifest name", text(manifest.get("name")) == profile_name(name))

    try:
        config_dir = member_path(profile, manifest.get("claude_config_dir"))
        mcp_path = member_path(profile, manifest.get("mcp_config"))
        settings_path = member_path(profile, manifest.get("settings"))
        workspace = member_path(profile, manifest.get("workspace"))
        check("Claude config directory", os.path.isdir(config_dir))
        check("neutral workspace", os.path.isdir(workspace))
    except ExecutorError as exc:
        check("profile paths", False, str(exc))
        return checks

    tools = manifest.get("tools")
    settings = None
    if os.path.isfile(settings_path):
        try:
            settings = read_json_file(settings_path, "Claude settings")
        except ExecutorError as exc:
            check("Claude settings", False, str(exc))
    else:
        check("Claude settings", False, "missing %s" % settings_path)
    if isinstance(settings, dict):
        permissions = settings.get("permissions")
        allow = permissions.get("allow") if isinstance(permissions, dict) else None
        deny = permissions.get("deny") if isinstance(permissions, dict) else None
        expected = tools if isinstance(tools, dict) else {}
        check(
            "explicit tool permissions",
            isinstance(allow, list) and bool(allow) and allow == expected.get("allow"),
        )
        check(
            "deny tool permissions",
            isinstance(deny, list) and deny == expected.get("deny", []),
        )

    auth = manifest.get("auth")
    auth_source = text(auth.get("source")) if isinstance(auth, dict) else "none"
    if auth_source == "none":
        check("executor auth", True, "explicit none")
    else:
        try:
            auth_values = auth_environment(manifest)
            has_identity = bool(
                auth_values.get("ANTHROPIC_AUTH_TOKEN")
                or auth_values.get("ANTHROPIC_API_KEY")
            )
            check("executor auth", has_identity, "auth bridge has no identity")
        except ExecutorError as exc:
            check("executor auth", False, str(exc))

    skills = manifest.get("skills")
    if not isinstance(skills, list):
        check("selected skills", False, "manifest skills must be a list")
    else:
        for row in skills:
            if not isinstance(row, dict):
                check("selected skill", False, "skill entry must be an object")
                continue
            skill_name = text(row.get("name")) or "unknown"
            try:
                target = member_path(profile, row.get("path"))
                skill_file = os.path.join(target, "SKILL.md")
                check("skill %s" % skill_name, os.path.isdir(target) and os.path.isfile(skill_file))
            except ExecutorError as exc:
                check("skill %s" % skill_name, False, str(exc))

    mcp_names = []
    mcp_manifest = manifest.get("mcp_servers")
    if isinstance(mcp_manifest, list):
        for row in mcp_manifest:
            if isinstance(row, dict) and text(row.get("name")):
                mcp_names.append(text(row.get("name")))
    if os.path.isfile(mcp_path):
        try:
            mcp_data = read_json_file(mcp_path, "MCP config")
            configured = mcp_data.get("mcpServers") if isinstance(mcp_data, dict) else None
            check("MCP config object", isinstance(configured, dict))
            if isinstance(configured, dict):
                check(
                    "selected MCP server set",
                    sorted(configured) == sorted(mcp_names),
                    "manifest=%s config=%s" % (sorted(mcp_names), sorted(configured)),
                )
                for name in mcp_names:
                    value = configured.get(name)
                    check(
                        "MCP config %s" % name,
                        isinstance(value, dict) and bool(value),
                    )
        except ExecutorError as exc:
            check("MCP config", False, str(exc))
    else:
        check("MCP config", False, "missing %s" % mcp_path)

    plugins = manifest.get("plugins")
    if not isinstance(plugins, list):
        check("selected plugins", False, "manifest plugins must be a list")
    else:
        for row in plugins:
            if not isinstance(row, dict):
                check("selected plugin", False, "plugin entry must be an object")
                continue
            plugin_id = text(row.get("id")) or "unknown"
            check(
                "plugin %s" % plugin_id,
                os.path.isdir(text(row.get("path"))),
                text(row.get("path")),
            )

    claude = claude_command()
    check("Claude executable", executable_available(claude), " ".join(claude))
    return checks


def print_inventory(inventory):
    public = redact_inventory_value(copy.deepcopy(inventory))
    for row in public.get("mcp_servers", {}).values():
        if not isinstance(row, dict):
            continue
        config = row.get("config")
        if not isinstance(config, dict):
            continue
        for section in ("headers", "env"):
            values = config.get(section)
            if isinstance(values, dict):
                config[section] = {
                    key: "[redacted]" for key in values if isinstance(key, str)
                }
    print(json.dumps(public, ensure_ascii=True, indent=2, sort_keys=True))


def print_presets(value):
    presets = value["presets"]
    if not presets:
        print("no executor presets configured")
        return
    for preset_id in sorted(presets):
        preset = presets[preset_id]
        description = text(preset.get("description")) if isinstance(preset, dict) else ""
        print("%s\t%s" % (preset_id, description))


def command_inventory(args):
    if args.inventory_command == "refresh":
        inventory = refresh_inventory()
        print("inventory: %s" % inventory_path())
        print(
            "skills=%d plugins=%d mcp_servers=%d warnings=%d"
            % (
                len(inventory["skills"]),
                len(inventory["plugins"]),
                len(inventory["mcp_servers"]),
                len(inventory["warnings"]),
            )
        )
        for warning in inventory["warnings"]:
            print("warning: %s" % warning, file=sys.stderr)
        return 0
    print_inventory(load_inventory())
    return 0


def command_presets(args):
    value = load_presets()
    if args.json:
        print(json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True))
    else:
        print_presets(value)
    return 0


def command_create(args):
    path = create_profile(args.name, args.preset, args.target_dir)
    print("profile: %s" % path)
    return 0


def command_doctor(args):
    checks = diagnose_profile(args.name)
    errors = 0
    for label, passed, detail in checks:
        suffix = " (%s)" % detail if detail and not passed else ""
        print("%s %s%s" % ("ok" if passed else "FAIL", label, suffix))
        if not passed:
            errors += 1
    if errors:
        print("doctor: %d error(s)" % errors, file=sys.stderr)
        return 1
    print("doctor: ok")
    return 0


def exec_command(profile, manifest):
    config_dir = member_path(profile, manifest.get("claude_config_dir"))
    mcp_path = member_path(profile, manifest.get("mcp_config"))
    settings_path = member_path(profile, manifest.get("settings"))
    workspace = member_path(profile, manifest.get("workspace"))
    command = claude_command() + [
        "--mcp-config",
        mcp_path,
        "--strict-mcp-config",
        "--setting-sources",
        "user",
        "--settings",
        settings_path,
    ]
    for row in manifest.get("plugins") or []:
        if isinstance(row, dict) and text(row.get("path")):
            command.extend(["--plugin-dir", text(row.get("path"))])
    return command, config_dir, workspace


def declare_executor_role(role, session):
    actor = text(os.environ.get("AGENTOPS_ACTOR"))
    if not actor:
        actor = "executor-%s-%s" % (profile_name(role), socket.gethostname())
    ao = os.environ.get("AGENTOPS_AO_BIN", "ao")
    process = subprocess.run(
        [
            ao, "role", "declare", role,
            "--session", session,
            "--client", "claude-code", "--executor",
            "--machine", socket.gethostname(),
        ],
        env={**os.environ, "AGENTOPS_ACTOR": actor},
        capture_output=True,
        text=True,
        check=False,
    )
    if process.returncode != 0:
        detail = (process.stderr or process.stdout or "role declaration failed").strip()
        raise ExecutorError("could not declare role %s: %s" % (role, detail[:500]))

    try:
        route_id = json.loads(process.stdout)["route_id"]
        if not route_id:
            raise ValueError
        return route_id
    except (KeyError, TypeError, ValueError) as exc:
        raise ExecutorError("missing executor route ID") from exc


@contextmanager
def instance_record(role):
    directory = os.path.join(executor_home(), "instances")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    path = os.path.join(directory, profile_name(role).lower() + ".json")
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield path


def command_remove(args):
    with instance_record(args.name) as path:
        if not os.path.isfile(path):
            print("No local executor instance for %s" % args.name)
            return 0
        route = read_json_file(path, "executor instance").get("route_id")
        if not route:
            raise ExecutorError("missing executor route ID")
        result = subprocess.run([
            os.environ.get("AGENTOPS_AO_BIN", "ao"), "role-route", "remove-executor",
            args.name, "--route-id", route, "--machine", socket.gethostname(),
        ], capture_output=True, text=True)
        if result.returncode:
            raise ExecutorError("route removal failed; local instance retained")
        os.unlink(path)
        print("Removed local executor instance for %s" % args.name)
        print(result.stdout.strip())
    return 0


def command_exec(args):
    profile_name(args.name)
    session = text(args.session) or str(uuid.uuid4())
    command = claude_command()
    forwarded = list(args.claude_args)
    forwarded = claude_launch_args(forwarded)
    if forwarded and forwarded[0] == "--":
        forwarded = forwarded[1:]
    has_session_flag = any(
        value in ("--session-id", "--resume", "--continue") or
        value.startswith(("--session-id=", "--resume="))
        for value in forwarded
    )
    if not has_session_flag:
        command.extend(["--session-id", session])
    selected_target = text(args.target_dir) or role_target_dir(args.name)
    workspace = os.path.abspath(os.path.expanduser(selected_target or os.getcwd()))
    if not os.path.isdir(workspace):
        raise ExecutorError("target directory not found: %s" % workspace)

    command = [command[0], "--permission-mode", "auto", *claude_launch_args(command[1:]), *forwarded]
    env = {key: value for key, value in os.environ.items()
           if not (key.startswith(("ANTHROPIC_", "CLAUDE_")) and
                   ("MODEL" in key or "EFFORT" in key))}
    try:
        process = subprocess.Popen(command, cwd=workspace, env=env)
        deadline = time.monotonic() + min(process_timeout(), 5.0)
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        if process.poll() is not None:
            return process.returncode
        try:
            with instance_record(args.name) as path:
                route = declare_executor_role(args.name, session)
                write_json_file(path, {"route_id": route})
                inode = os.stat(path).st_ino
            while True:
                try:
                    return process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    try:
                        if os.stat(path).st_ino != inode:
                            return process.wait()
                    except FileNotFoundError:
                        process.terminate()
                        return process.wait()
        except (ExecutorError, OSError):
            process.terminate()
            process.wait()
            raise
    except FileNotFoundError as exc:
        raise ExecutorError("Claude executable not found: %s" % command[0]) from exc
    except PermissionError as exc:
        raise ExecutorError("Claude executable is not runnable: %s" % command[0]) from exc
    except KeyboardInterrupt:
        return 130


def build_parser():
    parser = argparse.ArgumentParser(
        prog="ao executor",
        description="Launch Claude Code directly for an Agent Ops role.",
    )
    commands = parser.add_subparsers(dest="command", metavar="exec")

    inventory = commands.add_parser("inventory", help=argparse.SUPPRESS)
    inventory_commands = inventory.add_subparsers(dest="inventory_command")
    inventory_commands.add_parser("refresh", help="scan installed resources")
    inventory_commands.add_parser("show", help="print the current inventory")

    presets = commands.add_parser("presets", help=argparse.SUPPRESS)
    preset_commands = presets.add_subparsers(dest="presets_command")
    preset_list = preset_commands.add_parser("list", help="list curated presets")
    preset_list.add_argument("--json", action="store_true", help="print preset JSON")

    create = commands.add_parser("create", help=argparse.SUPPRESS)
    create.add_argument("name")
    create.add_argument("--preset", required=True)
    create.add_argument("--target-dir", help="default project directory for exec")

    doctor = commands.add_parser("doctor", help=argparse.SUPPRESS)
    doctor.add_argument("name")

    remove = commands.add_parser("rm", aliases=["delete"], help="remove a local instance")
    remove.add_argument("name", metavar="role")
    execute = commands.add_parser("exec", help="launch Claude directly")
    execute.add_argument("name")
    execute.add_argument("--target-dir", help="add an explicit target directory")
    execute.add_argument("claude_args", nargs=argparse.REMAINDER)
    return parser


def parse_cli_args(parser, argv):
    if not argv or argv[0] != "exec" or (
        len(argv) > 1 and argv[1] in ("-h", "--help")
    ):
        return parser.parse_args(argv)

    if len(argv) < 2:
        return parser.parse_args(argv)

    args = argparse.Namespace(
        command="exec",
        name=argv[1],
        target_dir=None,
        session=None,
        claude_args=[],
    )
    index = 2
    while index < len(argv):
        value = argv[index]
        if value == "--":
            args.claude_args = list(argv[index + 1 :])
            return args
        if value == "--target-dir":
            if index + 1 >= len(argv):
                raise ExecutorError("--target-dir requires a value")
            args.target_dir = argv[index + 1]
            index += 2
            continue
        if value.startswith("--target-dir="):
            args.target_dir = value.split("=", 1)[1]
            index += 1
            continue
        if value == "--session":
            if index + 1 >= len(argv):
                raise ExecutorError("--session requires a value")
            args.session = argv[index + 1]
            index += 2
            continue
        if value.startswith("--session="):
            args.session = value.split("=", 1)[1]
            index += 1
            continue
        args.claude_args = list(argv[index:])
        return args
    return args


def main(argv=None):
    parser = build_parser()
    values = list(sys.argv[1:] if argv is None else argv)
    if values in (["-h"], ["--help"]):
        print(
            "Usage: ao executor exec <role> [--target-dir <path>] [--] [claude args...]\n"
            "\n"
            "       ao executor rm|delete <role>  Remove only the local instance.\n"
            "Launch Claude in auto mode. The local CC Switch configuration selects\n"
            "the provider and model."
        )
        return 0
    try:
        args = parse_cli_args(parser, values)
    except ExecutorError as exc:
        print("ao executor: %s" % exc, file=sys.stderr)
        return 2
    if not args.command:
        parser.print_help(sys.stderr)
        return 2

    try:
        if args.command == "inventory":
            if not args.inventory_command:
                raise ExecutorError("inventory requires refresh or show")
            return command_inventory(args)
        if args.command == "presets":
            if not args.presets_command:
                raise ExecutorError("presets requires list")
            return command_presets(args)
        if args.command == "create":
            return command_create(args)
        if args.command == "doctor":
            return command_doctor(args)
        if args.command in ("rm", "delete"):
            return command_remove(args)
        if args.command == "exec":
            return command_exec(args)
        raise ExecutorError("unknown executor command: %s" % args.command)
    except ExecutorError as exc:
        print("ao executor: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
