#!/usr/bin/env python3
"""Route a task ID to another local or remote agent session.

The message body is deliberately limited to the task ID. Receiving agents use
``ao show`` to read the task and claim it when appropriate.
"""

import argparse
import json
import os
import re
import secrets
import shlex
import socket
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone

import agentops_route_vault as route_vault

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(SCRIPT_DIR)
DEFAULT_AO = os.path.join(SCRIPT_DIR, "agentops_bd.sh")
def default_route_config_path():
    for key in ("AGENTOPS_ROUTE_CONFIG", "AGENTOPS_ROUTES_CONFIG"):
        value = str(os.environ.get(key) or "").strip()
        if value:
            return value
    user_path = os.path.expanduser("~/.agents/agentops-routes.json")
    if os.path.isfile(user_path):
        return user_path
    return os.path.join(ROOT, "config", "agentops-routes.json")


DEFAULT_CONFIG = default_route_config_path()
ROLES = ("coordinator", "worker", "reviewer")

EXIT_NO_ROUTE = 69
EXIT_UNAVAILABLE = 70
EXIT_SESSION = 72
EXIT_REJECTED = 73
EXIT_BOOKKEEPING = 74


DESKTOP_CLIENTS = frozenset({"codex-desktop", "antigravity-desktop", "claude-desktop", "antigravity"})
HEADLESS_CLI_CLIENTS = frozenset({
    "opencode", "claude", "claude-code", "agy", "antigravity-cli",
})
DESKTOP_DELIVERY_HINT = (
    "AO 无法直接投递至桌面端，请由人类转发或用 ao executor 拉起 CLI 会话覆盖角色声明，"
    "勿重复发送"
)
CLI_RUNNING_HINT = (
    "后台 CLI 可能仍在执行（120s 回执窗偏短），请先查任务板，勿盲目重发"
)
CLI_INVALID_SESSION_HINT = (
    "会话无效或属桌面端目录，请用 ao executor 拉起新的 CLI 会话覆盖声明"
)

def adapter_family(client="", signature=""):
    client = str(client or "").strip().lower()
    aliases = {
        "claude-code": "claude",
        "agy": "antigravity",
        "antigravity-cli": "antigravity",
    }
    family = aliases.get(client, client)
    if family not in ("codex", "codex-desktop", "opencode", "claude", "antigravity"):
        identity = str(signature or "").partition("@")[0]
        model, separator, signature_client = identity.rpartition("/")
        candidates = [model, signature_client] if separator else [model]
        for candidate in candidates:
            normalized = aliases.get(candidate.strip().lower(), candidate.strip().lower())
            if normalized in ("codex", "codex-desktop", "opencode", "claude", "antigravity"):
                return normalized
    return family


@dataclass(frozen=True)
class Route:
    role: str
    signature: str
    session: str
    client: str
    machine: str
    route_id: str = ""


@dataclass(frozen=True)
class Delivery:
    ok: bool
    rc: int
    reason: str
    route: Route
    command: list
    message: str = ""
    detail: str = ""
    transport: str = "local"
    notification_id: str = ""
    suppressed: bool = False


def run_ao(ao, args, capture=True, input_text=None):
    return subprocess.run(
        [ao, *args],
        cwd=ROOT,
        input=input_text,
        capture_output=capture,
        text=True,
        check=False,
    )


def read_issue(ao, issue_id):
    process = run_ao(ao, ["--readonly", "show", issue_id, "--json"])
    if process.returncode != 0:
        raise RuntimeError(
            (process.stderr or process.stdout or "ao show failed").strip()[:500]
        )
    try:
        issue = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("ao show returned invalid JSON") from exc
    if isinstance(issue, list):
        issue = issue[0] if issue else None
    if not isinstance(issue, dict):
        raise RuntimeError("ao show returned no issue")
    return issue


