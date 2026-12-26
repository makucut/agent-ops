#!/usr/bin/env python3
"""Launch Claude Code, AGY, or OpenCode CLI directly for an Agent Ops role."""

import argparse
import copy
import fcntl
from contextlib import contextmanager
import json
import os
import re
import shlex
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
INVENTORY_VERSION = 1

ROLE_TARGET_DIRS = {}


def _route_config():
    env_path = text(os.environ.get("AGENTOPS_ROUTE_CONFIG")) or text(os.environ.get("AGENTOPS_ROUTES_CONFIG"))
    candidates = [env_path] if env_path else [
        os.path.expanduser("~/.agents/agentops-routes.json"),
        os.path.join(ROOT, "config", "agentops-routes.json"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return read_json_file(path, "route config")
    return {}


def _configured_machines(config):
    machines = config.get("machines") if isinstance(config, dict) else None
    if isinstance(machines, dict) and machines:
        return machines
    legacy = config.get("ssh") if isinstance(config, dict) else None
    return legacy if isinstance(legacy, dict) else {}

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


def presets_path():
    configured = os.environ.get("AGENTOPS_EXECUTOR_PRESETS")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    return DEFAULT_PRESETS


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


def agy_command():
    return command_parts("AGENTOPS_AGY_BIN", "agy")


def opencode_command():
    configured = text(_route_config().get("opencode_bin"))
    return command_parts("AGENTOPS_OPENCODE_BIN", configured or "opencode")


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
    name = text(role)
    if not name:
        return ""
    roles = _route_config().get("roles")
    if isinstance(roles, dict) and isinstance(roles.get(name), dict):
        return text(roles[name].get("target_dir"))
    return ROLE_TARGET_DIRS.get(name, "")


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


def profile_name(value):
    name = text(value)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
        raise ExecutorError(
            "profile name must use letters, digits, dot, underscore or hyphen"
        )
    return name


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


def resolve_route_session(role, route_id):
    actor = text(os.environ.get("AGENTOPS_ACTOR"))
    if not actor:
        actor = "executor-%s-%s" % (profile_name(role), socket.gethostname())
    ao = os.environ.get("AGENTOPS_AO_BIN") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "agentops_bd.sh"
    )
    process = subprocess.run(
        [ao, "role-route", "resolve-session", role, "--route-id", route_id],
        env={**os.environ, "AGENTOPS_ACTOR": actor},
        capture_output=True,
        text=True,
        check=False,
    )
    if process.returncode != 0:
        detail = (process.stderr or process.stdout or "route resolution failed").strip()
        raise ExecutorError("could not resolve route_id %s for %s: %s" % (route_id, role, detail[:300]))
    try:
        payload = json.loads(process.stdout)
        if not text(payload.get("session")):
            raise ValueError
        return payload
    except (ValueError, TypeError, AttributeError) as exc:
        raise ExecutorError("resolved route is missing session ID") from exc


def declare_executor_role(role, session, workspace, client="claude-code"):
    actor = text(os.environ.get("AGENTOPS_ACTOR"))
    if not actor:
        actor = "executor-%s-%s" % (profile_name(role), socket.gethostname())
    ao = os.environ.get("AGENTOPS_AO_BIN", "ao")
    process = subprocess.run(
        [
            ao, "role", "declare", role,
            "--session", session,
            "--client", client,
            *(["--executor", "--executor-cwd", workspace]
              if client == "claude-code" else []),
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


def executor_host(role, machine):
    config = _route_config()
    local = socket.gethostname().lower().split(".")[0]
    target = machine.lower().removesuffix(".local")
    if not target:
        roles = config.get("roles")
        entry = roles.get(text(role)) if isinstance(roles, dict) else None
        if isinstance(entry, dict):
            target = text(entry.get("default_machine")).lower().removesuffix(".local")
    if target in ("", "local", local):
        return ""
    for name, value in _configured_machines(config).items():
        norm_name = text(name).lower().removesuffix(".local")
        host = text(value.get("host")) if isinstance(value, dict) else text(value)
        if target in (norm_name, host.lower()):
            if norm_name == local:
                return ""
            target = host or norm_name
            break
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", target):
        raise ExecutorError("invalid SSH machine name")
    return target


def remote_executor(host, args):
    values = ["ao", "executor", args.command, args.name, "--machine", "local"]
    tty = False
    if args.command == "exec":
        if args.target_dir:
            values.extend(["--target-dir", args.target_dir])
        if args.session:
            values.extend(["--session", args.session])
        if text(getattr(args, "route_id", "")):
            values.extend(["--route-id", args.route_id])
        if text(getattr(args, "client", "")):
            values.extend(["--client", args.client])
        if text(getattr(args, "model", "")):
            values.extend(["--model", args.model])
        if text(getattr(args, "prompt", "")):
            values.extend(["-p", args.prompt])
        values.extend(["--", *args.client_args])
        tty = sys.stdin.isatty() and not text(getattr(args, "prompt", "")) and not any(
            arg in ("-p", "--print") for arg in args.client_args
        )
    command = 'export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH" && exec '
    return subprocess.call(["ssh", "-t" if tty else "-T", "-o", "BatchMode=yes",
                            "--", host, command + shlex.join(values)])


def agy_conversation_flag(forwarded):
    index = 0
    while index < len(forwarded):
        value = forwarded[index]
        if value in ("--conversation", "--resume", "-r"):
            return text(forwarded[index + 1]) if index + 1 < len(forwarded) else ""
        if value.startswith(("--conversation=", "--resume=")):
            return text(value.split("=", 1)[1])
        index += 1
    return ""


def extract_agy_session_id(raw_text):
    content = (raw_text or "").strip()
    if not content:
        return ""
    candidates = [content] + [line.strip() for line in reversed(content.splitlines()) if line.strip().startswith("{")]
    for item in candidates:
        try:
            payload = json.loads(item)
        except ValueError:
            continue
        if not isinstance(payload, dict):
            continue
        for key in ("conversation_id", "conversationId", "session_id", "sessionId", "id"):
            val = text(payload.get(key))
            if val:
                return val
    return ""


def opencode_session_flag(forwarded):
    index = 0
    while index < len(forwarded):
        value = forwarded[index]
        if value in ("--session", "-s"):
            return text(forwarded[index + 1]) if index + 1 < len(forwarded) else ""
        if value.startswith("--session="):
            return text(value.split("=", 1)[1])
        index += 1
    return ""


def opencode_prompt_args(forwarded):
    """Convert executor -p/--print into the positional prompt used by opencode run."""
    result = []
    index = 0
    while index < len(forwarded):
        value = forwarded[index]
        if value in ("-p", "--print"):
            if index + 1 < len(forwarded):
                result.append(forwarded[index + 1])
                index += 2
                continue
            index += 1
            continue
        if value.startswith("--print="):
            result.append(value.split("=", 1)[1])
            index += 1
            continue
        result.append(value)
        index += 1
    return result


def _opencode_session_from_payload(payload):
    if not isinstance(payload, dict) or payload.get("error"):
        return ""
    for source in (payload, payload.get("part")):
        if not isinstance(source, dict):
            continue
        for key in ("sessionID", "sessionId", "session_id"):
            val = text(source.get(key))
            if val and re.fullmatch(r"[A-Za-z0-9_-]+", val):
                return val
    return ""


def extract_opencode_session_id(raw_text):
    content = (raw_text or "").strip()
    if not content:
        return ""
    for line in content.splitlines():
        candidate = line.strip()
        if not candidate.startswith("{"):
            continue
        try:
            payload = json.loads(candidate)
        except ValueError:
            continue
        found = _opencode_session_from_payload(payload)
        if found:
            return found
    try:
        payload = json.loads(content)
    except ValueError:
        return ""
    return _opencode_session_from_payload(payload)


def command_exec(args):
    profile_name(args.name)
    forwarded = list(args.client_args)
    prompt = text(getattr(args, "prompt", ""))
    if prompt:
        forwarded = ["-p", prompt, *forwarded]
    route_id_arg = text(getattr(args, "route_id", ""))
    if route_id_arg and text(args.session):
        raise ExecutorError("cannot combine --session and --route-id")
    resumed_route = None
    if route_id_arg:
        resumed_route = resolve_route_session(args.name, route_id_arg)
    raw_client = text(getattr(args, "client", ""))
    if not raw_client and resumed_route:
        resolved_client = text(resumed_route.get("client")).lower()
        if resolved_client in ("agy", "antigravity-cli"):
            raw_client = "agy"
        elif resolved_client in ("claude", "claude-code"):
            raw_client = "claude"
        elif resolved_client == "opencode":
            raw_client = "opencode"
    client = (raw_client or "claude").lower()
    model = text(getattr(args, "model", ""))
    if client not in ("claude", "agy", "opencode"):
        raise ExecutorError("unsupported executor client: %s" % client)
    selected_target = (
        text(args.target_dir)
        or (text(resumed_route.get("executor_cwd")) if resumed_route else "")
        or role_target_dir(args.name)
    )
    workspace = os.path.abspath(os.path.expanduser(selected_target or os.getcwd()))
    if not os.path.isdir(workspace):
        raise ExecutorError("target directory not found: %s" % workspace)

    command = (
        claude_command() if client == "claude"
        else agy_command() if client == "agy"
        else opencode_command()
    )
    capture_agy_json = False
    capture_opencode_json = False
    if client == "agy":
        if any(value in ("-c", "--continue") for value in forwarded):
            raise ExecutorError(
                "agy does not support -c/--continue in executor exec; "
                "omit for a new session or pass --session <verified-id> to resume"
            )
        explicit_session = (
            text(resumed_route.get("session")) if resumed_route
            else (text(args.session) or agy_conversation_flag(forwarded))
        )
        session = explicit_session
        model_args = ["--model", model] if model else []
        conv_args = (
            ["--conversation", explicit_session]
            if explicit_session and not agy_conversation_flag(forwarded)
            else []
        )
        is_print = any(value in ("-p", "--print", "--prompt") for value in forwarded)
        has_output_format = any(
            value == "--output-format" or value.startswith("--output-format=")
            for value in forwarded
        )
        format_args = []
        if not explicit_session and is_print and not has_output_format:
            format_args = ["--output-format", "json"]
            capture_agy_json = True
        command.extend([*conv_args, "--dangerously-skip-permissions",
                        *model_args, *format_args, *forwarded])
    elif client == "opencode":
        explicit_session = (
            text(resumed_route.get("session")) if resumed_route
            else (text(args.session) or opencode_session_flag(forwarded))
        )
        session = explicit_session
        model_args = ["--model", model] if model else []
        session_args = (
            ["--session", explicit_session]
            if explicit_session and not opencode_session_flag(forwarded)
            else []
        )
        has_format = any(
            value == "--format" or value.startswith("--format=")
            for value in forwarded
        )
        format_args = [] if has_format else ["--format", "json"]
        auto_args = [] if "--auto" in forwarded else ["--auto"]
        capture_opencode_json = not explicit_session
        command.extend([
            "run", *session_args, *model_args, *format_args, *auto_args,
            *opencode_prompt_args(forwarded),
        ])
    else:
        if resumed_route:
            session = text(resumed_route["session"])
        else:
            session = text(args.session) or str(uuid.uuid4())
        forwarded = claude_launch_args(forwarded)
        if forwarded and forwarded[0] == "--":
            forwarded = forwarded[1:]
        has_session_flag = any(
            value in ("--session-id", "--resume", "--continue") or
            value.startswith(("--session-id=", "--resume="))
            for value in forwarded
        )
        if not has_session_flag:
            command.extend(["--resume", session] if resumed_route else ["--session-id", session])
        model_args = ["--model", model] if model else []
        command = [command[0], "--permission-mode", "auto",
                   *claude_launch_args(command[1:]), *model_args, *forwarded]

    env = {key: value for key, value in os.environ.items()
           if not (key.startswith(("ANTHROPIC_", "CLAUDE_")) and
                   ("MODEL" in key or "EFFORT" in key))}
    try:
        capture_json = capture_agy_json or capture_opencode_json
        if capture_json:
            capture_client = "agy" if capture_agy_json else "opencode"
            process = subprocess.Popen(
                command, cwd=workspace, env=env,
                stdout=subprocess.PIPE, text=True,
            )
            stdout_text, _ = process.communicate()
            if stdout_text:
                sys.stdout.write(stdout_text)
                sys.stdout.flush()
            if process.returncode != 0:
                return process.returncode
            session = (
                extract_agy_session_id(stdout_text) if capture_agy_json
                else extract_opencode_session_id(stdout_text)
            )
            if not session:
                print(
                    "ao executor: %s exited without a verifiable session ID; "
                    "role route not updated" % capture_client,
                    file=sys.stderr,
                )
                return 1
            with instance_record(args.name) as path:
                print(
                    "ao executor: starting a new session for %s (replaces current route); "
                    "use 'ao task send' or '--route-id <id>' to continue an existing session" % args.name,
                    file=sys.stderr,
                )
                route = declare_executor_role(args.name, session, workspace, capture_client)
                write_json_file(path, {"route_id": route})
                print("ao executor: role=%s route_id=%s" % (args.name, route), file=sys.stderr)
            return 0

        if resumed_route:
            print("ao executor: resuming role=%s route_id=%s" % (args.name, route_id_arg), file=sys.stderr)
        process = subprocess.Popen(command, cwd=workspace, env=env)
        deadline = time.monotonic() + min(process_timeout(), 5.0)
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        if process.poll() is not None:
            return process.returncode
        if resumed_route:
            return process.wait()
        if client in ("agy", "opencode") and not session:
            print(
                "ao executor: %s started without a verified session ID; "
                "role route not updated" % client,
                file=sys.stderr,
            )
            return process.wait()
        try:
            with instance_record(args.name) as path:
                if not text(args.session):
                    print(
                        "ao executor: starting a new session for %s (replaces current route); "
                        "use 'ao task send' or '--route-id <id>' to continue an existing session" % args.name,
                        file=sys.stderr,
                    )
                route = declare_executor_role(
                    args.name, session, workspace,
                    "claude-code" if client == "claude" else client)
                write_json_file(path, {"route_id": route})
                print("ao executor: role=%s route_id=%s" % (args.name, route), file=sys.stderr)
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
        raise ExecutorError("executor executable not found: %s" % command[0]) from exc
    except PermissionError as exc:
        raise ExecutorError("executor executable is not runnable: %s" % command[0]) from exc
    except KeyboardInterrupt:
        return 130


def build_parser():
    parser = argparse.ArgumentParser(
        prog="ao executor",
        description="Launch Claude Code, AGY, or OpenCode CLI directly for an Agent Ops role.",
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

    remove = commands.add_parser("rm", aliases=["delete"], help="remove a local instance")
    remove.add_argument("name", metavar="role")
    execute = commands.add_parser("exec", help="launch Claude, AGY, or OpenCode CLI directly")
    execute.add_argument("name", metavar="role", help="role name to launch and declare")
    for sub in (execute, remove):
        sub.add_argument("--machine", default="", help="local or SSH host alias")
    execute.add_argument("--target-dir", help="working directory for the launched CLI")
    execute.add_argument("--session", default="", help="verified existing session ID to resume")
    execute.add_argument("--route-id", default="", help="existing role route ID to resume (no raw session ID needed)")
    execute.add_argument("--client", default="claude", choices=("claude", "agy", "opencode"),
                         help="CLI to launch (default claude)")
    execute.add_argument("--model", default="",
                         help="model name passed through to agy/claude/opencode")
    execute.add_argument("-p", "--print", dest="prompt", default="",
                         help="run a single non-interactive prompt (no -- required)")
    execute.add_argument("client_args", nargs=argparse.REMAINDER,
                         help="arguments after -- (for agy, pass task prompt via -p/--print)")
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
        machine="",
        target_dir=None,
        session=None,
        route_id=None,
        client=None,
        model=None,
        prompt=None,
        client_args=[],
    )
    index = 2
    while index < len(argv):
        value = argv[index]
        if value == "--":
            args.client_args = list(argv[index + 1 :])
            return args
        if value == "--machine" or value.startswith("--machine="):
            if value == "--machine":
                index += 1
                if index >= len(argv):
                    raise ExecutorError("--machine requires a value")
                value = argv[index]
            else:
                value = value.partition("=")[2]
            if not value:
                raise ExecutorError("--machine requires a value")
            args.machine = value
            index += 1
            continue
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
        if value == "--route-id":
            if index + 1 >= len(argv):
                raise ExecutorError("--route-id requires a value")
            args.route_id = argv[index + 1]
            index += 2
            continue
        if value.startswith("--route-id="):
            args.route_id = value.split("=", 1)[1]
            index += 1
            continue
        if value == "--client":
            if index + 1 >= len(argv):
                raise ExecutorError("--client requires a value")
            args.client = argv[index + 1]
            index += 2
            continue
        if value.startswith("--client="):
            args.client = value.split("=", 1)[1]
            index += 1
            continue
        if value == "--model":
            if index + 1 >= len(argv):
                raise ExecutorError("--model requires a value")
            args.model = argv[index + 1]
            index += 2
            continue
        if value.startswith("--model="):
            args.model = value.split("=", 1)[1]
            index += 1
            continue
        if value in ("-p", "--print"):
            if index + 1 >= len(argv):
                raise ExecutorError("%s requires a value" % value)
            args.prompt = argv[index + 1]
            index += 2
            continue
        if value.startswith("--print="):
            args.prompt = value.split("=", 1)[1]
            index += 1
            continue
        args.client_args = list(argv[index:])
        return args
    return args


def main(argv=None):
    parser = build_parser()
    values = list(sys.argv[1:] if argv is None else argv)
    if values in (["-h"], ["--help"]):
        print(
            "Usage: ao executor exec <role> [--machine <host>] [--target-dir <path>] [--route-id <id> | --session <id>] [--client claude|agy|opencode] [--model <name>] [-p|--print <prompt>] [--] [client args...]\n"
            "\n"
            "       ao executor rm|delete <role> [--machine <host>]  Remove only the instance.\n"
            "Launch on the role host. For agy, new sessions do not pass a random --conversation\n"
            "and task prompts must be passed via -p/--print after --. For opencode, new sessions\n"
            "capture the real sessionID from --format json output and declare client=opencode."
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
        if args.command in ("exec", "rm", "delete"):
            host = executor_host(args.name, args.machine)
            if host:
                return remote_executor(host, args)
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
