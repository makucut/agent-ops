#!/usr/bin/env python3
"""Register, list, revoke, and authenticate external work passwords."""

import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from datetime import datetime, timedelta, timezone

import agentops_route_vault as vault
import agentops_web


ACTOR_RE = re.compile(r"[A-Za-z0-9._@-]+")
CAPABILITIES = ["read", "comment", "claim", "notify", "create", "admin"]
DEFAULT_CAPABILITIES = ["read", "claim", "comment"]


class AccessError(Exception):
    """Raised for a user-facing work access error."""


def text(value):
    return str(value or "").strip()


def now_datetime():
    override = text(os.environ.get("AGENTOPS_NOW"))
    if override:
        return parse_timestamp(override)
    return datetime.now(timezone.utc).replace(microsecond=0)


def canonical_timestamp(value):
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def parse_timestamp(value):
    candidate = text(value)
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise AccessError("invalid ISO-8601 timestamp: %s" % value) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0)


def parse_expiry(value):
    candidate = text(value)
    if not candidate:
        return None
    match = re.fullmatch(r"([1-9][0-9]*)([mhd])", candidate.lower())
    if match:
        amount = int(match.group(1))
        unit = match.group(2)
        delta = {
            "m": timedelta(minutes=amount),
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
        }[unit]
        expires = now_datetime() + delta
    else:
        expires = parse_timestamp(candidate)
    if expires <= now_datetime():
        raise AccessError("expiry must be in the future")
    return canonical_timestamp(expires)


def require_actor():
    actor = text(os.environ.get("AGENTOPS_ACTOR"))
    if not actor or not ACTOR_RE.fullmatch(actor):
        raise AccessError("set AGENTOPS_ACTOR to a valid session ID")
    return actor


def normalize_password(value):
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AccessError("work password must be valid UTF-8") from exc
    password = str(value or "")
    if password.endswith("\r\n"):
        password = password[:-2]
    elif password.endswith("\n"):
        password = password[:-1]
    if not password:
        raise AccessError("work password must not be empty")
    if any(character in password for character in ("\x00", "\r", "\n")):
        raise AccessError("work password must be one header-safe line")
    return password


def read_password(stdin=False):
    if stdin:
        return normalize_password(sys.stdin.buffer.read())
    return normalize_password(getpass.getpass("Work permission password: "))


def digest(password, key_hex):
    try:
        key = bytes.fromhex(key_hex)
    except ValueError as exc:
        raise AccessError("authority work-password key is invalid") from exc
    return hmac.new(key, password.encode("utf-8"), hashlib.sha256).hexdigest()


def ensure_hmac_key(state):
    key_hex = text(state.get("work_access_hmac_key"))
    if not key_hex:
        key_hex = secrets.token_hex(32)
        state["work_access_hmac_key"] = key_hex
    try:
        if len(bytes.fromhex(key_hex)) < 32:
            raise ValueError
    except ValueError as exc:
        raise AccessError("authority work-password key is invalid") from exc
    return key_hex


def is_expired(row, current=None):
    expires_at = text(row.get("expires_at"))
    if not expires_at:
        return False
    return parse_timestamp(expires_at) <= (current or now_datetime())


def is_active(row, current=None):
    return not text(row.get("revoked_at")) and not is_expired(row, current=current)


def public_access(row):
    return {
        "access_id": text(row.get("access_id")),
        "name": text(row.get("name")),
        "projects": list(row.get("projects") or []),
        "capabilities": list(row.get("capabilities") or DEFAULT_CAPABILITIES),
        "created_at": text(row.get("created_at")),
        "expires_at": text(row.get("expires_at")) or None,
        "last_used_at": text(row.get("last_used_at")) or None,
        "revoked_at": text(row.get("revoked_at")) or None,
        "revoke_reason": text(row.get("revoke_reason")) or None,
        "active": is_active(row),
    }


def registered_project_ids():
    try:
        issues = agentops_web.BdClient().list_issues()
    except agentops_web.WebDataError as exc:
        raise AccessError(str(exc)) from exc
    projects = {}
    for issue in issues:
        metadata = agentops_web.metadata_of(issue)
        if text(metadata.get("kind")).lower() != "main":
            continue
        if text(metadata.get("owner")) != "human":
            continue
        project = text(metadata.get("project"))
        if project:
            projects[project] = text(issue.get("id"))
    return projects


