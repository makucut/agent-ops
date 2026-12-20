#!/usr/bin/env python3
"""Store agent session routes outside issue metadata.

The vault is authority-local state. Issue metadata keeps only an opaque route
ID and a short fingerprint, so normal task reads cannot recover a session.
"""

import argparse
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import sys
import tempfile
from datetime import datetime, timedelta, timezone


DEFAULT_VAULT = os.path.expanduser("~/.local/state/agent-ops/route-vault.json")
PROJECT_MESSAGE_LOCK_SECONDS = 3600
PROJECT_MESSAGE_SIGNED_FIELDS = (
    "message_id",
    "thread_id",
    "message_type",
    "parent_id",
    "from_project",
    "to_project",
    "from_main",
    "to_main",
    "sender",
    "recipient",
    "sender_role",
    "recipient_role",
    "human_decision",
    "authority",
    "requires_human_approval",
    "sent_at",
    "text",
)


class VaultError(Exception):
    """A user-facing route vault error."""


def text(value):
    return str(value or "").strip()


def now_utc():
    override = text(os.environ.get("AGENTOPS_NOW"))
    if override:
        return override
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def vault_path():
    configured = text(os.environ.get("AGENTOPS_ROUTE_VAULT"))
    return os.path.abspath(os.path.expanduser(configured or DEFAULT_VAULT))


def load():
    path = vault_path()
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return {
            "version": 1,
            "routes": {},
            "project_messages": {},
            "project_pair_locks": {},
            "work_accesses": {},
            "web_idempotency": {},
            "web_audit": [],
            "role_routes": {},
            "role_tasks": {},
        }
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError) as exc:
        raise VaultError("cannot read route vault %s: %s" % (path, exc)) from exc
    if not isinstance(value, dict) or not isinstance(value.get("routes"), dict):
        raise VaultError("route vault must contain a routes object")
    value.setdefault("version", 1)
    value.setdefault("project_messages", {})
    value.setdefault("project_pair_locks", {})
    value.setdefault("work_accesses", {})
    value.setdefault("web_idempotency", {})
    value.setdefault("web_audit", [])
    value.setdefault("role_routes", {})
    value.setdefault("role_tasks", {})
    if not isinstance(value["project_messages"], dict):
        raise VaultError("route vault project_messages must be an object")
    if not isinstance(value["project_pair_locks"], dict):
        raise VaultError("route vault project_pair_locks must be an object")
    if not isinstance(value["work_accesses"], dict):
        raise VaultError("route vault work_accesses must be an object")
    if not isinstance(value["web_idempotency"], dict):
        raise VaultError("route vault web_idempotency must be an object")
    if not isinstance(value["web_audit"], list):
        raise VaultError("route vault web_audit must be an array")
    if not isinstance(value["role_routes"], dict):
        raise VaultError("route vault role_routes must be an object")
    if not isinstance(value["role_tasks"], dict):
        raise VaultError("route vault role_tasks must be an object")
    return value


def write(value):
    path = vault_path()
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, mode=0o700, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".agentops-route-vault.",
            delete=False,
        ) as handle:
            temporary = handle.name
            json.dump(value, handle, ensure_ascii=True, indent=2, sort_keys=True)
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
        raise VaultError("cannot write route vault %s: %s" % (path, exc)) from exc


