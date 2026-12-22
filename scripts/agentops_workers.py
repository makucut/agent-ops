#!/usr/bin/env python3
"""Manage machine-local workers and automate dispatch/reply delivery."""

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

from agentops_worker_tiers import (
    claude_launch_args,
    TIERS,
    TierConfigError,
    load_tiers,
    tier_models,
)
import agentops_route_vault as route_vault

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(SCRIPT_DIR)
DEFAULT_AO = os.path.join(SCRIPT_DIR, "agentops_bd.sh")
DEFAULT_WORKERS_CONFIG = os.path.join(ROOT, "config", "agentops-workers.json")
DEFAULT_XDG_WORKERS_CONFIG = os.path.expanduser(
    "~/.config/agent-ops/agentops-workers.json"
)
DEFAULT_XDG_CONFIG = os.path.expanduser("~/.config/agent-ops/agentops.conf")
DEFAULT_TIMEOUT = 120.0
DEFAULT_DISPATCH_TIMEOUT = 300.0
DEFAULT_HEALTH_PATH = os.path.expanduser(
    "~/.local/state/agent-ops/worker-health.json"
)
DEFAULT_CHECK_TIMEOUT = 60.0
DEFAULT_CHECK_TTL = 600.0
DEFAULT_FAILURE_TTL = 60.0
DEFAULT_CHECK_INTERVAL = 2.0


class CommandError(Exception):
    """A user-facing worker, dispatch, or reply error."""


def now_utc():
    override = str(os.environ.get("AGENTOPS_NOW") or "").strip()
    if override:
        return override
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def timeout_from_env(name, default=None):
    raw = str(os.environ.get(name) or "").strip()
    if not raw:
        return DEFAULT_TIMEOUT if default is None else default
    try:
        value = float(raw)
    except ValueError as exc:
        raise CommandError("%s must be a number" % name) from exc
    if value <= 0:
        raise CommandError("%s must be greater than zero" % name)
    return value


def run_ao(ao, args, input_text=None):
    return subprocess.run(
        [ao, *args],
        cwd=ROOT,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
    )


def read_issue(ao, issue_id):
    process = run_ao(ao, ["--readonly", "show", issue_id, "--json"])
    if process.returncode != 0:
        raise CommandError(
            (process.stderr or process.stdout or "ao show failed").strip()[:500]
        )
    try:
        issue = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise CommandError("ao show returned invalid JSON") from exc
    if isinstance(issue, list):
        issue = issue[0] if issue else None
    if not isinstance(issue, dict):
        raise CommandError("ao show returned no issue")
    return issue


def metadata_of(issue):
    metadata = issue.get("metadata") or {}
    if isinstance(metadata, dict):
        return metadata
    if isinstance(metadata, str):
        try:
            parsed = json.loads(metadata)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def text(value):
    return str(value or "").strip()


def parse_worker_signature(signature):
    signature = text(signature)
    if any(character.isspace() for character in signature):
        raise CommandError("worker signature must look like model/client@machine")
    identity, separator, machine = signature.rpartition("@")
    if not separator or not identity or not machine:
        raise CommandError("worker signature must look like model/client@machine")
    model, separator, client = identity.partition("/")
    if not separator or not model or not client:
        raise CommandError("worker signature must look like model/client@machine")
    return model, client, machine


def config_path():
    configured = os.environ.get("AGENTOPS_WORKERS_CONFIG")
    if configured:
        return configured
    if os.path.isfile(DEFAULT_XDG_WORKERS_CONFIG):
        return DEFAULT_XDG_WORKERS_CONFIG
    return DEFAULT_WORKERS_CONFIG


def load_registry(path=None):
    path = path or config_path()
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return {"workers": {}}
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise CommandError("cannot read worker registry %s: %s" % (path, exc)) from exc
    if not isinstance(data, dict):
        raise CommandError("worker registry must contain a workers object")
    if not isinstance(data.get("workers"), dict):
        if isinstance(data.get("tiers"), dict):
            data["workers"] = {}
        else:
            raise CommandError("worker registry must contain a workers object")
    return data


def write_registry(data, path=None):
    path = path or config_path()
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".agentops-workers.",
            delete=False,
        ) as handle:
            temporary = handle.name
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError as exc:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise CommandError("cannot write worker registry %s: %s" % (path, exc)) from exc


def worker_row(signature, command, model, client, machine):
    return {
        "command": text(command),
        "model": text(model),
        "client": text(client),
        "machine": text(machine),
        "profile": "",
        "enabled": True,
        "disabled_reason": None,
        "disabled_at": None,
    }


def health_path():
    return os.path.abspath(
        os.path.expanduser(
            os.environ.get("AGENTOPS_WORKER_HEALTH") or DEFAULT_HEALTH_PATH
        )
    )


def read_health():
    path = health_path()
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return {"version": 1, "entries": {}}
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError) as exc:
        raise CommandError("cannot read worker health %s: %s" % (path, exc)) from exc
    if not isinstance(value, dict) or not isinstance(value.get("entries"), dict):
        raise CommandError("worker health must contain an entries object")
    return value


def write_health(value):
    path = health_path()
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, mode=0o700, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".worker-health.",
            delete=False,
        ) as handle:
            temporary = handle.name
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError as exc:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise CommandError("cannot write worker health %s: %s" % (path, exc)) from exc


def seconds_from_env(name, default):
    raw = text(os.environ.get(name))
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise CommandError("%s must be a number" % name) from exc
    if value < 0:
        raise CommandError("%s must not be negative" % name)
    return value


def parse_time(value):
    raw = text(value)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def health_entry_is_fresh(entry, now):
    checked = parse_time(entry.get("checked_at"))
    if checked is None:
        return False
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    age = (now - checked.astimezone(timezone.utc)).total_seconds()
    ttl = DEFAULT_CHECK_TTL if entry.get("ok") is True else DEFAULT_FAILURE_TTL
    return 0 <= age < ttl