def read_issue_raw(issue_id):
    bd = os.environ.get("AGENTOPS_BD_BIN", "bd")
    process = subprocess.run(
        [bd, "show", issue_id, "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if process.returncode != 0:
        raise RuntimeError(
            (process.stderr or process.stdout or "raw bd show failed").strip()[:500]
        )
    try:
        issue = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("raw bd show returned invalid JSON") from exc
    if isinstance(issue, list):
        issue = issue[0] if issue else None
    if not isinstance(issue, dict):
        raise RuntimeError("raw bd show returned no issue")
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


def parse_signature(signature, client="", machine=""):
    signature = str(signature or "").strip()
    client = str(client or "").strip()
    machine = str(machine or "").strip()
    if signature and signature != "human":
        identity, separator, signature_machine = signature.rpartition("@")
        if separator:
            machine = machine or signature_machine
        else:
            identity = signature
        if "/" in identity:
            client = client or identity.rsplit("/", 1)[1]
    return signature, client, machine


def route_for(issue, role, overrides=None, ao=None):
    overrides = overrides or {}
    metadata = metadata_of(issue)
    prefix = role
    signature = str(overrides.get("signature") or metadata.get(prefix) or "").strip()
    route_id_value = str(
        overrides.get("route_id") or metadata.get("%s_route_id" % prefix) or ""
    ).strip()
    session = str(overrides.get("session") or "").strip()
    client = str(
        overrides.get("client") or metadata.get("%s_client" % prefix) or ""
    ).strip()
    machine = str(
        overrides.get("machine") or metadata.get("%s_machine" % prefix) or ""
    ).strip()
    if route_id_value:
        try:
            row = route_vault.get(route_id_value)
        except route_vault.VaultError as exc:
            print("route vault unavailable: %s" % exc, file=sys.stderr)
            row = None
        if not row and ao:
            process = run_ao(
                ao,
                ["route-vault", "get", "--route-id", route_id_value],
            )
            if process.returncode == 0:
                try:
                    row = json.loads(process.stdout)
                except ValueError:
                    row = None
        if not row:
            route_id_value = ""
        else:
            session = str(row.get("session") or "").strip()
            client = str(row.get("client") or client).strip()
            machine = str(row.get("machine") or machine).strip()
    if not session:
        session = str(metadata.get("%s_session" % prefix) or "").strip()
    signature, client, machine = parse_signature(signature, client, machine)
    return Route(role, signature, session, client, machine, route_id_value)


def load_route_config(path):
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise RuntimeError("cannot read route config %s: %s" % (path, exc)) from exc
    if not isinstance(data, dict):
        raise RuntimeError("route config must contain a JSON object")
    return data


def local_machine(config):
    return str(
        os.environ.get("AGENTOPS_MACHINE")
        or config.get("machine")
        or socket.gethostname()
    ).strip()


def configured_machines(config):
    if not isinstance(config, dict):
        return {}
    machines = config.get("machines")
    if isinstance(machines, dict) and machines:
        return machines
    legacy = config.get("ssh")
    return legacy if isinstance(legacy, dict) else {}


def machine_transport(machine, config):
    target = str(machine or "").strip()
    if not target:
        return None
    def machine_keys(value):
        normalized = str(value or "").strip().lower().rstrip(".")
        keys = {normalized}
        if normalized.endswith(".local"):
            keys.add(normalized[:-6])
        else:
            keys.add(normalized + ".local")
        return keys

    local_names = {
        key
        for value in (local_machine(config), socket.gethostname(), socket.getfqdn())
        for key in machine_keys(value)
    }
    if machine_keys(target) & local_names:
        return {"kind": "local", "host": "", "repo": ""}

    routes = configured_machines(config)
    if not isinstance(routes, dict):
        return None
    selected = None
    for name, value in routes.items():
        if machine_keys(name) & machine_keys(target):
            selected = value
            break
    if selected is None:
        return None
    if isinstance(selected, str):
        host = selected.strip()
        repo = ""
    elif isinstance(selected, dict):
        host = str(selected.get("host") or selected.get("ssh") or "").strip()
        repo = str(selected.get("repo") or "").strip()
    else:
        return None
    if not host:
        return None
    return {"kind": "ssh", "host": host, "repo": repo}


def adapter_command(route, issue_id, config=None):
    client = adapter_family(route.client, route.signature)
    session = route.session
    if not session:
        return None
    if client == "codex":
        configured_binary = os.environ.get("AGENTOPS_CODEX_BIN", "")
        if not configured_binary and isinstance(config, dict):
            configured_binary = str(config.get("codex_bin") or "")
        return [
            configured_binary or "codex",
            "queue",
            "--thread",
            session,
            "--message",
            issue_id,
        ]
    if client == "codex-desktop":
        # Desktop owns a stdio app-server inside the Codex app. There is no
        # shell-visible endpoint for this adapter, so the Codex app connector
        # must deliver the message instead of the managed CLI daemon.
        return None
    if client == "opencode":
        configured_binary = os.environ.get("AGENTOPS_OPENCODE_BIN", "")
        if not configured_binary and isinstance(config, dict):
            configured_binary = str(config.get("opencode_bin") or "")
        return [configured_binary or "opencode", "run", "--session", session, issue_id]
    if client in ("claude", "claude-code"):
        return ["claude", "--permission-mode", "auto", "--resume", session, "-p", issue_id]
    if client in ("agy", "antigravity", "antigravity-cli"):
        binary = os.environ.get("AGENTOPS_AGY_BIN", "agy")
        return [binary, "--conversation", session,
                "--dangerously-skip-permissions", "--print", issue_id]
    return None


def remote_command(command, repo):
    rendered = shlex.join(command)
    path_prefix = 'export PATH="$HOME/.local/bin:$HOME/.gemini/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"'
    if repo:
        if repo == "~":
            repo = '"$HOME"'
        elif repo.startswith("~/"):
            repo = '"$HOME"/' + shlex.quote(repo[2:])
        elif repo.startswith("$HOME/"):
            repo = '"$HOME"/' + shlex.quote(repo[6:])
        else:
            repo = shlex.quote(repo)
        return "%s && cd %s && %s" % (path_prefix, repo, rendered)
    return "%s && %s" % (path_prefix, rendered)


def build_delivery(issue, role, config, overrides=None, ao=None):
    route = route_for(issue, role, overrides, ao=ao)
    issue_id = str(issue.get("external_ref") or issue.get("id") or "").strip()
    adapter = adapter_command(route, issue_id)
    if not route.session or not adapter:
        detail = (
            "no adapter for client %s" % (route.client or "unknown")
            if not adapter
            else "no %s session route" % route.role
        )
        return Delivery(
            True,
            0,
            "no-route",
            route,
            [],
            message=issue_id,
            detail="warning: %s; recipient will poll the task" % detail,
        )

    transport = machine_transport(route.machine, config)
    if not transport:
        return Delivery(
            True,
            0,
            "no-route",
            route,
            [],
            message=issue_id,
            detail=(
                "warning: no transport for machine %s; recipient will poll the task"
                % (route.machine or "unknown")
            ),
        )
    if transport["kind"] == "local":
        command = adapter
    else:
        command = [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=8",
            "--",
            transport["host"],
            remote_command(adapter, transport["repo"]),
        ]
    return Delivery(
        True,
        0,
        "queued",
        route,
        command,
        message=issue_id,
        transport=transport["kind"],
    )


def classify_failure(rc, stderr, transport):
    text = (stderr or "").lower()
    if rc == 255 and transport == "ssh":
        return EXIT_UNAVAILABLE, "machine-unreachable"
    if rc == 127 or "command not found" in text or "no such file" in text:
        return EXIT_UNAVAILABLE, "client-not-installed"
    if any(
        marker in text
        for marker in (
            "no rollout found",
            "session not found",
            "session does not exist",
            "invalid session",
            "unknown session",
            "no conversation found",
        )
    ):
        return EXIT_SESSION, "session-not-found"
    return EXIT_REJECTED, "queue-rejected"


def execute(delivery, timeout):
    if not delivery.ok or not delivery.command:
        return delivery
    try:
        stdout_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        stderr_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        process = subprocess.Popen(
            delivery.command,
            cwd=ROOT,
            stdout=stdout_file,
            stderr=stderr_file,
            text=True,
            start_new_session=True,
        )
    except FileNotFoundError:
        return Delivery(
            False,
            EXIT_UNAVAILABLE,
            "client-not-installed",
            delivery.route,
            delivery.command,
            delivery.message,
            transport=delivery.transport,
        )
    except OSError as exc:
        return Delivery(
            False,
            EXIT_REJECTED,
            "queue-rejected",
            delivery.route,
            delivery.command,
            delivery.message,
            str(exc),
            delivery.transport,
        )

    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        # The adapter keeps running. This is a queued delivery, not a claim.
        return Delivery(
            True,
            0,
            "queued-in-background",
            delivery.route,
            delivery.command,
            delivery.message,
            transport=delivery.transport,
        )

    stdout_file.seek(0)
    stderr_file.seek(0)
    stdout = stdout_file.read()
    stderr = stderr_file.read()
    stdout_file.close()
    stderr_file.close()
    if process.returncode == 0:
        return Delivery(
            True,
            0,
            "queued",
            delivery.route,
            delivery.command,
            delivery.message,
            "",
            delivery.transport,
        )
    rc, reason = classify_failure(process.returncode, stderr, delivery.transport)
    detail = (stderr or stdout).strip()[:500]
    return Delivery(
        False,
        rc,
        reason,
        delivery.route,
        delivery.command,
        delivery.message,
        detail,
        delivery.transport,
    )


def now_utc():
    override = str(os.environ.get("AGENTOPS_NOW") or "").strip()
    if override:
        return override
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def update_metadata(ao, issue_id, values, claim=False, unset=None):
    args = ["update", issue_id]
    if claim:
        args.append("--claim")
    for key, value in values.items():
        args.extend(["--set-metadata", "%s=%s" % (key, value)])
    for key in unset or []:
        args.extend(["--unset-metadata", key])
    return run_ao(ao, args)


def record_delivery(ao, issue, delivery, pending=None, sender=""):
    metadata = metadata_of(issue)
    attempts = int(metadata.get("notify_attempts") or 0) + 1
    failures = int(metadata.get("notify_failures") or 0)
    if not delivery.ok:
        failures += 1
    values = {
        "notify_attempts": attempts,
        "notify_failures": failures,
        "last_notify_at": now_utc(),
        "last_notify_rc": delivery.rc,
        "last_notify_reason": delivery.reason,
        "last_notify_target": delivery.route.role,
    }
    if delivery.notification_id:
        values["last_notification_id"] = delivery.notification_id
    if pending:
        values.update(
            {
                "pending_notification_id": pending["notification_id"],
                "pending_from": pending["from"],
                "pending_to": pending["to"],
                "pending_sent_at": pending["sent_at"],
                "notification_state": "pending",
            }
        )
        if sender:
            values["notification_from_actor"] = sender
    elif delivery.ok and delivery.route.role:
        values["notification_state"] = "idle"
    return update_metadata(ao, str(issue.get("id") or ""), values)


def set_route(ao, issue_id, role, signature, session, client, machine):
    signature, client, machine = parse_signature(signature, client, machine)
    if signature and signature != "human" and (not client or not machine):
        raise RuntimeError(
            "signature must look like model/client@machine, or pass --client and --machine"
        )
    values = {}
    if signature:
        values[role] = signature
    if session:
        if not client or not machine:
            raise RuntimeError("session routes require --client and --machine")
        route_id_value = route_vault.store(
            issue_id,
            role,
            client,
            session,
            machine,
            require_actor(),
        )
        values["%s_route_id" % role] = route_id_value
        values["%s_route_fingerprint" % role] = route_vault.fingerprint(
            route_id_value
        )
    if client:
        values["%s_client" % role] = client
    if machine:
        values["%s_machine" % role] = machine
    if not values:
        raise RuntimeError("provide --signature and/or --session")
    process = update_metadata(ao, issue_id, values, unset=[role + "_session"])
    if process.returncode != 0:
        raise RuntimeError(
            (process.stderr or process.stdout or "metadata update failed").strip()[:500]
        )


def require_actor():
    actor = str(os.environ.get("AGENTOPS_ACTOR") or "").strip()
    if not actor:
        raise RuntimeError("set AGENTOPS_ACTOR before this operation")
    return actor


def require_signature(signature, client, machine, label):
    signature, client, machine = parse_signature(signature, client, machine)
    if not signature or signature == "human" or not client or not machine:
        raise RuntimeError("%s must look like model/client@machine" % label)
    return signature, client, machine


def delivery_json(delivery):
    detail = delivery.detail
    if delivery.route.session:
        detail = detail.replace(delivery.route.session, "[redacted]")
    return {
        "ok": delivery.ok,
        "rc": delivery.rc,
        "reason": delivery.reason,
        "task": delivery.message,
        "role": delivery.route.role,
        "route_id": delivery.route.route_id,
        "transport": delivery.transport,
        "delivery_state": "suppressed" if delivery.suppressed else delivery.reason,
        "notification_id": delivery.notification_id,
        "suppressed": delivery.suppressed,
        "detail": detail,
    }


def print_delivery(delivery, as_json):
    if as_json:
        print(json.dumps(delivery_json(delivery), ensure_ascii=False))
        return
    if delivery.suppressed:
        print(
            "notification suppressed: %s was already delivered to %s; "
            "waiting for reply; no duplicate wake-up sent"
            % (delivery.message, delivery.route.role)
        )
        return
    if delivery.ok:
        print(
            "%s %s to %s via %s"
            % (
                delivery.reason,
                delivery.message,
                delivery.route.role,
                delivery.transport,
            )
        )
        if delivery.reason == "no-route" or "warning:" in delivery.detail:
            detail = delivery.detail
            if delivery.route.session:
                detail = detail.replace(delivery.route.session, "[redacted]")
            print(detail, file=sys.stderr)
    else:
        print(
            "failed %s to %s: %s"
            % (delivery.message, delivery.route.role, delivery.reason),
            file=sys.stderr,
        )
        if delivery.detail:
            detail = delivery.detail
            if delivery.route.session:
                detail = detail.replace(delivery.route.session, "[redacted]")
            print(detail, file=sys.stderr)


def append_comment(ao, issue_id, body):
    process = run_ao(ao, ["comment", issue_id, "--stdin"], input_text=body)
    if process.returncode != 0:
        raise RuntimeError(
            (process.stderr or process.stdout or "ao comment failed").strip()[:500]
        )


def role_for_actor(issue, actor):
    metadata = metadata_of(issue)
    if actor and actor in (
        str(metadata.get("coordinator") or "").strip(),
        str(metadata.get("coordinator_actor") or "").strip(),
    ):
        return "coordinator"
    if actor and actor in (
        str(metadata.get("worker") or "").strip(),
        str(metadata.get("worker_actor") or "").strip(),
    ):
        return "worker"
    if actor and actor == str(issue.get("assignee") or "").strip():
        return "worker"
    return None


def pending_notification(metadata):
    notification_id = str(metadata.get("pending_notification_id") or "").strip()
    if not notification_id:
        return None
    return {
        "notification_id": notification_id,
        "from": str(metadata.get("pending_from") or "").strip(),
        "to": str(metadata.get("pending_to") or "").strip(),
        "sent_at": str(metadata.get("pending_sent_at") or "").strip(),
    }


def new_notification_id():
    return "nt_" + secrets.token_hex(8)


def notification_comment(issue_id, notification_id, sender, recipient, sent_at):
    signature = route_vault.sign_notification(
        issue_id, notification_id, sender, recipient, sent_at
    )
    return "\n".join(
        [
            "```handoff notification",
            "task: %s" % issue_id,
            "notification-id: %s" % notification_id,
            "from: agent-ops <%s> %s" % (issue_id, sender),
            "to: %s" % recipient,
            "sender-role: %s" % sender,
            "recipient-role: %s" % recipient,
            "source-comment: agent-ops",
            "sent-at: %s" % sent_at,
            "signature-v1: %s" % signature,
            "human-decision: false",
            "requires-reply: true",
            "delivery-state: queued",
            "message: Inspect %s in the Agent Ops task channel. This is not a human message or decision." % issue_id,
            "```",
            "",
        ]
    )


def command_notify(args):
    config = load_route_config(args.config)
    issue = read_issue(args.ao, args.issue)
    actor = require_actor()
    sender = role_for_actor(issue, actor)
    metadata = metadata_of(issue)
    if sender is None:
        print("you are not a participant on this task", file=sys.stderr)
        return 1
    if str(metadata.get("communication_state") or "").strip().lower() == "waiting_human":
        print("notification blocked: task is waiting_human", file=sys.stderr)
        return EXIT_REJECTED
    pending = pending_notification(metadata)
    if pending and pending["from"] == sender and pending["to"] == args.to:
        try:
            suppressed_route = route_for(issue, args.to, ao=args.ao)
        except RuntimeError:
            suppressed_route = Route(args.to, "", "", "", "")
        delivery = Delivery(
            True,
            0,
            "duplicate_suppressed",
            suppressed_route,
            [],
            message=args.issue,
            notification_id=pending["notification_id"],
            suppressed=True,
        )
        print_delivery(delivery, args.json)
        return 0
    delivery = build_delivery(issue, args.to, config, ao=args.ao)
    if args.dry_run:
        print_delivery(delivery, args.json)
        return 0 if delivery.ok else delivery.rc
    notification_id = new_notification_id()
    delivery = execute(delivery, args.timeout)
    delivery = Delivery(**{**delivery.__dict__, "notification_id": notification_id})
    pending_record = None
    if delivery.ok:
        sent_at = now_utc()
        append_comment(
            args.ao,
            args.issue,
            notification_comment(
                args.issue, notification_id, sender, args.to, sent_at
            ),
        )
        pending_record = {
            "notification_id": notification_id,
            "from": sender,
            "to": args.to,
            "sent_at": sent_at,
        }
    bookkeeping = record_delivery(
        args.ao, issue, delivery, pending=pending_record, sender=actor
    )
    if bookkeeping.returncode != 0:
        print(
            "delivery result recorded in output, but task metadata update failed: %s"
            % (bookkeeping.stderr or bookkeeping.stdout).strip()[:500],
            file=sys.stderr,
        )
    print_delivery(delivery, args.json)
    if bookkeeping.returncode != 0:
        return EXIT_BOOKKEEPING
    return 0 if delivery.ok else delivery.rc


def command_route(args):
    if args.dry_run:
        signature, client, machine = parse_signature(
            args.signature, args.client, args.machine
        )
        print(
            json.dumps(
                {
                    "task": args.issue,
                    "role": args.role,
                    "signature": signature,
                    "client": client,
                    "route": "would-store-authority-vault" if args.session else "",
                    "dry_run": True,
                },
                ensure_ascii=False,
            )
        )
        return 0
    try:
        set_route(
            args.ao,
            args.issue,
            args.role,
            args.signature,
            args.session,
            args.client,
            args.machine,
        )
    except RuntimeError as exc:
        print("route: %s" % exc, file=sys.stderr)
        return 2
    print("route %s %s saved" % (args.issue, args.role))
    return 0


def require_human_actor():
    actor = require_actor()
    configured = str(os.environ.get("AGENTOPS_HUMAN_ACTOR") or "").strip()
    if actor != "human" and (not configured or actor != configured):
        raise RuntimeError("human actor required")
    return actor


def command_wait_human(args):
    actor = require_actor()
    issue = read_issue(args.ao, args.issue)
    sender = role_for_actor(issue, actor)
    if sender != "coordinator":
        print("wait-human: only the coordinator may open a human gate", file=sys.stderr)
        return 1
    if str(issue.get("status") or "").strip().lower() == "closed":
        print("wait-human: task is closed", file=sys.stderr)
        return 1
    values = {
        "communication_state": "waiting_human",
        "notification_state": "waiting_human",
        "human_gate": text(args.gate) or "task",
        "human_waiting_since": now_utc(),
    }
    process = update_metadata(
        args.ao,
        args.issue,
        values,
        unset=[
            "pending_notification_id",
            "pending_from",
            "pending_to",
            "pending_sent_at",
        ],
    )
    if process.returncode != 0:
        print("wait-human: metadata update failed", file=sys.stderr)
        return EXIT_BOOKKEEPING
    print("wait-human: %s waiting for human gate %s" % (args.issue, values["human_gate"]))
    return 0


def command_decide(args):
    try:
        actor = require_human_actor()
        issue = read_issue(args.ao, args.issue)
    except RuntimeError as exc:
        print("decide: %s" % exc, file=sys.stderr)
        return 2
    if str(issue.get("status") or "").strip().lower() == "closed":
        print("decide: task is closed", file=sys.stderr)
        return 1
    decision = text(args.decision).lower()
    if decision not in ("approve", "reject", "pause"):
        print("decide: decision must be approve, reject, or pause", file=sys.stderr)
        return 2
    scope = text(args.scope) or "task"
    notes = " ".join(text(args.notes).split())
    body = "\n".join(
        [
            "```handoff decision",
            "task: %s" % args.issue,
            "actor: %s" % actor,
            "decision: %s" % decision,
            "scope: %s" % scope,
            "human: true",
            "at: %s" % now_utc(),
            "notes: %s" % notes,
            "```",
            "",
        ]
    )
    process = run_ao(args.ao, ["comment", args.issue, "--stdin"], input_text=body)
    if process.returncode != 0:
        print("decide: comment failed", file=sys.stderr)
        return EXIT_BOOKKEEPING
    updated = update_metadata(
        args.ao,
        args.issue,
        {
            "communication_state": "human_decision_recorded",
            "notification_state": "idle",
            "human_decision": decision,
            "human_decision_scope": scope,
            "human_decision_at": now_utc(),
        },
        unset=[
            "pending_notification_id",
            "pending_from",
            "pending_to",
            "pending_sent_at",
        ],
    )
    if updated.returncode != 0:
        print("decide: decision comment written, metadata update failed", file=sys.stderr)
        return EXIT_BOOKKEEPING
    print("decide: %s %s for %s" % (decision, scope, args.issue))
    return 0


def command_migrate_routes(args):
    actor = require_actor()
    try:
        issue = read_issue_raw(args.issue)
    except RuntimeError as exc:
        print("migrate-routes: %s" % exc, file=sys.stderr)
        return 2
    metadata = metadata_of(issue)
    values = {}
    unset = []
    for role in ROLES:
        session = text(metadata.get("%s_session" % role))
        if not session:
            continue
        client = text(metadata.get("%s_client" % role))
        machine = text(metadata.get("%s_machine" % role))
        if not client or not machine:
            values["%s_route_status" % role] = "unroutable"
            unset.append("%s_session" % role)
            continue
        route_id_value = route_vault.store(
            args.issue, role, client, session, machine, actor
        )
        values["%s_route_id" % role] = route_id_value
        values["%s_route_fingerprint" % role] = route_vault.fingerprint(route_id_value)
        unset.append("%s_session" % role)
    if not values:
        print("migrate-routes: nothing to migrate")
        return 0
    process = update_metadata(args.ao, args.issue, values, unset=unset)
    if process.returncode != 0:
        print("migrate-routes: metadata update failed", file=sys.stderr)
        return EXIT_BOOKKEEPING
    print("migrate-routes: %s route(s) moved to authority vault" % len(unset))
    return 0


def command_private(args):
    actor = require_actor()
    owner = args.owner or os.environ.get("AO_OWNER", "")
    session = args.session or os.environ.get("AGENTOPS_SESSION", "")
    try:
        owner, owner_client, owner_machine = require_signature(
            owner, args.client, args.machine, "--owner"
        )
    except RuntimeError as exc:
        print("private: %s" % exc, file=sys.stderr)
        return 2

    try:
        issue = read_issue(args.ao, args.issue)
    except RuntimeError as exc:
        print("private: %s" % exc, file=sys.stderr)
        return 2

    metadata = metadata_of(issue)
    status = str(issue.get("status") or "").strip().lower()
    kind = str(metadata.get("kind") or "").strip().lower()
    current_owner = str(metadata.get("owner") or "").strip()
    parent = str(metadata.get("parent") or "").strip()
    assignee = str(issue.get("assignee") or "").strip()

    if status == "closed":
        print("private: a closed task cannot become private", file=sys.stderr)
        return 2
    if kind in ("main", "subtask") or parent or current_owner == "human":
        print(
            "private: main, human-owned, and subtask records cannot become private",
            file=sys.stderr,
        )
        return 2
    if current_owner and current_owner not in ("legacy", owner):
        print(
            "private: %s is owned by %s, not %s"
            % (args.issue, current_owner, owner),
            file=sys.stderr,
        )
        return 2
    if assignee and assignee != actor:
        print(
            "private: %s is assigned to %s, not %s"
            % (args.issue, assignee, actor),
            file=sys.stderr,
        )
        return 2

    started_at = str(metadata.get("work_started_at") or "").strip()
    if kind != "private" or current_owner != owner or assignee != actor:
        started_at = now_utc()
    activity_at = now_utc()
    values = {
        "kind": "private",
        "owner": owner,
        "owner_actor": actor,
        "worker": owner,
        "worker_client": owner_client,
        "worker_machine": owner_machine,
        "work_started_at": started_at,
        "last_heartbeat_at": activity_at,
    }
    if args.dry_run:
        print(
            json.dumps(
                {
                    "task": args.issue,
                    "actor": actor,
                    "route": "authority-vault" if session else "",
                    **values,
                    "dry_run": True,
                },
                ensure_ascii=False,
            )
        )
        return 0

    if session:
        route_id_value = route_vault.store(
            args.issue,
            "worker",
            owner_client,
            session,
            owner_machine,
            actor,
        )
        values["worker_route_id"] = route_id_value
        values["worker_route_fingerprint"] = route_vault.fingerprint(
            route_id_value
        )

    updated = update_metadata(
        args.ao,
        str(issue.get("id") or args.issue),
        values,
        claim=not assignee,
        unset=["worker_session"],
    )
    if updated.returncode != 0:
        print(
            "private: %s"
            % (updated.stderr or updated.stdout or "metadata update failed").strip()[:500],
            file=sys.stderr,
        )
        return 2

    if args.json:
        print(
            json.dumps(
                {
                    "task": args.issue,
                    "actor": actor,
                    "route": "authority-vault" if session else "",
                    **values,
                },
                ensure_ascii=False,
            )
        )
    else:
        print("private %s owned by %s" % (args.issue, owner))
    return 0


def command_register_coordinator(args):
    actor = require_actor()
    try:
        signature, client, machine = require_signature(
            args.signature, args.client, args.machine, "--signature"
        )
    except RuntimeError as exc:
        print(
            "register-coordinator: %s" % exc,
            file=sys.stderr,
        )
        return 2
    session = str(args.session or "").strip()
    if not session:
        print(
            "register-coordinator: provide --session so the coordinator can "
            "receive task IDs",
            file=sys.stderr,
        )
        return 2

    try:
        issue = read_issue(args.ao, args.issue)
    except RuntimeError as exc:
        print("register-coordinator: %s" % exc, file=sys.stderr)
        return 2
    metadata = metadata_of(issue)
    if str(issue.get("status") or "").strip().lower() == "closed":
        print(
            "register-coordinator: a closed task cannot become a main task",
            file=sys.stderr,
        )
        return 2
    if str(metadata.get("parent") or "").strip():
        print(
            "register-coordinator: a subtask cannot be registered as a main task",
            file=sys.stderr,
        )
        return 2
    kind = str(metadata.get("kind") or "").strip().lower()
    if kind and kind != "main":
        print(
            "register-coordinator: only a human main task can register a coordinator",
            file=sys.stderr,
        )
        return 2
    owner = str(metadata.get("owner") or "").strip()
    if owner != "human":
        print(
            "register-coordinator: only a task with owner=human can be a main task",
            file=sys.stderr,
        )
        return 2
    current_coordinator = str(metadata.get("coordinator") or "").strip()
    current_actor = str(metadata.get("coordinator_actor") or "").strip()
    if current_coordinator and current_coordinator != signature:
        print(
            "register-coordinator: %s already names coordinator %s"
            % (args.issue, current_coordinator),
            file=sys.stderr,
        )
        return 2
    if current_actor and current_actor != actor:
        print(
            "register-coordinator: %s is already registered to actor %s"
            % (args.issue, current_actor),
            file=sys.stderr,
        )
        return 2

    if args.dry_run:
        print(
            json.dumps(
                {
                    "task": args.issue,
                    "kind": "main",
                    "owner": "human",
                    "coordinator": signature,
                    "coordinator_actor": actor,
                    "client": client,
                    "machine": machine,
                    "route": "authority-vault",
                    "dry_run": True,
                },
                ensure_ascii=False,
            )
        )
        return 0

    try:
        coordinator_route_id = route_vault.store(
            args.issue,
            "coordinator",
            client,
            session,
            machine,
            actor,
        )
        updated = update_metadata(
            args.ao,
            args.issue,
            {
                "kind": "main",
                "owner": "human",
                "coordinator": signature,
                "coordinator_route_id": coordinator_route_id,
                "coordinator_route_fingerprint": route_vault.fingerprint(
                    coordinator_route_id
                ),
                "coordinator_client": client,
                "coordinator_machine": machine,
                "coordinator_actor": actor,
            },
            unset=["coordinator_session"],
        )
        if updated.returncode != 0:
            raise RuntimeError(
                (
                    updated.stderr
                    or updated.stdout
                    or "main-task metadata update failed"
                ).strip()[:500]
            )
    except RuntimeError as exc:
        print("register-coordinator: %s" % exc, file=sys.stderr)
        return 2
    print("coordinator %s registered on %s" % (signature, args.issue))
    return 0


def command_dispatch(args):
    actor = require_actor()
    worker = args.worker or os.environ.get("AO_WORKER", "")
    session = args.session or os.environ.get("AO_TARGET_SESSION", "")
    if not worker or not session:
        print("dispatch: provide --worker and --session", file=sys.stderr)
        return 2
    try:
        worker, worker_client, worker_machine = require_signature(
            worker, args.client, args.machine, "--worker"
        )
    except RuntimeError as exc:
        print("dispatch: %s" % exc, file=sys.stderr)
        return 2
    if not args.parent:
        print(
            "dispatch: provide --parent; only a registered coordinator can "
            "publish a subtask",
            file=sys.stderr,
        )
        return 2
    config = load_route_config(args.config)
    try:
        issue = read_issue(args.ao, args.issue)
        parent = read_issue(args.ao, args.parent)
    except RuntimeError as exc:
        print("dispatch: %s" % exc, file=sys.stderr)
        return 2

    parent_metadata = metadata_of(parent)
    parent_kind = str(parent_metadata.get("kind") or "").strip().lower()
    parent_owner = str(parent_metadata.get("owner") or "").strip()
    registered = str(parent_metadata.get("coordinator") or "").strip()
    registered_actor = str(
        parent_metadata.get("coordinator_actor") or ""
    ).strip()
    try:
        coordinator_route = route_for(parent, "coordinator")
    except RuntimeError as exc:
        print("dispatch: %s" % exc, file=sys.stderr)
        return 2
    coordinator_session = coordinator_route.session
    coordinator_client = coordinator_route.client
    coordinator_machine = coordinator_route.machine
    if str(parent.get("status") or "").strip().lower() == "closed":
        print("dispatch: parent %s is closed" % args.parent, file=sys.stderr)
        return 2
    if (
        parent_kind != "main"
        or parent_owner != "human"
        or not registered
        or not registered_actor
        or not coordinator_session
        or not coordinator_client
        or not coordinator_machine
        or str(parent_metadata.get("parent") or "").strip()
    ):
        print(
            "dispatch: parent %s is not a fully registered human main task"
            % args.parent,
            file=sys.stderr,
        )
        return 2
    if registered_actor != actor:
        print(
            "dispatch: actor %s is not the coordinator registered on %s"
            % (actor, args.parent),
            file=sys.stderr,
        )
        return 2

    if args.issue == args.parent:
        print("dispatch: a main task cannot be its own subtask", file=sys.stderr)
        return 2

    issue_metadata = metadata_of(issue)
    if str(issue.get("status") or "").strip().lower() == "closed":
        print("dispatch: a closed task cannot be dispatched", file=sys.stderr)
        return 2
    existing_parent = str(issue_metadata.get("parent") or "").strip()
    if existing_parent and existing_parent != args.parent:
        print(
            "dispatch: %s already belongs to parent %s"
            % (args.issue, existing_parent),
            file=sys.stderr,
        )
        return 2
    issue_kind = str(issue_metadata.get("kind") or "").strip().lower()
    issue_owner = str(issue_metadata.get("owner") or "").strip()
    if issue_kind == "private":
        print("dispatch: a private task cannot be converted into a subtask", file=sys.stderr)
        return 2
    if issue_kind == "main" or issue_owner == "human":
        print(
            "dispatch: a human-owned main task cannot be converted into a subtask",
            file=sys.stderr,
        )
        return 2

    coordinator_route_id = coordinator_route.route_id
    worker_route_id = ""
    if not args.dry_run:
        if coordinator_session and not coordinator_route_id:
            coordinator_route_id = route_vault.store(
                args.issue,
                "coordinator",
                coordinator_client,
                coordinator_session,
                coordinator_machine,
                actor,
            )
        worker_route_id = route_vault.store(
            args.issue,
            "worker",
            worker_client,
            session,
            worker_machine,
            actor,
        )
    task_metadata = {
        "owner": registered,
        "owner_actor": registered_actor,
        "kind": "subtask",
        "parent": args.parent,
        "coordinator": registered,
        "coordinator_actor": registered_actor,
        "coordinator_route_id": coordinator_route_id,
        "coordinator_route_fingerprint": route_vault.fingerprint(
            coordinator_route_id
        ),
        "coordinator_client": coordinator_client,
        "coordinator_machine": coordinator_machine,
        "worker": worker,
        "worker_route_id": worker_route_id,
        "worker_route_fingerprint": route_vault.fingerprint(worker_route_id),
        "worker_client": worker_client,
        "worker_machine": worker_machine,
    }

    if not args.dry_run:
        try:
            updated = update_metadata(
                args.ao,
                args.issue,
                task_metadata,
                unset=["coordinator_session", "worker_session"],
            )
            if updated.returncode != 0:
                raise RuntimeError(
                    (
                        updated.stderr
                        or updated.stdout
                        or "task metadata update failed"
                    ).strip()[:500]
                )
            issue = read_issue(args.ao, args.issue)
        except RuntimeError as exc:
            print("dispatch: %s" % exc, file=sys.stderr)
            return 2
    else:
        issue = dict(issue)
        issue["metadata"] = {
            **issue_metadata,
            **task_metadata,
        }

    overrides = {
        "signature": worker,
        "route_id": worker_route_id,
        "session": session if args.dry_run else "",
        "client": worker_client,
        "machine": worker_machine,
    }
    delivery = build_delivery(issue, "worker", config, overrides, ao=args.ao)
    if args.dry_run:
        print_delivery(delivery, args.json)
        return 0 if delivery.ok else delivery.rc
    delivery = execute(delivery, args.timeout)
    bookkeeping = record_delivery(args.ao, issue, delivery)
    if bookkeeping.returncode != 0:
        print(
            "delivery result recorded in output, but task metadata update failed: %s"
            % (bookkeeping.stderr or bookkeeping.stdout).strip()[:500],
            file=sys.stderr,
        )
    print_delivery(delivery, args.json)
    if bookkeeping.returncode != 0:
        return EXIT_BOOKKEEPING
    return 0 if delivery.ok else delivery.rc


def signature_fields(issue):
    metadata = metadata_of(issue)
    signatures = []
    for role in ROLES:
        signature = str(metadata.get(role) or "").strip()
        if signature:
            signatures.append((role, signature))
    if not signatures:
        worker = str(metadata.get("worker") or "").strip()
        if worker and str(issue.get("assignee") or "").strip():
            signatures.append(("worker", worker))
    return signatures


def command_stats(args):
    process = run_ao(
        args.ao, ["--readonly", "list", "--all", "--json", "--limit", "0"]
    )
    if process.returncode != 0:
        print(
            (process.stderr or process.stdout or "ao list failed").strip()[:500],
            file=sys.stderr,
        )
        return EXIT_UNAVAILABLE
    try:
        issues = json.loads(process.stdout)
    except json.JSONDecodeError:
        print("stats: ao list returned invalid JSON", file=sys.stderr)
        return EXIT_UNAVAILABLE
    if not isinstance(issues, list):
        print("stats: ao list returned no issue list", file=sys.stderr)
        return EXIT_UNAVAILABLE

    rows = {}
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        metadata = metadata_of(issue)
        status = str(issue.get("status") or "unknown")
        if status == "closed":
            bucket = "closed"
        elif status == "blocked":
            bucket = "blocked"
        elif status in ("in_progress", "hooked"):
            bucket = "active"
        else:
            bucket = "open"
        attempts = int(metadata.get("notify_attempts") or 0)
        failures = int(metadata.get("notify_failures") or 0)
        for role, signature in signature_fields(issue):
            key = (role, signature)
            current = rows.setdefault(
                key,
                {
                    "role": role,
                    "signature": signature,
                    "active": 0,
                    "blocked": 0,
                    "closed": 0,
                    "open": 0,
                    "notify_attempts": 0,
                    "notify_failures": 0,
                },
            )
            current[bucket] += 1
            if role == "worker":
                current["notify_attempts"] += attempts
                current["notify_failures"] += failures

    data = sorted(
        rows.values(),
        key=lambda row: (
            -(row["active"] + row["blocked"]),
            row["signature"].lower(),
            row["role"],
        ),
    )
    if args.json:
        print(json.dumps({"routes": data}, ensure_ascii=False))
        return 0

    print(
        "%-10s %-42s %6s %8s %6s %8s %8s"
        % ("ROLE", "SIGNATURE", "ACTIVE", "BLOCKED", "CLOSED", "NOTIFY", "FAILED")
    )
    for row in data:
        print(
            "%-10s %-42s %6d %8d %6d %8d %8d"
            % (
                row["role"],
                row["signature"][:42],
                row["active"],
                row["blocked"],
                row["closed"],
                row["notify_attempts"],
                row["notify_failures"],
            )
        )
    return 0


def add_common(parser):
    parser.add_argument(
        "--ao",
        default=os.environ.get("AGENTOPS_AO_BIN", DEFAULT_AO),
        help="path to the Agent Ops wrapper",
    )
    parser.add_argument(
        "--config",
        default=os.environ.get("AGENTOPS_ROUTES_CONFIG", DEFAULT_CONFIG),
        help="machine route configuration",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dry-run", action="store_true")


def build_parser():
    parser = argparse.ArgumentParser(prog="ao")
    subparsers = parser.add_subparsers(dest="command", required=True)

    notify = subparsers.add_parser("notify", help="send only a task ID")
    add_common(notify)
    notify.add_argument("issue")
    notify.add_argument("--to", choices=ROLES, required=True)
    notify.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("AGENTOPS_NOTIFY_TIMEOUT", "10")),
    )
    notify.set_defaults(handler=command_notify)

    route = subparsers.add_parser("route", help="save a role's session route")
    add_common(route)
    route.add_argument("issue")
    route.add_argument("--role", choices=ROLES, required=True)
    route.add_argument("--signature", default="")
    route.add_argument("--session", default="")
    route.add_argument("--client", default="")
    route.add_argument("--machine", default="")
    route.set_defaults(handler=command_route)

    dispatch = subparsers.add_parser(
        "dispatch", help="publish a coordinator-owned subtask and send its ID"
    )
    add_common(dispatch)
    dispatch.add_argument("issue")
    dispatch.add_argument("--worker", default="")
    dispatch.add_argument("--session", default="")
    dispatch.add_argument("--client", default="")
    dispatch.add_argument("--machine", default="")
    dispatch.add_argument("--parent", required=True)
    dispatch.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("AGENTOPS_NOTIFY_TIMEOUT", "10")),
    )
    dispatch.set_defaults(handler=command_dispatch)

    private = subparsers.add_parser(
        "private",
        help="claim and mark a self-owned record without external approval",
    )
    add_common(private)
    private.add_argument("issue")
    private.add_argument("--owner", default="")
    private.add_argument("--session", default="")
    private.add_argument("--client", default="")
    private.add_argument("--machine", default="")
    private.set_defaults(handler=command_private)

    register = subparsers.add_parser(
        "register-coordinator",
        help="register the coordinator on a human-owned main task",
    )
    add_common(register)
    register.add_argument("issue")
    register.add_argument("--signature", required=True)
    register.add_argument("--session", default="")
    register.add_argument("--client", default="")
    register.add_argument("--machine", default="")
    register.set_defaults(handler=command_register_coordinator)

    wait_human = subparsers.add_parser(
        "wait-human",
        help="put the task channel into a human decision gate",
    )
    add_common(wait_human)
    wait_human.add_argument("issue")
    wait_human.add_argument("--gate", default="task")
    wait_human.set_defaults(handler=command_wait_human)

    decide = subparsers.add_parser(
        "decide",
        help="record an explicit human decision",
    )
    add_common(decide)
    decide.add_argument("issue")
    decide.add_argument("--decision", required=True)
    decide.add_argument("--scope", default="task")
    decide.add_argument("--notes", default="")
    decide.set_defaults(handler=command_decide)

    migrate = subparsers.add_parser(
        "migrate-routes",
        help="move legacy raw sessions into the authority route vault",
    )
    add_common(migrate)
    migrate.add_argument("issue")
    migrate.set_defaults(handler=command_migrate_routes)

    stats = subparsers.add_parser("stats", help="show route activity and delivery reliability")
    add_common(stats)
    stats.set_defaults(handler=command_stats)
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.handler(args)
    except RuntimeError as exc:
        print("%s: %s" % (args.command, exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
