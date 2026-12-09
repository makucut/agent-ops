#!/usr/bin/env python3
"""Store agent session routes outside issue metadata.

The vault is authority-local state. Issue metadata keeps only an opaque route
ID and a short fingerprint, so normal task reads cannot recover a session.
"""

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sys
import tempfile
from datetime import datetime, timezone


DEFAULT_VAULT = os.path.expanduser("~/.local/state/agent-ops/route-vault.json")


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
        return {"version": 1, "routes": {}}
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError) as exc:
        raise VaultError("cannot read route vault %s: %s" % (path, exc)) from exc
    if not isinstance(value, dict) or not isinstance(value.get("routes"), dict):
        raise VaultError("route vault must contain a routes object")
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

    data = load()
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
            write(data)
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
    write(data)
    return new_id


def get(route_id_value):
    route_id_value = text(route_id_value)
    if not route_id_value:
        return None
    row = load()["routes"].get(route_id_value)
    if not isinstance(row, dict) or text(row.get("revoked_at")):
        return None
    return row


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
    data = load()
    changed = False
    for row in data["routes"].values():
        if not isinstance(row, dict) or text(row.get("task")) != task:
            continue
        if not text(row.get("revoked_at")):
            row["revoked_at"] = now_utc()
            row["revoked_by"] = text(actor)
            changed = True
    if changed:
        write(data)
    return changed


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