def classify_probe(rc, stdout, stderr):
    combined = (text(stdout) + "\n" + text(stderr)).lower()
    if "429" in combined or "rate limit" in combined or "too many requests" in combined:
        return "rate_limited"
    if "405" in combined or "method not allowed" in combined:
        return "provider_request_failed"
    if "failed to connect" in combined or "invalid_union" in combined:
        return "mcp_unavailable"
    if rc == 124:
        return "timeout"
    if rc != 0:
        return "client_error"
    try:
        payload = json.loads(stdout)
    except ValueError:
        payload = None
    result = ""
    has_result = False
    if isinstance(payload, dict):
        if payload.get("is_error") is True:
            return "execution_error"
        if text(payload.get("subtype")).lower() == "error":
            return "execution_error"
        result = text(payload.get("result"))
        has_result = bool(result) or text(payload.get("stop_reason")) == "end_turn"
    if ("unrecognized_model" in combined or "unrecognized model" in combined) and has_result:
        return "unrecognized_model_warning"
    if "unrecognized_model" in combined or "unrecognized model" in combined:
        return "unrecognized_model"
    if not has_result:
        return "empty_response"
    return "ok"


def claude_command_parts():
    raw = text(os.environ.get("AGENTOPS_CLAUDE_BIN")) or "claude"
    try:
        parts = shlex.split(raw)
    except ValueError as exc:
        raise CommandError("AGENTOPS_CLAUDE_BIN is invalid: %s" % exc) from exc
    if not parts:
        raise CommandError("AGENTOPS_CLAUDE_BIN must not be empty")
    return parts


def probe_model(tier, model):
    started = time.monotonic()
    timeout = seconds_from_env("AGENTOPS_WORKER_CHECK_TIMEOUT", DEFAULT_CHECK_TIMEOUT)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        suffix=".json",
        delete=True,
    ) as mcp_config:
        json.dump({"mcpServers": {}}, mcp_config)
        mcp_config.flush()
        command = claude_command_parts() + [
            "-p",
            "hi",
            "--model",
            model,
            "--effort",
            tier,
            "--output-format",
            "json",
            "--no-session-persistence",
            "--mcp-config",
            mcp_config.name,
            "--strict-mcp-config",
        ]
        rc, stdout, stderr = execute_worker(command, timeout)
    reason = classify_probe(rc, stdout, stderr)
    return {
        "ok": reason in ("ok", "unrecognized_model_warning"),
        "recognized": reason != "unrecognized_model_warning",
        "reason": reason,
        "rc": rc,
        "latency_ms": int((time.monotonic() - started) * 1000),
        "checked_at": now_utc(),
        "output": flat_output(stdout, 500),
        "error": flat_output(stderr, 500),
    }


def check_workers(args, quiet=False):
    try:
        tiers = load_tiers()
    except TierConfigError as exc:
        raise CommandError(str(exc)) from exc
    requested = [text(args.tier).lower()] if text(args.tier) else list(TIERS)
    if any(tier not in TIERS for tier in requested):
        raise CommandError("tier must be one of: %s" % ", ".join(TIERS))
    health = read_health()
    entries = health.setdefault("entries", {})
    interval = seconds_from_env("AGENTOPS_WORKER_CHECK_INTERVAL", DEFAULT_CHECK_INTERVAL)
    probes = 0
    for tier in requested:
        try:
            models = tier_models(tiers, tier)
        except TierConfigError as exc:
            raise CommandError(str(exc)) from exc
        for model in models:
            key = "%s/%s" % (tier, model)
            cached = entries.get(key)
            if not args.no_cache and isinstance(cached, dict) and health_entry_is_fresh(
                cached, datetime.now(timezone.utc)
            ):
                continue
            if probes and interval:
                time.sleep(interval)
            probes += 1
            entries[key] = probe_model(tier, model)
    write_health(health)

    result = {"ok": True, "tiers": {}, "health": str(health_path())}
    for tier in requested:
        rows = []
        for model in tier_models(tiers, tier):
            key = "%s/%s" % (tier, model)
            row = entries[key]
            rows.append(
                {
                    "model": model,
                    "ok": row.get("ok") is True,
                    "recognized": row.get("recognized", True) is not False,
                    "reason": text(row.get("reason")),
                    "cached": not args.no_cache
                    and health_entry_is_fresh(row, datetime.now(timezone.utc)),
                    "checked_at": text(row.get("checked_at")),
                    "latency_ms": row.get("latency_ms", 0),
                }
            )
        tier_ok = any(row["ok"] for row in rows)
        result["ok"] = result["ok"] and tier_ok
        result["tiers"][tier] = {"ok": tier_ok, "models": rows}

    if not quiet:
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            for tier in requested:
                print("%s:" % tier)
                for row in result["tiers"][tier]["models"]:
                    marker = "✓" if row["ok"] else "✗"
                    suffix = " cached" if row["cached"] else ""
                    print(
                        "  %s %s  %s%s"
                        % (marker, row["model"], row["reason"], suffix)
                    )
            print("workers check: %s" % ("ok" if result["ok"] else "failed"))
    return 0 if result["ok"] else 1


def command_workers(args):
    registry = load_registry()
    workers = registry["workers"]

    if args.workers_command == "check":
        return check_workers(args)

    if args.workers_command == "list":
        if not workers:
            print("no workers configured")
            return 0
        for signature, row in workers.items():
            profile = text(row.get("profile"))
            profile_suffix = "  profile=%s" % profile if profile else ""
            if row.get("enabled") is True:
                print("✓ %s%s" % (signature, profile_suffix))
                continue
            reason = text(row.get("disabled_reason"))
            suffix = "  (disabled: %s)" % reason if reason else "  (disabled)"
            print("✗ %s%s%s" % (signature, profile_suffix, suffix))
        return 0

    if args.workers_command == "add":
        if args.signature in workers:
            raise CommandError("worker already exists: %s" % args.signature)
        model, client, machine = parse_worker_signature(args.signature)
        workers[args.signature] = worker_row(
            args.signature,
            args.command,
            args.model or model,
            args.client or client,
            args.machine or machine,
        )
        workers[args.signature]["profile"] = text(args.profile)
        write_registry(registry)
        print("✓ added %s" % args.signature)
        return 0

    signature = args.signature
    if signature not in workers:
        raise CommandError("worker not found: %s" % signature)
    row = workers[signature]
    if args.workers_command == "disable":
        if not text(args.reason):
            raise CommandError("disable requires --reason")
        row["enabled"] = False
        row["disabled_reason"] = text(args.reason)
        row["disabled_at"] = now_utc()
        write_registry(registry)
        print("✗ disabled %s" % signature)
    else:
        row["enabled"] = True
        row["disabled_reason"] = None
        row["disabled_at"] = None
        write_registry(registry)
        print("✓ enabled %s" % signature)
    return 0