@contextlib.contextmanager
def state_lock():
    """Serialize read-modify-write operations on the authority state file."""
    path = vault_path()
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, mode=0o700, exist_ok=True)
    lock_path = path + ".lock"
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        with os.fdopen(descriptor, "a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError as exc:
        raise VaultError("cannot lock route vault %s: %s" % (path, exc)) from exc


def mutate_state(mutator):
    """Apply one callback while holding the authority state file lock."""
    with state_lock():
        data = load()
        result = mutator(data)
        write(data)
        return result


def fingerprint(route_id):
    value = text(route_id)
    if not value:
        return ""
    return value[:10] + "..."


def route_id(task, role):
    seed = "%s:%s:%s:%s" % (text(task), text(role), now_utc(), secrets.token_hex(12))
    return "rt_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def store(task, role, client, session, machine, actor=""):
    task = text(task)
    role = text(role)
    session = text(session)
    if not task or role not in ("coordinator", "worker", "reviewer"):
        raise VaultError("store requires a valid task and role")
    if not session:
        raise VaultError("store requires a session")
    if not text(client):
        raise VaultError("store requires a client")
    if not text(machine):
        raise VaultError("store requires a machine")

    def update(data):
        routes = data["routes"]
        for existing_id, existing in routes.items():
            if not isinstance(existing, dict):
                continue
            if (
                text(existing.get("task")) == task
                and text(existing.get("role")) == role
                and not text(existing.get("revoked_at"))
                and text(existing.get("session")) == session
            ):
                existing["client"] = text(client)
                existing["machine"] = text(machine)
                existing["updated_at"] = now_utc()
                if actor:
                    existing["updated_by"] = text(actor)
                return existing_id

        new_id = route_id(task, role)
        routes[new_id] = {
            "route_id": new_id,
            "task": task,
            "role": role,
            "client": text(client),
            "session": session,
            "machine": text(machine),
            "created_at": now_utc(),
            "created_by": text(actor),
            "updated_at": now_utc(),
            "revoked_at": None,
            "revoked_by": None,
        }
        return new_id

    return mutate_state(update)


def get(route_id_value):
    route_id_value = text(route_id_value)
    if not route_id_value:
        return None
    row = load()["routes"].get(route_id_value)
    if not isinstance(row, dict) or text(row.get("revoked_at")):
        return None
    return row


def normalize_role(value):
    role = text(value).lower()
    if not role or any(character not in "abcdefghijklmnopqrstuvwxyz0123456789._-" for character in role):
        raise VaultError("role must contain only letters, digits, dot, underscore, or hyphen")
    return role


def role_route_id(role):
    seed = "role:%s:%s:%s" % (normalize_role(role), now_utc(), secrets.token_hex(12))
    return "rr_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def declare_role(role, session, client, machine, actor=""):
    role = normalize_role(role)
    session = text(session)
    client = text(client)
    machine = text(machine)
    if not session or not client or not machine:
        raise VaultError("role declaration requires session, client, and machine")

    def update(data):
        record = data["role_routes"].setdefault(role, {"history": []})
        route_id_value = role_route_id(role)
        current = {
            "route_id": route_id_value,
            "role": role,
            "session": session,
            "client": client,
            "machine": machine,
            "declared_at": now_utc(),
            "declared_by": text(actor),
        }
        record.setdefault("history", []).append(dict(current))
        record["current"] = current
        return dict(current)

    return mutate_state(update)


def get_role_route(role):
    role = normalize_role(role)
    record = load()["role_routes"].get(role)
    if not isinstance(record, dict):
        return None
    current = record.get("current")
    return dict(current) if isinstance(current, dict) else None


def get_role_history(role):
    role = normalize_role(role)
    record = load()["role_routes"].get(role) or {}
    history = record.get("history") if isinstance(record, dict) else []
    return [dict(item) for item in history if isinstance(item, dict)]


def save_role_task(task_id, owner_role, worker_role):
    task_id = text(task_id)
    if not task_id:
        raise VaultError("task ID is required")
    owner_role = normalize_role(owner_role)
    worker_role = normalize_role(worker_role)

    def update(data):
        record = data["role_tasks"].setdefault(
            task_id,
            {"task_id": task_id, "messages": [], "history": []},
        )
        previous = {
            "owner_role": record.get("owner_role"),
            "worker_role": record.get("worker_role"),
            "at": now_utc(),
        }
        if previous["owner_role"] or previous["worker_role"]:
            record["history"].append(previous)
        record["owner_role"] = owner_role
        record["worker_role"] = worker_role
        record["private"] = owner_role == worker_role
        record["updated_at"] = now_utc()
        return dict(record)

    return mutate_state(update)


def get_role_task(task_id):
    task_id = text(task_id)
    record = load()["role_tasks"].get(task_id)
    return dict(record) if isinstance(record, dict) else None


def send_role_task(task_id, sender, message):
    task_id = text(task_id)
    sender = text(sender).lower()
    if sender not in ("owner", "worker"):
        raise VaultError("sender must be owner or worker")
    message = text(message)
    if not message:
        raise VaultError("message is required")

    def update(data):
        record = data["role_tasks"].get(task_id)
        if not isinstance(record, dict):
            raise VaultError("role task not found: %s" % task_id)
        recipient_role = record.get("worker_role") if sender == "owner" else record.get("owner_role")
        route = get_role_route(recipient_role)
        delivery = {
            "message_id": "rm_" + secrets.token_hex(8),
            "task_id": task_id,
            "from": sender,
            "to_role": recipient_role,
            "text": message,
            "created_at": now_utc(),
            "status": "delivered" if route else "undelivered",
        }
        if route:
            delivery["route_id"] = route.get("route_id", "")
            delivery["route_fingerprint"] = fingerprint(route.get("route_id", ""))
        record.setdefault("messages", []).append(delivery)
        return dict(delivery)

    return mutate_state(update)


def find(task, role):
    task = text(task)
    role = text(role)
    rows = load()["routes"].values()
    matches = [
        row
        for row in rows
        if isinstance(row, dict)
        and text(row.get("task")) == task
        and text(row.get("role")) == role
        and not text(row.get("revoked_at"))
    ]
    if not matches:
        return None
    return max(matches, key=lambda row: text(row.get("updated_at")))


def revoke_task(task, actor=""):
    task = text(task)

    def update(data):
        changed = False
        for row in data["routes"].values():
            if not isinstance(row, dict) or text(row.get("task")) != task:
                continue
            if not text(row.get("revoked_at")):
                row["revoked_at"] = now_utc()
                row["revoked_by"] = text(actor)
                changed = True
        return changed

    return mutate_state(update)


def notification_key():
    configured = text(os.environ.get("AGENTOPS_NOTIFICATION_KEY"))
    if configured:
        return configured.encode("utf-8")
    path = vault_path() + ".notification.key"
    if os.path.isfile(path):
        with open(path, "rb") as handle:
            return handle.read()
    key = secrets.token_bytes(32)
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, mode=0o700, exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(key)
    os.chmod(path, 0o600)
    return key


def sign_notification(task, notification_id, sender, recipient, sent_at):
    message = "\n".join(
        [text(task), text(notification_id), text(sender), text(recipient), text(sent_at)]
    ).encode("utf-8")
    return hmac.new(notification_key(), message, hashlib.sha256).hexdigest()


def project_message_key():
    configured = text(os.environ.get("AGENTOPS_PROJECT_MESSAGE_KEY"))
    if configured:
        return configured.encode("utf-8")
    path = vault_path() + ".project-message.key"
    if os.path.isfile(path):
        with open(path, "rb") as handle:
            return handle.read()
    with state_lock():
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                return handle.read()
        key = secrets.token_bytes(32)
        directory = os.path.dirname(path) or "."
        os.makedirs(directory, mode=0o700, exist_ok=True)
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key)
            handle.flush()
            os.fsync(handle.fileno())
        return key