def normalize_projects(values):
    projects = []
    for value in values:
        project = text(value)
        if project and project not in projects:
            projects.append(project)
    if not projects:
        raise AccessError("at least one --project is required")
    registered = registered_project_ids()
    missing = [project for project in projects if project not in registered]
    if missing:
        raise AccessError("unknown project: %s" % ", ".join(missing))
    return projects


def normalize_name(value):
    name = text(value)
    if not name:
        raise AccessError("--name is required")
    if len(name) > 120 or any(ord(character) < 32 for character in name):
        raise AccessError("access name must be one printable line under 120 characters")
    return name


def normalize_capabilities(values):
    values = list(values or DEFAULT_CAPABILITIES)
    normalized = []
    for value in values:
        capability = text(value).lower()
        if capability not in CAPABILITIES:
            raise AccessError("unknown capability: %s" % value)
        if capability not in normalized:
            normalized.append(capability)
    if not normalized:
        raise AccessError("at least one capability is required")
    return normalized


def register(name, projects, expires, password, actor, capabilities=None):
    password = normalize_password(password)
    name = normalize_name(name)
    projects = normalize_projects(projects)
    capabilities = normalize_capabilities(capabilities)
    expires_at = parse_expiry(expires)

    def update(state):
        key_hex = ensure_hmac_key(state)
        password_digest = digest(password, key_hex)
        current = now_datetime()
        for row in state["work_accesses"].values():
            if not isinstance(row, dict) or not is_active(row, current=current):
                continue
            existing = text(row.get("digest"))
            if existing and hmac.compare_digest(existing, password_digest):
                raise AccessError("an active registration already uses this password")
        access_id = "wa_" + secrets.token_hex(8)
        while access_id in state["work_accesses"]:
            access_id = "wa_" + secrets.token_hex(8)
        row = {
            "access_id": access_id,
            "name": name,
            "projects": projects,
            "capabilities": capabilities,
            "digest": password_digest,
            "created_at": vault.now_utc(),
            "created_by": actor,
            "expires_at": expires_at,
            "last_used_at": None,
            "revoked_at": None,
            "revoked_by": None,
            "revoke_reason": None,
        }
        state["work_accesses"][access_id] = row
        return row

    return public_access(vault.mutate_state(update))


def list_accesses(include_revoked=True):
    current = now_datetime()
    rows = []
    for row in vault.load()["work_accesses"].values():
        if not isinstance(row, dict):
            continue
        if not include_revoked and not is_active(row, current=current):
            continue
        rows.append(public_access(row))
    rows.sort(
        key=lambda row: (
            row["created_at"],
            row["access_id"],
        ),
        reverse=True,
    )
    return rows


def revoke(password, actor, reason=""):
    password = normalize_password(password)
    reason = text(reason)[:500]

    def update(state):
        key_hex = text(state.get("work_access_hmac_key"))
        if not key_hex:
            raise AccessError("no active work password matches the supplied value")
        password_digest = digest(password, key_hex)
        current = now_datetime()
        matches = []
        for row in state["work_accesses"].values():
            if not isinstance(row, dict) or not is_active(row, current=current):
                continue
            existing = text(row.get("digest"))
            if existing and hmac.compare_digest(existing, password_digest):
                matches.append(row)
        if not matches:
            raise AccessError("no active work password matches the supplied value")
        if len(matches) != 1:
            raise AccessError("work password state is ambiguous")
        row = matches[0]
        row["revoked_at"] = vault.now_utc()
        row["revoked_by"] = actor
        row["revoke_reason"] = reason or None
        return public_access(row)

    return vault.mutate_state(update)