def checked_issue(ao, issue_id, closed_message=None):
    issue = read_issue(ao, issue_id)
    if text(issue.get("status")).lower() == "closed":
        raise CommandError(closed_message or ("task is closed: %s" % issue_id))
    return issue


def add_comment(ao, issue_id, body):
    process = run_ao(ao, ["comment", issue_id, "--stdin"], input_text=body)
    if process.returncode != 0:
        raise CommandError(
            (process.stderr or process.stdout or "ao comment failed").strip()[:500]
        )


def update_metadata(ao, issue_id, values, unset=None):
    ao_args = ["update", issue_id]
    for key, value in values.items():
        ao_args.extend(["--set-metadata", "%s=%s" % (key, value)])
    for key in unset or []:
        ao_args.extend(["--unset-metadata", key])
    process = run_ao(ao, ao_args)
    if process.returncode != 0:
        raise CommandError(
            (process.stderr or process.stdout or "ao update failed").strip()[:500]
        )


def store_route(ao, issue_id, role, client, session, machine):
    if not session:
        return ""
    process = run_ao(
        ao,
        [
            "route-vault",
            "store",
            "--task",
            issue_id,
            "--role",
            role,
            "--client",
            client,
            "--session",
            session,
            "--machine",
            machine,
            "--json",
        ],
    )
    if process.returncode != 0:
        raise CommandError(
            (process.stderr or process.stdout or "route-vault store failed").strip()[:500]
        )
    try:
        row = json.loads(process.stdout)
    except ValueError as exc:
        raise CommandError("route-vault store returned invalid JSON") from exc
    route_id_value = text(row.get("route_id")) if isinstance(row, dict) else ""
    if not route_id_value:
        raise CommandError("route-vault store returned no route_id")
    return route_id_value


def resolve_route(ao, metadata, role):
    """Return session route fields without exposing them in CLI output."""
    role_name = text(metadata.get("ownerRole" if role == "coordinator" else "workerRole"))
    if role_name:
        try:
            route = route_vault.get_role_route(role_name) or {}
        except Exception:
            route = {}
        if route:
            return (
                text(route.get("session")),
                text(route.get("client")),
                text(route.get("machine")),
                text(route.get("route_id")),
            )
    route_id_value = text(metadata.get("%s_route_id" % role))
    if route_id_value:
        process = run_ao(
            ao,
            ["route-vault", "get", "--route-id", route_id_value],
        )
        if process.returncode != 0:
            return "", "", "", route_id_value
        try:
            row = json.loads(process.stdout)
        except ValueError:
            return "", "", "", route_id_value
        if not isinstance(row, dict):
            return "", "", "", route_id_value
        return (
            text(row.get("session")),
            text(row.get("client")),
            text(row.get("machine")),
            route_id_value,
        )
    return (
        text(metadata.get("%s_session" % role)),
        text(metadata.get("%s_client" % role)),
        text(metadata.get("%s_machine" % role)),
        "",
    )


def get_worker(registry, signature):
    workers = registry["workers"]
    row = workers.get(signature)
    if not isinstance(row, dict):
        raise CommandError("worker not found in registry: %s" % signature)
    if row.get("enabled") is not True:
        reason = text(row.get("disabled_reason"))
        raise CommandError(
            "worker disabled: %s" % reason if reason else "worker disabled"
        )
    command = text(row.get("command"))
    if not command:
        raise CommandError("worker has no command: %s" % signature)
    return row


def find_profile_worker(registry, profile, machine=""):
    profile = text(profile)
    machine = text(machine)
    matches = []
    for signature, row in registry["workers"].items():
        if not isinstance(row, dict) or row.get("profile") != profile:
            continue
        if row.get("enabled") is not True:
            continue
        if machine and text(row.get("machine")) != machine:
            continue
        matches.append((signature, row))
    if not matches:
        raise CommandError("profile worker not found: %s" % (profile or "empty"))
    if len(matches) > 1:
        names = ", ".join(signature for signature, _ in matches)
        raise CommandError(
            "profile has multiple enabled workers: %s (pass --machine)" % names
        )
    signature, row = matches[0]
    client = text(row.get("client")).lower()
    if client not in ("claude", "claude-code", "claude-profile"):
        raise CommandError("profile worker must use a Claude client: %s" % signature)
    return signature, row


def ensure_tier_model(tier):
    try:
        tiers = load_tiers()
    except TierConfigError as exc:
        raise CommandError(str(exc)) from exc
    try:
        models = tier_models(tiers, tier)
    except TierConfigError as exc:
        raise CommandError(str(exc)) from exc
    check_args = argparse.Namespace(tier=tier, no_cache=False, json=False)
    if check_workers(check_args, quiet=True) != 0:
        raise CommandError("no healthy model for tier: %s" % tier)
    health = read_health()
    now = datetime.now(timezone.utc)
    for model in models:
        entry = health["entries"].get("%s/%s" % (tier, model))
        if (
            isinstance(entry, dict)
            and entry.get("ok") is True
            and health_entry_is_fresh(entry, now)
        ):
            return model
    raise CommandError("no healthy model for tier: %s" % tier)


def tier_model_warning(tier, model):
    try:
        tiers = load_tiers()
        tier_models(tiers, tier)
    except TierConfigError as exc:
        return str(exc)
    if model not in tier_models(tiers, tier):
        return "model %s is not configured for tier %s" % (model, tier)
    return ""