def project_message_payload(record):
    if not isinstance(record, dict):
        raise VaultError("project message must be an object")
    return {key: record.get(key) for key in PROJECT_MESSAGE_SIGNED_FIELDS}


def sign_project_message(record):
    encoded = json.dumps(
        project_message_payload(record),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hmac.new(
        project_message_key(),
        b"project-message-v1\n" + encoded,
        hashlib.sha256,
    ).hexdigest()


def verify_project_message(record, signature=""):
    expected = sign_project_message(record)
    supplied = text(signature or record.get("signature_v1"))
    return bool(supplied) and hmac.compare_digest(expected, supplied)


def validate_project_message(record):
    if not verify_project_message(record):
        raise VaultError("project message signature is invalid")
    if record.get("human_decision") is not False:
        raise VaultError("project message must set human_decision=false")
    if text(record.get("authority")) != "none":
        raise VaultError("project message must set authority=none")
    if record.get("requires_human_approval") is not True:
        raise VaultError(
            "project message must set requires_human_approval=true"
        )
    if text(record.get("sender_role")) != "coordinator":
        raise VaultError("project message sender_role must be coordinator")
    if text(record.get("recipient_role")) != "coordinator":
        raise VaultError("project message recipient_role must be coordinator")
    return record


def pair_key(first, second):
    projects = sorted([text(first), text(second)])
    if not projects[0] or not projects[1] or projects[0] == projects[1]:
        raise VaultError("pair key requires two different projects")
    return "::".join(projects)


def parse_time(value):
    raw = text(value)
    if not raw:
        raise VaultError("timestamp is required")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise VaultError("invalid timestamp: %s" % raw) from exc


def add_seconds(value, seconds):
    return parse_time(value) + timedelta(seconds=seconds)


def lock_active(lock, at=None):
    if not isinstance(lock, dict):
        return False
    expires_at = text(lock.get("expires_at"))
    if not expires_at:
        return False
    reference = parse_time(at or now_utc()).timestamp()
    return parse_time(expires_at).timestamp() > reference


def prune_expired_locks(data, at=None):
    locks = data["project_pair_locks"]
    expired = [
        key
        for key, lock in locks.items()
        if not lock_active(lock, at=at)
    ]
    for key in expired:
        locks.pop(key, None)


def store_project_message(record):
    validate_project_message(record)
    message_id = text(record.get("message_id"))
    first = text(record.get("from_project"))
    second = text(record.get("to_project"))
    sent_at = text(record.get("sent_at"))
    key = pair_key(first, second)

    def update(data):
        prune_expired_locks(data)
        existing_lock = data["project_pair_locks"].get(key)
        if lock_active(existing_lock):
            raise VaultError(
                "channel_locked: %s and %s have message %s pending until %s"
                % (
                    first,
                    second,
                    text(existing_lock.get("message_id")),
                    text(existing_lock.get("expires_at")),
                )
            )
        messages = data["project_messages"]
        if message_id in messages:
            raise VaultError("project message already exists: %s" % message_id)
        messages[message_id] = dict(record)
        data["project_pair_locks"][key] = {
            "pair": key,
            "message_id": message_id,
            "from_project": first,
            "to_project": second,
            "created_at": sent_at,
            "expires_at": add_seconds(
                sent_at,
                PROJECT_MESSAGE_LOCK_SECONDS,
            )
            .astimezone(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
        }
        return dict(messages[message_id])

    return mutate_state(update)


def get_project_message(message_id):
    message_id = text(message_id)
    if not message_id:
        return None
    record = load()["project_messages"].get(message_id)
    if not isinstance(record, dict):
        return None
    try:
        validate_project_message(record)
    except VaultError as exc:
        raise VaultError("%s: %s" % (message_id, exc)) from exc
    return dict(record)


def project_lock(first, second, at=None):
    key = pair_key(first, second)
    lock = load()["project_pair_locks"].get(key)
    return dict(lock) if lock_active(lock, at=at) else None


def reply_project_message(record):
    validate_project_message(record)
    parent_id = text(record.get("parent_id"))
    reply_id = text(record.get("message_id"))

    def update(data):
        messages = data["project_messages"]
        parent = messages.get(parent_id)
        if not isinstance(parent, dict):
            raise VaultError("project message not found: %s" % parent_id)
        try:
            validate_project_message(parent)
        except VaultError as exc:
            raise VaultError("%s: %s" % (parent_id, exc)) from exc
        if text(parent.get("message_type")) != "message":
            raise VaultError("only a top-level project message can be replied to")
        if text(parent.get("status")) == "replied" or text(parent.get("reply_id")):
            raise VaultError("project message already has a reply: %s" % parent_id)
        if (
            text(record.get("from_project")) != text(parent.get("to_project"))
            or text(record.get("to_project")) != text(parent.get("from_project"))
        ):
            raise VaultError("reply projects must reverse the original message")
        if reply_id in messages:
            raise VaultError("project message already exists: %s" % reply_id)

        parent["status"] = "replied"
        parent["reply_id"] = reply_id
        messages[reply_id] = dict(record)
        key = pair_key(parent.get("from_project"), parent.get("to_project"))
        lock = data["project_pair_locks"].get(key)
        cleared = False
        if isinstance(lock, dict) and text(lock.get("message_id")) == parent_id:
            data["project_pair_locks"].pop(key, None)
            cleared = True
        return dict(messages[reply_id]), cleared

    return mutate_state(update)


def update_project_message(message_id, values, clear_lock=False):
    message_id = text(message_id)
    allowed = {
        "status",
        "delivery_state",
        "delivery_reason",
        "delivery_rc",
        "delivery_transport",
        "delivery_detail",
    }
    unexpected = sorted(set(values) - allowed)
    if unexpected:
        raise VaultError(
            "unsupported project message fields: %s" % ", ".join(unexpected)
        )

    def update(data):
        messages = data["project_messages"]
        record = messages.get(message_id)
        if not isinstance(record, dict):
            raise VaultError("project message not found: %s" % message_id)
        record.update(values)
        if clear_lock:
            key = pair_key(record.get("from_project"), record.get("to_project"))
            lock = data["project_pair_locks"].get(key)
            if isinstance(lock, dict) and text(lock.get("message_id")) == message_id:
                data["project_pair_locks"].pop(key, None)
        return dict(record)

    return mutate_state(update)


def public_row(row):
    if not isinstance(row, dict):
        return {}
    return {
        "route_id": text(row.get("route_id")),
        "fingerprint": fingerprint(row.get("route_id")),
        "task": text(row.get("task")),
        "role": text(row.get("role")),
        "client": text(row.get("client")),
        "machine": text(row.get("machine")),
        "created_at": text(row.get("created_at")),
        "updated_at": text(row.get("updated_at")),
        "revoked_at": text(row.get("revoked_at")) or None,
    }


def command_store(args):
    try:
        value = store(
            args.task,
            args.role,
            args.client,
            args.session,
            args.machine,
            args.actor,
        )
    except VaultError as exc:
        print("route-vault: %s" % exc, file=sys.stderr)
        return 1
    row = load()["routes"][value]
    if args.json:
        print(json.dumps(public_row(row), ensure_ascii=True))
    else:
        print(value)
    return 0


def command_get(args):
    row = get(args.route_id)
    if not row:
        print("route-vault: route not found or revoked", file=sys.stderr)
        return 1
    print(json.dumps(row, ensure_ascii=True))
    return 0


def command_find(args):
    row = find(args.task, args.role)
    if not row:
        print("route-vault: route not found", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(public_row(row), ensure_ascii=True))
    else:
        print(row["route_id"])
    return 0


def command_revoke(args):
    try:
        revoke_task(args.task, args.actor)
    except VaultError as exc:
        print("route-vault: %s" % exc, file=sys.stderr)
        return 1
    print("route-vault: revoked %s" % args.task)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="agentops-route-vault")
    subparsers = parser.add_subparsers(dest="command", required=True)

    store_parser = subparsers.add_parser("store")
    store_parser.add_argument("--task", required=True)
    store_parser.add_argument("--role", required=True)
    store_parser.add_argument("--client", required=True)
    store_parser.add_argument("--session", required=True)
    store_parser.add_argument("--machine", required=True)
    store_parser.add_argument("--actor", default="")
    store_parser.add_argument("--json", action="store_true")
    store_parser.set_defaults(handler=command_store)

    get_parser = subparsers.add_parser("get")
    get_parser.add_argument("--route-id", required=True)
    get_parser.set_defaults(handler=command_get)

    find_parser = subparsers.add_parser("find")
    find_parser.add_argument("--task", required=True)
    find_parser.add_argument("--role", required=True)
    find_parser.add_argument("--json", action="store_true")
    find_parser.set_defaults(handler=command_find)

    revoke_parser = subparsers.add_parser("revoke")
    revoke_parser.add_argument("--task", required=True)
    revoke_parser.add_argument("--actor", default="")
    revoke_parser.set_defaults(handler=command_revoke)
    return parser


def main():
    args = build_parser().parse_args()
    try:
        return args.handler(args)
    except VaultError as exc:
        print("route-vault: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