def authenticate(password, touch=True):
    try:
        password = normalize_password(password)
    except AccessError:
        return None
    state = vault.load()
    key_hex = text(state.get("work_access_hmac_key"))
    if not key_hex:
        return None
    candidate = digest(password, key_hex)
    current = now_datetime()
    match_id = None
    inactive_match_id = None
    for access_id, row in state["work_accesses"].items():
        if not isinstance(row, dict):
            continue
        existing = text(row.get("digest"))
        if existing and hmac.compare_digest(existing, candidate):
            resolved_id = text(row.get("access_id")) or text(access_id)
            if is_active(row, current=current):
                match_id = resolved_id
            else:
                inactive_match_id = resolved_id
            break
    if not match_id:
        if inactive_match_id:
            audit(
                inactive_match_id, "authenticate", "denied",
                "token_revoked_or_expired",
            )
        return None
    if touch:
        def update(value):
            row = value["work_accesses"].get(match_id)
            if not isinstance(row, dict) or not is_active(row, current=current):
                raise AccessError("work password is no longer active")
            row["last_used_at"] = vault.now_utc()
            return row

        row = vault.mutate_state(update)
    else:
        row = state["work_accesses"][match_id]
    result = public_access(row)
    result["authorization"] = "Bearer"
    return result


def allows(access, capability):
    capabilities = set(access.get("capabilities") or DEFAULT_CAPABILITIES)
    return capability in capabilities or "admin" in capabilities


def audit(access_id, action, outcome, reason, project="", task_id=""):
    entry = {
        "access_id": text(access_id) or "unknown",
        "action": text(action),
        "outcome": text(outcome),
        "reason": text(reason),
        "project": text(project),
        "task_id": text(task_id),
        "at": vault.now_utc(),
    }

    def update(state):
        rows = state.setdefault("web_audit", [])
        rows.append(entry)
        del rows[:-1000]
        return entry

    return vault.mutate_state(update)


def project_allowed(access, project):
    return text(project) in set(access.get("projects") or [])


def print_access(row):
    print("access-id: %s" % row["access_id"])
    print("name: %s" % row["name"])
    print("projects: %s" % ",".join(row["projects"]))
    print("capabilities: %s" % ",".join(row["capabilities"]))
    print("created-at: %s" % row["created_at"])
    print("expires-at: %s" % (row["expires_at"] or "never"))
    if row.get("revoked_at"):
        print("revoked-at: %s" % row["revoked_at"])


def command_register(args):
    actor = require_actor()
    row = register(
        args.name,
        args.project,
        args.expires,
        read_password(stdin=args.stdin),
        actor,
        capabilities=args.capability,
    )
    if args.json:
        print(json.dumps(row, indent=2, sort_keys=True))
    else:
        print_access(row)


def command_list(args):
    rows = list_accesses(include_revoked=not args.active_only)
    if args.json:
        print(json.dumps(rows, indent=2, sort_keys=True))
        return
    if not rows:
        print("No work-password registrations.")
        return
    for index, row in enumerate(rows):
        if index:
            print()
        print_access(row)


def command_revoke(args):
    actor = require_actor()
    row = revoke(
        read_password(stdin=args.stdin),
        actor,
        reason=args.reason,
    )
    if args.json:
        print(json.dumps(row, indent=2, sort_keys=True))
    else:
        print_access(row)


def build_parser():
    parser = argparse.ArgumentParser(prog="ao web access")
    subparsers = parser.add_subparsers(dest="command", required=True)

    register_parser = subparsers.add_parser("register")
    register_parser.add_argument("--name", required=True)
    register_parser.add_argument("--project", action="append", required=True)
    register_parser.add_argument("--expires")
    register_parser.add_argument(
        "--capability", action="append", choices=CAPABILITIES,
        help="grant one capability; repeat for multiple grants",
    )
    register_parser.add_argument("--stdin", action="store_true")
    register_parser.add_argument("--json", action="store_true")
    register_parser.set_defaults(handler=command_register)

    list_parser = subparsers.add_parser("list")
    list_parser.add_argument("--active-only", action="store_true")
    list_parser.add_argument("--json", action="store_true")
    list_parser.set_defaults(handler=command_list)

    revoke_parser = subparsers.add_parser("revoke")
    revoke_parser.add_argument("--reason")
    revoke_parser.add_argument("--stdin", action="store_true")
    revoke_parser.add_argument("--json", action="store_true")
    revoke_parser.set_defaults(handler=command_revoke)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except (AccessError, vault.VaultError) as exc:
        print("Agent Ops web access: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