def adapter_family(client="", signature=""):
    client = text(client).lower()
    aliases = {
        "claude-code": "claude",
        "claude-profile": "claude",
        "agy": "antigravity",
        "antigravity-cli": "antigravity",
    }
    family = aliases.get(client, client)
    if family not in ("codex", "opencode", "claude", "antigravity"):
        identity = text(signature).partition("@")[0]
        model, separator, signature_client = identity.rpartition("/")
        candidates = [model, signature_client] if separator else [model]
        for candidate in candidates:
            normalized = aliases.get(text(candidate).lower(), text(candidate).lower())
            if normalized in ("codex", "opencode", "claude", "antigravity"):
                return normalized
    return family


def execution_error(rc, stdout, stderr):
    """Return the user-facing error for a worker response, or an empty string."""
    if rc != 0:
        return flat_output(stderr) or flat_output(stdout) or "no error output"
    try:
        payload = json.loads(stdout)
    except ValueError:
        payload = None
    if isinstance(payload, dict) and (
        payload.get("is_error") is True
        or text(payload.get("subtype")).lower() == "error"
    ):
        return flat_output(payload.get("result") or stdout or stderr or "error response")
    combined = flat_output(stdout).lower()
    if combined.startswith("api error:") or combined.startswith("error:"):
        return flat_output(stdout) or flat_output(stderr)
    return ""


def dispatch_task_kind(issue):
    metadata = metadata_of(issue)
    kind = text(metadata.get("kind")).lower()
    parent = text(metadata.get("parent"))
    if kind == "private":
        print(
            "private task is your own business, can't auto dispatch to another agent"
        )
        return None
    if (not kind or kind == "task") and not parent:
        print(
            "standalone task cannot be auto dispatched; "
            "create a main task and subtask first"
        )
        return None
    if kind == "subtask" or parent:
        return metadata
    raise CommandError("task kind cannot be auto dispatched: %s" % (kind or "unknown"))


def worker_command(
    argv, session, message, tier="", profile="", model="", client=""
):
    parts = shlex.split(argv)
    if not parts:
        raise CommandError("worker command is empty")
    marker = parts.index("--") if "--" in parts else len(parts)
    prefix = parts[:marker]
    suffix = parts[marker:]
    placeholders = [index for index, part in enumerate(prefix) if part == "{session}"]
    if placeholders:
        if session:
            for index in placeholders:
                prefix[index] = session
        else:
            for index in reversed(placeholders):
                prefix.pop(index)
    elif session:
        family = adapter_family(client)
        session_flag = "--conversation" if family == "antigravity" else "--session"
        if session_flag not in prefix and "--session" not in prefix and "--conversation" not in prefix:
            prefix.extend([session_flag, session])
    if tier:
        replaced = [part.replace("{tier}", tier) for part in prefix]
        if replaced != prefix:
            prefix = replaced
        elif "--tier" not in prefix:
            prefix.extend(["--tier", tier])
    if model and "--model" not in prefix:
        prefix.extend(["--model", model])
    if client == "claude":
        parts = claude_launch_args(prefix + suffix)
        if os.path.basename(parts[0]) == "claude":
            parts[1:1] = ["--permission-mode", "auto"]
        return parts + [message]
    return prefix + suffix + [message]


def execute_worker(command_args, timeout):
    try:
        process = subprocess.run(
            command_args,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError:
        return 127, "", "command not found: %s" % command_args[0]
    except PermissionError as exc:
        return 126, "", str(exc)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else (exc.stdout or b"").decode(
            "utf-8", "replace"
        )
        stderr = exc.stderr if isinstance(exc.stderr, str) else (exc.stderr or b"").decode(
            "utf-8", "replace"
        )
        return 124, stdout, stderr or "worker command timed out"
    return process.returncode, process.stdout, process.stderr


def start_worker_async(command_args):
    try:
        process = subprocess.Popen(
            command_args,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except FileNotFoundError:
        raise CommandError("command not found: %s" % command_args[0]) from None
    except PermissionError as exc:
        raise CommandError(str(exc)) from None
    except OSError as exc:
        raise CommandError("could not start worker: %s" % exc) from None
    return process


def flat_output(value, limit=1000):
    value = " ".join(text(value).split())
    if len(value) > limit:
        value = value[:limit] + "..."
    return value


def redact_session(value, session):
    value = text(value)
    if session:
        value = value.replace(text(session), "[redacted]")
    return value


def dispatch_comment(issue_id, metadata, worker, dispatch_info=None):
    owner = text(metadata.get("owner")) or text(metadata.get("coordinator")) or "unknown"
    coordinator = text(metadata.get("coordinator")) or owner
    lines = [
        "```handoff dispatch",
        "task: %s" % issue_id,
        "owner: %s" % owner,
        "coordinator: %s" % coordinator,
        "worker: %s" % worker,
    ]
    for key in ("profile", "tier", "model"):
        value = text((dispatch_info or {}).get(key))
        if value:
            lines.append("worker_%s: %s" % (key, value))
    warning = text((dispatch_info or {}).get("warning"))
    if warning:
        lines.append("warning: %s" % warning)
    optional = (
        "coordinator_actor",
        "project",
        "allow",
        "accept",
    )
    lines.extend(
        "%s: %s" % (key, text(metadata.get(key)))
        for key in optional
        if text(metadata.get(key))
    )
    lines.append("```")
    return "\n".join(lines) + "\n"


def setup_config_path():
    return os.environ.get("AGENTOPS_CONFIG") or DEFAULT_XDG_CONFIG


def setup_workers_path():
    return os.environ.get("AGENTOPS_WORKERS_CONFIG") or DEFAULT_XDG_WORKERS_CONFIG


def prompt(label, default=""):
    try:
        value = input(label)
    except EOFError as exc:
        raise CommandError("interactive input required") from exc
    value = text(value)
    return value or default


def parse_worker_list(value):
    signatures = []
    if not text(value):
        return signatures
    for signature in text(value).split(","):
        if not signature or signature != text(signature):
            raise CommandError("worker signature must look like model/client@machine")
        model, client, machine = parse_worker_signature(signature)
        if signature in signatures:
            raise CommandError("duplicate worker signature: %s" % signature)
        signatures.append((signature, model, client, machine))
    return signatures


def write_setup_config(path, role, ssh_host, remote_repo):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, mode=0o700, exist_ok=True)
    lines = ["# Generated by ao config. Keep this file local.", "role=%s" % role]
    if role == "coordinator":
        lines.extend(
            [
                "ssh_host=%s" % ssh_host,
                "remote_repo=%s" % remote_repo,
            ]
        )
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".agentops-conf.",
            delete=False,
        ) as handle:
            temporary = handle.name
            handle.write("\n".join(lines) + "\n")
            handle.flush()
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError as exc:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise CommandError("cannot write config %s: %s" % (path, exc)) from exc


