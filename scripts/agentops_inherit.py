#!/usr/bin/env python3
"""Inherit coordinator routing for a human main task."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

import agentops_route_vault as route_vault

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(SCRIPT_DIR)
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")


class InheritError(Exception):
    """Raised when the inheritance request cannot be completed."""


def text(value):
    return str(value or "").strip()


def metadata_of(issue):
    metadata = issue.get("metadata") or {}
    if isinstance(metadata, dict):
        return metadata
    if isinstance(metadata, str):
        try:
            value = json.loads(metadata)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}
    return {}


def fingerprint(value):
    return hashlib.sha256(text(value).encode("utf-8")).hexdigest()[:12]


def now_utc():
    override = text(os.environ.get("AGENTOPS_NOW"))
    if override:
        return override
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def require_actor():
    actor = text(os.environ.get("AGENTOPS_ACTOR"))
    if not actor:
        raise InheritError("set AGENTOPS_ACTOR before this operation")
    if not re.fullmatch(r"[A-Za-z0-9._@-]+", actor):
        raise InheritError("AGENTOPS_ACTOR contains unsupported characters")
    return actor


def validate_session(value):
    session = text(value)
    if not session:
        raise InheritError("--session is required")
    if any(character.isspace() for character in session):
        raise InheritError("--session must not contain whitespace")
    return session


def parse_signature(value):
    signature = text(value)
    if not signature or signature == "human":
        raise InheritError("--signature must look like model/client@machine")
    identity, separator, machine = signature.rpartition("@")
    if not separator or not identity or not machine or "/" not in identity:
        raise InheritError("--signature must look like model/client@machine")
    model, client = identity.rsplit("/", 1)
    if not model or not client or any(character.isspace() for character in signature):
        raise InheritError("--signature must look like model/client@machine")
    return signature, client, machine


def run_bd(args, input_text=None):
    try:
        return subprocess.run(
            [BD, *args],
            cwd=ROOT,
            input=input_text,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise InheritError("could not run bd: %s" % exc) from exc


def read_json(args):
    process = run_bd(args)
    if process.returncode != 0:
        raise InheritError(
            (process.stderr or process.stdout or "bd command failed").strip()[:500]
        )
    try:
        return json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise InheritError("bd returned invalid JSON") from exc


def normalize_issue(value):
    if isinstance(value, list):
        value = value[0] if value else None
    if not isinstance(value, dict):
        raise InheritError("bd returned no issue")
    return value


def read_issue(issue_id):
    return normalize_issue(read_json(["show", issue_id, "--json"]))


def read_children(issue_id):
    value = read_json(["children", issue_id, "--json"])
    if not isinstance(value, list):
        raise InheritError("bd children returned no issue list")
    return [item for item in value if isinstance(item, dict)]


def read_comments(issue_id):
    try:
        value = read_json(["comments", issue_id, "--json"])
    except InheritError:
        return []
    return value if isinstance(value, list) else []


def values_differ(metadata, values):
    for key, value in values.items():
        if text(metadata.get(key)) != text(value):
            return True
    return False


def update_issue(actor, issue_id, values, unset=None):
    if not values:
        return
    args = ["--actor", actor, "update", issue_id]
    for key, value in values.items():
        args.extend(["--set-metadata", "%s=%s" % (key, value)])
    for key in unset or []:
        args.extend(["--unset-metadata", key])
    process = run_bd(args)
    if process.returncode != 0:
        raise InheritError(
            "update %s failed: %s"
            % (
                issue_id,
                (process.stderr or process.stdout or "bd update failed").strip()[:500],
            )
        )


def add_inherit_comment(actor, issue_id, fields):
    lines = ["```handoff inherit"]
    lines.extend("%s: %s" % item for item in fields.items())
    lines.append("```")
    process = run_bd(
        ["--actor", actor, "comment", issue_id, "--stdin"],
        input_text="\n".join(lines) + "\n",
    )
    if process.returncode != 0:
        raise InheritError(
            "comment %s failed: %s"
            % (
                issue_id,
                (process.stderr or process.stdout or "bd comment failed").strip()[:500],
            )
        )


def matching_inherit_comment(
    comments, issue_id, actor, session_fingerprint, signature
):
    expected = {
        "task": issue_id,
        "new-actor": actor,
        "new-session-fingerprint": session_fingerprint,
        "signature": signature,
    }
    for comment in comments:
        body = text(comment.get("text"))
        if "handoff inherit" not in body:
            continue
        found = {}
        for line in body.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            found[key.strip().lower()] = value.strip()
        if all(found.get(key) == value for key, value in expected.items()):
            return True
    return False


def build_plan(args):
    actor = require_actor()
    main_id = text(args.main)
    if not main_id:
        raise InheritError("a main task ID is required")

    new_session = validate_session(args.session)
    main = read_issue(main_id)
    metadata = metadata_of(main)
    if text(main.get("status")).lower() == "closed":
        raise InheritError("%s is closed" % main_id)
    if text(metadata.get("kind")).lower() != "main":
        raise InheritError("%s is not a human main task" % main_id)
    if text(metadata.get("owner")) != "human":
        raise InheritError("%s does not have owner=human" % main_id)
    if text(metadata.get("parent")):
        raise InheritError("%s must not have a parent" % main_id)

    existing_route_id = text(metadata.get("coordinator_route_id"))
    existing_route = None
    if existing_route_id:
        try:
            existing_route = route_vault.get(existing_route_id)
        except route_vault.VaultError:
            existing_route = None
    old_session = text(metadata.get("coordinator_session"))
    if not old_session and existing_route:
        old_session = text(existing_route.get("session"))
    if not old_session:
        raise InheritError(
            "%s has no coordinator_session; the old coordinator must leave one"
            % main_id
        )
    old_actor = text(metadata.get("coordinator_actor"))
    old_signature = text(metadata.get("coordinator"))
    new_signature, new_client, new_machine = parse_signature(
        args.signature or old_signature
    )
    old_fingerprint = fingerprint(old_session)
    new_fingerprint = fingerprint(new_session)

    main_already_inherited = (
        text(metadata.get("coordinator_actor")) == actor
        and text(metadata.get("coordinator")) == new_signature
        and (
            (
                existing_route_id
                and existing_route
                and text(existing_route.get("session")) == new_session
            )
            or (
                not existing_route_id
                and text(metadata.get("coordinator_session")) == new_session
            )
        )
    )
    if main_already_inherited:
        from_actor = text(metadata.get("handoff_from_actor")) or old_actor
        from_fingerprint = (
            text(metadata.get("handoff_from_session_fingerprint"))
            or old_fingerprint
        )
    else:
        from_actor = old_actor
        from_fingerprint = old_fingerprint

    if main_already_inherited and existing_route_id:
        new_route_id = existing_route_id
    elif args.dry_run:
        new_route_id = "rt_dry_run"
    else:
        new_route_id = route_vault.store(
            main_id,
            "coordinator",
            new_client,
            new_session,
            new_machine,
            actor,
        )

    children = read_children(main_id)
    active = []
    closed_ids = []
    for child in children:
        child_id = text(child.get("id"))
        child_metadata = metadata_of(child)
        parent = text(child_metadata.get("parent"))
        if parent and parent != main_id:
            raise InheritError(
                "%s belongs to parent %s, not %s" % (child_id, parent, main_id)
            )
        if not child_id:
            continue
        if text(child.get("status")).lower() == "closed":
            closed_ids.append(child_id)
            continue
        owner = text(child_metadata.get("owner"))
        if owner and owner not in (old_signature, new_signature):
            raise InheritError(
                "%s is owned by %s, not the coordinator" % (child_id, owner)
            )
        values = {
            "owner": new_signature,
            "owner_actor": actor,
            "coordinator": new_signature,
            "coordinator_actor": actor,
            "coordinator_route_id": new_route_id,
            "coordinator_route_fingerprint": route_vault.fingerprint(new_route_id),
            "coordinator_client": new_client,
            "coordinator_machine": new_machine,
        }
        active.append(
            {
                "id": child_id,
                "values": values,
                "unset": ["coordinator_session"],
                "changed": values_differ(child_metadata, values),
            }
        )

    main_values = {
        "coordinator": new_signature,
        "coordinator_actor": actor,
        "coordinator_route_id": new_route_id,
        "coordinator_route_fingerprint": route_vault.fingerprint(new_route_id),
        "coordinator_client": new_client,
        "coordinator_machine": new_machine,
        "handoff_at": (
            text(metadata.get("handoff_at"))
            if main_already_inherited
            else now_utc()
        ),
        "handoff_from_actor": from_actor,
        "handoff_from_session_fingerprint": from_fingerprint,
    }
    main_changed = values_differ(metadata, main_values)
    comments = read_comments(main_id)
    comment_needed = not matching_inherit_comment(
        comments, main_id, actor, new_fingerprint, new_signature
    )
    changed_ids = [item["id"] for item in active if item["changed"]]
    if main_changed:
        changed_ids.append(main_id)

    return {
        "actor": actor,
        "task": main_id,
        "old_actor": from_actor,
        "new_actor": actor,
        "signature": new_signature,
        "old_session_fingerprint": from_fingerprint,
        "new_session_fingerprint": new_fingerprint,
        "active_children": active,
        "closed_children": closed_ids,
        "main_values": main_values,
        "main_unset": ["coordinator_session"],
        "route_id": new_route_id,
        "main_changed": main_changed,
        "comment_needed": comment_needed,
        "changed_ids": changed_ids,
        "main_already_inherited": main_already_inherited,
    }


def verify_target(plan):
    new_session_fingerprint = plan["new_session_fingerprint"]
    main = read_issue(plan["task"])
    metadata = metadata_of(main)
    if text(metadata.get("coordinator_actor")) != plan["actor"]:
        raise InheritError("verification failed: main coordinator_actor")
    if text(metadata.get("coordinator_route_id")) != plan["route_id"]:
        raise InheritError("verification failed: main coordinator_route_id")
    if text(metadata.get("coordinator_route_fingerprint")) != route_vault.fingerprint(
        plan["route_id"]
    ):
        raise InheritError("verification failed: main coordinator_route_fingerprint")
    if text(metadata.get("coordinator")) != plan["signature"]:
        raise InheritError("verification failed: main coordinator signature")

    children = {text(item.get("id")): item for item in read_children(plan["task"])}
    for expected in plan["active_children"]:
        child = children.get(expected["id"])
        if not child:
            raise InheritError("verification failed: child %s missing" % expected["id"])
        child_metadata = metadata_of(child)
        if text(child_metadata.get("coordinator_actor")) != plan["actor"]:
            raise InheritError(
                "verification failed: child %s coordinator_actor" % expected["id"]
            )
        if text(child_metadata.get("coordinator_route_id")) != plan["route_id"]:
            raise InheritError(
                "verification failed: child %s coordinator_route_id" % expected["id"]
            )
        if text(child_metadata.get("coordinator")) != plan["signature"]:
            raise InheritError(
                "verification failed: child %s coordinator signature" % expected["id"]
            )


def public_result(plan, dry_run, comment_written):
    return {
        "task": plan["task"],
        "old_actor": plan["old_actor"],
        "new_actor": plan["new_actor"],
        "signature": plan["signature"],
        "route_id": plan["route_id"],
        "old_session_fingerprint": plan["old_session_fingerprint"],
        "new_session_fingerprint": plan["new_session_fingerprint"],
        "active_subtasks": [item["id"] for item in plan["active_children"]],
        "closed_subtasks": plan["closed_children"],
        "changed": plan["changed_ids"],
        "dry_run": dry_run,
        "already_inherited": plan["main_already_inherited"]
        and not plan["changed_ids"],
        "comment_written": comment_written,
    }


def inherit(args):
    plan = build_plan(args)
    if args.dry_run:
        return public_result(plan, True, False)

    for item in plan["active_children"]:
        if item["changed"]:
            update_issue(
                plan["actor"], item["id"], item["values"], item.get("unset")
            )
    if plan["main_changed"]:
        update_issue(
            plan["actor"],
            plan["task"],
            plan["main_values"],
            plan.get("main_unset"),
        )

    verify_target(plan)

    comment_written = False
    if plan["comment_needed"]:
        add_inherit_comment(
            plan["actor"],
            plan["task"],
            {
                "task": plan["task"],
                "old-actor": plan["old_actor"],
                "new-actor": plan["new_actor"],
                "old-session-fingerprint": plan["old_session_fingerprint"],
                "new-session-fingerprint": plan["new_session_fingerprint"],
                "signature": plan["signature"],
                "subtasks": ",".join(
                    item["id"] for item in plan["active_children"]
                )
                or "none",
                "at": now_utc(),
            },
        )
        comment_written = True

    return public_result(plan, False, comment_written)


def print_result(result, as_json):
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return
    mode = "planned" if result["dry_run"] else "inherited"
    print(
        "%s %s: %s -> %s"
        % (
            mode,
            result["task"],
            result["old_actor"] or "unknown",
            result["new_actor"],
        )
    )
    print(
        "session: %s -> %s"
        % (
            result["old_session_fingerprint"],
            result["new_session_fingerprint"],
        )
    )
    print("active subtasks: %s" % (", ".join(result["active_subtasks"]) or "none"))
    if result["closed_subtasks"]:
        print("closed subtasks unchanged: %s" % ", ".join(result["closed_subtasks"]))
    if result["dry_run"]:
        print("changed: %s" % (", ".join(result["changed"]) or "nothing"))
    elif result["already_inherited"]:
        print("already inherited; no changes")
    else:
        print("changed: %s" % (", ".join(result["changed"]) or "nothing"))


def build_parser():
    parser = argparse.ArgumentParser(prog="ao handoff-inherit")
    parser.add_argument("main", help="human main task ID")
    parser.add_argument("--session", required=True, help="new coordinator session")
    parser.add_argument("--signature", default="", help="new model/client@machine")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def main():
    args = build_parser().parse_args()
    try:
        result = inherit(args)
    except InheritError as exc:
        print("handoff-inherit: %s" % exc, file=sys.stderr)
        return 2
    print_result(result, args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