def setup_worker_command(signature, model, client, supplied, interactive):
    if text(supplied):
        return text(supplied)
    if client.lower() == "opencode":
        return "opencode run --model alibaba-cn/%s" % model
    if interactive:
        command = prompt("  %s → command: " % signature)
        if command:
            return command
    raise CommandError(
        "worker %s needs --command or an interactive command" % signature
    )


def command_config(args):
    conf_path = setup_config_path()
    workers_path = setup_workers_path()
    interactive = not (
        args.role is not None
        or args.workers is not None
        or text(args.ssh_host)
        or text(args.remote_repo)
        or args.worker_command is not None
    )
    interactive = interactive and not args.non_interactive

    if os.path.isfile(conf_path) or os.path.isfile(workers_path):
        if not args.overwrite:
            if not interactive:
                raise CommandError("config already exists; pass --overwrite")
            answer = prompt("overwrite? [y/N]: ").lower()
            if answer != "y":
                print("Setup cancelled.")
                return 0

    if interactive:
        print("Agent Ops setup")
        print("───────────────")
        print()
        print("Role on this machine:")
        print("  1) coordinator (dispatches tasks)")
        print("  2) worker (executes tasks)")
        choice = prompt("Choose [1]: ", "1")
        if choice == "1":
            role = "coordinator"
        elif choice == "2":
            role = "worker"
        else:
            raise CommandError("role must be 1 or 2")
        ssh_host = ""
        remote_repo = "~/agent-ops"
        if role == "coordinator":
            ssh_host = prompt("SSH host for authority (e.g. mac-local): ")
            remote_repo = prompt(
                "Remote repo path on authority (default ~/agent-ops): ",
                "~/agent-ops",
            )
        print()
        print(
            "Available workers (comma-separated, "
            "e.g. opencode/example-model@example.local):"
        )
        workers_value = prompt("> ")
    else:
        role = args.role or "coordinator"
        if role not in ("coordinator", "worker"):
            raise CommandError("role must be coordinator or worker")
        ssh_host = text(args.ssh_host)
        remote_repo = text(args.remote_repo) or "~/agent-ops"
        if role == "coordinator" and not ssh_host:
            raise CommandError("coordinator setup requires --ssh-host")
        workers_value = text(args.workers)

    signatures = parse_worker_list(workers_value)
    supplied_command = text(args.worker_command)
    workers = {}
    if signatures:
        if interactive:
            print()
            print("For each worker, enter the CLI command:")
        for signature, parsed_model, parsed_client, machine in signatures:
            if parsed_client.lower() == "opencode":
                model, client = parsed_model, parsed_client
            elif parsed_model.lower() == "opencode":
                model, client = parsed_client, parsed_model
            else:
                model, client = parsed_model, parsed_client
            if interactive and not supplied_command and client.lower() != "opencode":
                command = setup_worker_command(signature, model, client, "", True)
            else:
                command = setup_worker_command(
                    signature, model, client, supplied_command, interactive
                )
            workers[signature] = worker_row(
                signature, command, model, client, machine
            )

    existing_tiers = None
    if os.path.isfile(workers_path):
        try:
            with open(workers_path, encoding="utf-8") as handle:
                existing = json.load(handle)
            if isinstance(existing, dict) and isinstance(existing.get("tiers"), dict):
                existing_tiers = existing["tiers"]
        except (OSError, ValueError):
            existing_tiers = None

    write_setup_config(conf_path, role, ssh_host, remote_repo)
    registry_data = {"workers": workers}
    if existing_tiers is not None:
        registry_data = {
            "version": 2,
            "tiers": existing_tiers,
            "workers": workers,
        }
    write_registry(registry_data, workers_path)
    print("✓ Written %s" % conf_path)
    print("✓ Written %s" % workers_path)

    workers_check = run_ao(args.ao, ["workers", "list"])
    board_check = run_ao(args.ao, ["board"])
    if workers_check.returncode != 0:
        raise CommandError(
            "workers smoke test failed: %s"
            % (workers_check.stderr or workers_check.stdout).strip()[:500]
        )
    if board_check.returncode != 0:
        raise CommandError(
            "board smoke test failed: %s"
            % (board_check.stderr or board_check.stdout).strip()[:500]
        )

    print("✓ Setup complete. Run `ao workers list` to verify.")
    return 0


def command_dispatch(args):
    ao = args.ao
    if args.timeout is not None and args.timeout <= 0:
        raise CommandError("--timeout must be greater than zero")
    issue = checked_issue(ao, args.issue)
    metadata = dispatch_task_kind(issue)
    if metadata is None:
        return 0

    registry = load_registry()
    worker_arg = text(args.worker)
    profile = text(args.profile)
    tier = text(args.tier).lower()
    if worker_arg and profile:
        raise CommandError("pass --worker or --profile, not both")
    if not worker_arg and not profile:
        raise CommandError("pass --worker or --profile")

    if worker_arg:
        worker_signature = worker_arg
        worker = get_worker(registry, worker_signature)
        profile = profile or text(worker.get("profile"))
    else:
        worker_signature, worker = find_profile_worker(
            registry, profile, text(args.machine)
        )
    parsed_model, client, machine = parse_worker_signature(worker_signature)
    client = text(worker.get("client")) or client
    machine = text(worker.get("machine")) or machine
    if not client or not machine:
        raise CommandError("worker route has no client or machine: %s" % worker_signature)

    requested_model = text(args.model)
    selected_model = ""
    warnings = []
    if adapter_family(client, worker_signature) == "claude":
        tier = ""
    elif requested_model and tier:
        selected_model = requested_model
        model_warning = tier_model_warning(tier, requested_model)
        if model_warning:
            warnings.append(model_warning)
    elif requested_model:
        selected_model = requested_model
    elif tier:
        try:
            selected_model = ensure_tier_model(tier)
        except CommandError as exc:
            try:
                selected_model = tier_models(load_tiers(), tier)[0]
            except TierConfigError as fallback_exc:
                raise CommandError(str(fallback_exc)) from fallback_exc
            warnings.append(
                "%s; using first configured model %s" % (exc, selected_model)
            )
    else:
        selected_model = text(worker.get("model")) or parsed_model

    coordinator_session = text(
        args.coordinator_session or os.environ.get("AGENTOPS_SESSION")
    )
    worker_route_id = store_route(
        ao,
        args.issue,
        "worker",
        client,
        args.session,
        machine,
    )
    coordinator_client = text(os.environ.get("AGENTOPS_CLIENT")) or "codex"
    coordinator_machine = text(os.environ.get("AGENTOPS_MACHINE")) or machine
    coordinator_route_id = store_route(
        ao,
        args.issue,
        "coordinator",
        coordinator_client,
        coordinator_session,
        coordinator_machine,
    )
    metadata_values = {
        "worker": args.worker,
        "worker_client": client,
        "worker_machine": machine,
        "last_dispatch_at": now_utc(),
    }
    if profile:
        metadata_values["worker_profile"] = profile
    if tier:
        metadata_values["worker_tier"] = tier
        metadata_values["worker_model"] = selected_model
    elif selected_model:
        metadata_values["worker_model"] = selected_model
    if worker_route_id:
        metadata_values["worker_route_id"] = worker_route_id
        metadata_values["worker_route_fingerprint"] = worker_route_id[:10] + "..."
    if args.session:
        metadata_values["worker_route_id"] = worker_route_id
    if coordinator_session:
        metadata_values["coordinator_route_id"] = coordinator_route_id
        metadata_values["coordinator_route_fingerprint"] = (
            coordinator_route_id[:10] + "..." if coordinator_route_id else ""
        )
    update_metadata(
        ao,
        args.issue,
        metadata_values,
        unset=["worker_session", "coordinator_session"],
    )
    dispatch_info = {
        "profile": profile,
        "tier": tier,
        "model": selected_model,
    }
    if warnings:
        dispatch_info["warning"] = "; ".join(warnings)
    if not args.session:
        session_warning = "session route missing; worker will start without a resume route"
        warnings.append(session_warning)
        dispatch_info["warning"] = "; ".join(warnings)
        metadata_values["worker_dispatch_warning"] = "; ".join(warnings)
    add_comment(
        ao,
        args.issue,
        dispatch_comment(args.issue, metadata, worker_signature, dispatch_info),
    )

    message = "Task ID: %s. Read the dispatch comment and execute." % args.issue
    command_args = worker_command(
        worker["command"],
        args.session,
        message,
        tier=tier,
        profile=profile,
        model=selected_model,
        client=adapter_family(client, worker_signature),
    )
    if args.run_async:
        start_worker_async(command_args)
        print("dispatched %s to %s asynchronously" % (args.issue, worker_signature))
        return 0

    timeout = (
        args.timeout
        if args.timeout is not None
        else timeout_from_env(
            "AGENTOPS_DISPATCH_TIMEOUT", DEFAULT_DISPATCH_TIMEOUT
        )
    )
    rc, stdout, stderr = execute_worker(command_args, timeout)
    response_error = execution_error(rc, stdout, stderr)
    status = "ok" if rc == 0 and not response_error else "failed"
    result = [
        "dispatch_from: coordinator",
        "dispatch_to: %s" % worker_signature,
        "dispatch_adapter: %s" % (command_args[0] if command_args else "unknown"),
        "dispatch_rc: %d" % rc,
    ]
    if status == "ok":
        result.append("dispatch_output: %s" % (flat_output(stdout) or "no output"))
    else:
        result.append(
            "dispatch_error: %s"
            % redact_session(
                response_error
                or flat_output(stderr)
                or flat_output(stdout)
                or "no error output",
                args.session,
            )
        )
    add_comment(ao, args.issue, "\n".join(result) + "\n")

    if status == "ok":
        print("dispatched %s to %s (rc=0)" % (args.issue, worker_signature))
        return 0
    print(
        "dispatch to %s failed (rc=%d): %s"
        % (
            worker_signature,
            rc,
            redact_session(
                response_error
                or flat_output(stderr)
                or flat_output(stdout)
                or "no error output",
                args.session,
            ),
        ),
        file=sys.stderr,
    )
    return 1


def reply_role(issue, actor):
    metadata = metadata_of(issue)
    owner_role = text(metadata.get("ownerRole"))
    worker_role = text(metadata.get("workerRole"))
    if owner_role or worker_role:
        if actor and actor == owner_role:
            return "coordinator", metadata
        if actor and actor == worker_role:
            return "worker", metadata
        for channel, role_name in (("coordinator", owner_role), ("worker", worker_role)):
            if not role_name:
                continue
            try:
                current = route_vault.get_role_route(role_name) or {}
            except Exception:
                current = {}
            if actor and actor == text(current.get("declared_by")):
                return channel, metadata
    coordinator = text(metadata.get("coordinator"))
    coordinator_actor = text(metadata.get("coordinator_actor"))
    worker = text(metadata.get("worker"))
    worker_actor = text(metadata.get("worker_actor"))
    if actor and actor in (coordinator, coordinator_actor):
        return "coordinator", metadata
    if actor and actor in (worker, worker_actor):
        return "worker", metadata
    if actor and actor == text(issue.get("assignee")):
        return "worker", metadata
    return None, metadata


def reply_comment(
    sender,
    recipient,
    message,
    delivered,
    delivery_rc,
    detail,
    notification_id="",
):
    message_lines = text(message).splitlines()
    if len(message_lines) <= 1:
        message_lines = ["%s" % " ".join(text(message).split())]
    else:
        message_lines = ["|"] + ["  %s" % line for line in message_lines]
    return "\n".join(
        [
            "reply_from: %s" % sender,
            "reply_to: %s" % recipient,
            "reply_to_notification_id: %s" % (notification_id or "none"),
            "message: %s" % "\n".join(message_lines),
            "human-decision: false",
            "delivered: %s" % ("yes" if delivered else "no"),
            "delivery_rc: %s" % ("none" if delivery_rc is None else str(delivery_rc)),
        ]
        + ([detail] if detail else [])
    ) + "\n"


def pending_notification(metadata):
    notification_id = text(metadata.get("pending_notification_id"))
    if not notification_id:
        return None
    return {
        "notification_id": notification_id,
        "from": text(metadata.get("pending_from")),
        "to": text(metadata.get("pending_to")),
        "sent_at": text(metadata.get("pending_sent_at")),
    }


def ack_only(message):
    normalized = " ".join(text(message).lower().split())
    return normalized in ("ack", "acknowledged", "received", "ok") or (
        normalized.startswith(("ack ", "received ")) and len(normalized) < 80
    )


def delivery_target(ao, metadata, sender):
    if sender == "coordinator":
        recipient = "worker"
    else:
        recipient = "coordinator"
    session, client, machine, route_id_value = resolve_route(ao, metadata, recipient)
    signature = text(metadata.get(recipient))
    if not client and signature:
        _, client, _ = parse_worker_signature(signature)
    return (
        recipient,
        session,
        adapter_family(client, metadata.get(recipient)),
        machine,
        route_id_value,
    )


def reply_command(client, session, issue_id):
    """Build the nonblocking wake-up command for a known local client."""
    client = client.lower()
    if client == "opencode":
        binary = os.environ.get("AGENTOPS_OPENCODE_BIN", "opencode")
        return [binary, "run", "--session", session, issue_id]
    if client == "codex":
        binary = os.environ.get("AGENTOPS_CODEX_BIN", "codex")
        return [binary, "queue", "--thread", session, "--message", issue_id]
    if client in ("claude", "claude-code"):
        binary = os.environ.get("AGENTOPS_CLAUDE_BIN", "claude")
        return [binary, "--permission-mode", "auto", "--resume", session, "-p", issue_id]
    if client in ("agy", "antigravity", "antigravity-cli"):
        binary = os.environ.get("AGENTOPS_AGY_BIN", "agy")
        return [binary, "--conversation", session, "--print", issue_id]
    return None


def command_reply(args):
    ao = args.ao
    actor = text(os.environ.get("AGENTOPS_ACTOR"))
    if args.stdin:
        args.message = sys.stdin.read()
        if not text(args.message):
            print("reply: --stdin requires content", file=sys.stderr)
            return 2

    issue = checked_issue(ao, args.issue, "channel closed (task closed)")
    sender, metadata = reply_role(issue, actor)
    if sender is None:
        print("you are not a participant on this task", file=sys.stderr)
        return 1

    if text(metadata.get("communication_state")).lower() == "waiting_human":
        print("reply blocked: task is waiting_human", file=sys.stderr)
        return 1

    lowered = text(args.message).lower()
    if "handoff instruction" in lowered and sender != "coordinator":
        print("reply rejected: only coordinator may write handoff instruction", file=sys.stderr)
        return 1
    if any(marker in lowered for marker in ("handoff result", "handoff release")) and sender != "worker":
        print("reply rejected: only worker may write handoff result or release", file=sys.stderr)
        return 1

    pending = pending_notification(metadata)
    reply_to_notification = text(args.to_notification)
    if pending:
        if pending["to"] != sender:
            print(
                "reply rejected: pending notification is waiting for %s"
                % pending["to"],
                file=sys.stderr,
            )
            return 1
        if reply_to_notification and reply_to_notification != pending["notification_id"]:
            print(
                "reply rejected: notification id does not match pending %s"
                % pending["notification_id"],
                file=sys.stderr,
            )
            return 1
        reply_to_notification = reply_to_notification or pending["notification_id"]

    recipient, _, _, _, _ = delivery_target(ao, metadata, sender)
    if args.session:
        sender_client = text(args.client) or text(metadata.get("%s_client" % sender))
        sender_machine = text(args.machine) or text(metadata.get("%s_machine" % sender))
        if not sender_client or not sender_machine:
            print(
                "reply: --session requires --client and --machine when the route is not registered",
                file=sys.stderr,
            )
            return 1
        sender_route_id = store_route(
            ao,
            args.issue,
            sender,
            sender_client,
            args.session,
            sender_machine,
        )
        update_metadata(
            ao,
            args.issue,
            {
                "%s_route_id" % sender: sender_route_id,
                "%s_route_fingerprint" % sender: sender_route_id[:10] + "...",
            },
            unset=["%s_session" % sender],
        )
        metadata["%s_route_id" % sender] = sender_route_id

    _, recipient_session, recipient_client, _recipient_machine, _recipient_route_id = delivery_target(
        ao, metadata, sender
    )
    delivered = False
    delivery_rc = None
    detail = ""
    if not recipient_session:
        detail = "delivery_note: no %s_session route" % recipient
    else:
        command_args = reply_command(recipient_client, recipient_session, args.issue)
        if not command_args:
            detail = "delivery_note: no adapter for client %s" % (
                recipient_client or "unknown"
            )
        else:
            timeout = timeout_from_env("AGENTOPS_REPLY_TIMEOUT")
            rc, stdout, stderr = execute_worker(command_args, timeout)
            delivery_rc = rc
            delivered = rc == 0
            detail = "delivery_adapter: %s" % (recipient_client or "unknown")
            if not delivered:
                detail = "delivery_error: %s; %s" % (
                    detail,
                    redact_session(
                        flat_output(stderr) or flat_output(stdout) or "no output",
                        recipient_session,
                    ),
                )
    add_comment(
        ao,
        args.issue,
        reply_comment(
            sender,
            recipient,
            args.message,
            delivered,
            delivery_rc,
            detail,
            reply_to_notification,
        ),
    )
    if pending and not ack_only(args.message):
        update_metadata(
            ao,
            args.issue,
            {
                "notification_state": "reply_received",
                "last_reply_notification_id": pending["notification_id"],
                "last_reply_at": now_utc(),
            },
            unset=[
                "pending_notification_id",
                "pending_from",
                "pending_to",
                "pending_sent_at",
            ],
        )
    if delivery_rc is not None and not delivered:
        print("reply recorded, %s delivery failed (rc=%s)" % (recipient_client or "unknown", delivery_rc), file=sys.stderr)
        return 1
    if delivered:
        print("reply recorded and delivered via %s" % (recipient_client or "unknown"))
    else:
        print("reply recorded; recipient will poll the task")
    return 0


def command_authority_route(args):
    if not args.ssh_host or any(ch.isspace() for ch in args.ssh_host):
        raise CommandError("SSH alias must be a non-empty single token")
    try:
        with open(args.config, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError as exc:
        raise CommandError("cannot read config %s: %s" % (args.config, exc))
    if not any(line.startswith("ssh_host=") for line in lines):
        raise CommandError("config has no ssh_host entry: %s" % args.config)
    updated = []
    for line in lines:
        updated.append("ssh_host=" + args.ssh_host if line.startswith("ssh_host=") else line)
    temporary = args.config + ".tmp.%s" % os.getpid()
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write("\n".join(updated) + "\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, args.config)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print("Authority SSH host set to %s" % args.ssh_host)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="agentops-workers")
    subparsers = parser.add_subparsers(dest="command", required=True)

    authority_route = subparsers.add_parser(
        "authority-route", help="set the SSH alias for the authority"
    )
    authority_route.add_argument("ssh_host")
    authority_route.add_argument("--config", default=DEFAULT_XDG_CONFIG)
    authority_route.set_defaults(handler=command_authority_route, command="authority-route")

    workers = subparsers.add_parser("workers", help="manage the local worker registry")
    workers_sub = workers.add_subparsers(dest="workers_command", required=True)
    workers_list = workers_sub.add_parser("list")
    workers_list.set_defaults(handler=command_workers)
    workers_add = workers_sub.add_parser("add")
    workers_add.add_argument("signature")
    workers_add.add_argument("--command", required=True)
    workers_add.add_argument("--model", default="")
    workers_add.add_argument("--client", default="")
    workers_add.add_argument("--machine", default="")
    workers_add.add_argument("--profile", default="")
    workers_add.set_defaults(handler=command_workers)
    workers_check = workers_sub.add_parser("check", help="probe configured Claude models")
    workers_check.add_argument("--tier", choices=TIERS, default="")
    workers_check.add_argument("--json", action="store_true")
    workers_check.add_argument("--no-cache", action="store_true")
    workers_check.set_defaults(handler=command_workers)
    workers_disable = workers_sub.add_parser("disable")
    workers_disable.add_argument("signature")
    workers_disable.add_argument("--reason", default="")
    workers_disable.set_defaults(handler=command_workers)
    workers_enable = workers_sub.add_parser("enable")
    workers_enable.add_argument("signature")
    workers_enable.set_defaults(handler=command_workers)

    config = subparsers.add_parser("config", help="run machine-local setup")
    config.add_argument("--role", default=None)
    config.add_argument("--ssh-host", default="")
    config.add_argument("--remote-repo", default="")
    config.add_argument("--workers", default=None)
    config.add_argument("--command", dest="worker_command", default=None)
    config.add_argument("--overwrite", action="store_true")
    config.add_argument("--non-interactive", action="store_true")
    config.add_argument(
        "--ao",
        default=os.environ.get("AGENTOPS_AO_BIN", DEFAULT_AO),
    )
    config.set_defaults(handler=command_config, command="config")

    dispatch = subparsers.add_parser("dispatch", help="dispatch an existing subtask")
    dispatch.add_argument("issue")
    dispatch.add_argument("--worker", default="")
    dispatch.add_argument("--profile", default="")
    dispatch.add_argument("--tier", choices=TIERS, default="")
    dispatch.add_argument("--model", default="")
    dispatch.add_argument("--machine", default="")
    dispatch.add_argument("--session", default="")
    dispatch.add_argument("--coordinator-session", default="")
    dispatch.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="seconds to wait for the worker (default: 300)",
    )
    dispatch.add_argument(
        "--async",
        dest="run_async",
        action="store_true",
        help="start the worker without waiting for completion",
    )
    dispatch.add_argument(
        "--ao",
        default=os.environ.get("AGENTOPS_AO_BIN", DEFAULT_AO),
    )
    dispatch.set_defaults(handler=command_dispatch)

    reply = subparsers.add_parser("reply", help="send a reply through a task channel")
    reply.add_argument("issue")
    message_group = reply.add_mutually_exclusive_group(required=True)
    message_group.add_argument("--message", "--text", dest="message", help="reply content")
    message_group.add_argument(
        "--stdin",
        action="store_true",
        help="read multiline reply content from stdin",
    )
    reply.add_argument("--session", default="")
    reply.add_argument("--client", default="")
    reply.add_argument("--machine", default="")
    reply.add_argument("--to-notification", default="")
    reply.add_argument(
        "--ao",
        default=os.environ.get("AGENTOPS_AO_BIN", DEFAULT_AO),
    )
    reply.set_defaults(handler=command_reply)
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.handler(args)
    except CommandError as exc:
        print("%s: %s" % (args.command, exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
