#!/usr/bin/env python3
"""Manage project anchors backed by human main tasks."""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

import agentops_inherit as inherit_ops

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")
PROJECT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
PROJECT_STATUSES = ("active", "inactive", "retired")


class ProjectError(Exception):
    """Raised when a project operation cannot be completed."""


def text(value):
    return str(value or "").strip()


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


def now_utc():
    override = text(os.environ.get("AGENTOPS_NOW"))
    if override:
        return override
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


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
        raise ProjectError("could not run bd: %s" % exc) from exc


def read_json(args):
    process = run_bd(args)
    if process.returncode != 0:
        raise ProjectError(
            (process.stderr or process.stdout or "bd command failed").strip()[:500]
        )
    try:
        return json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise ProjectError("bd returned invalid JSON") from exc


def normalize_issue(value):
    if isinstance(value, list):
        value = value[0] if value else None
    if not isinstance(value, dict):
        raise ProjectError("bd returned no issue")
    return value


def read_issue(issue_id):
    return normalize_issue(read_json(["show", issue_id, "--json"]))


def list_issues():
    value = read_json(["list", "--all", "--json", "--limit", "0"])
    if not isinstance(value, list):
        raise ProjectError("bd list returned no issue list")
    return [issue for issue in value if isinstance(issue, dict)]


def require_actor():
    actor = text(os.environ.get("AGENTOPS_ACTOR"))
    if not actor:
        raise ProjectError("set AGENTOPS_ACTOR before this operation")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", actor):
        raise ProjectError("AGENTOPS_ACTOR contains unsupported characters")
    return actor


def validate_project_id(value):
    project = text(value)
    if not PROJECT_ID_RE.fullmatch(project):
        raise ProjectError(
            "project ID must start with a letter or digit and contain only "
            "letters, digits, dots, underscores, or hyphens"
        )
    return project


def canonical_root(value, cwd=None, strict=True):
    root = text(value)
    if not root:
        raise ProjectError("project root is required")
    root = os.path.expanduser(root)
    base = os.path.abspath(cwd or os.getcwd())
    if not os.path.isabs(root):
        root = os.path.join(base, root)
    normalized = os.path.normpath(os.path.abspath(root))
    if strict:
        if not os.path.isdir(normalized):
            raise ProjectError("project root is not a directory: %s" % normalized)
        normalized = os.path.realpath(normalized)
    return normalized


def path_key(value):
    return os.path.normcase(os.path.normpath(os.path.realpath(os.path.abspath(value))))


def path_is_within(path, root):
    path_value = path_key(path)
    root_value = path_key(root)
    try:
        return os.path.commonpath([path_value, root_value]) == root_value
    except ValueError:
        return False


def project_record(issue):
    metadata = metadata_of(issue)
    if text(metadata.get("kind")).lower() != "main":
        return None
    if text(metadata.get("owner")) != "human":
        return None
    project = text(metadata.get("project"))
    root = text(metadata.get("project_root"))
    if not project or not root:
        return None
    status = text(metadata.get("project_status")).lower() or "active"
    if status not in PROJECT_STATUSES:
        raise ProjectError("%s has invalid project_status %s" % (issue.get("id"), status))
    return {
        "project": project,
        "root": root,
        "status": status,
        "main_id": text(issue.get("id")),
        "title": text(issue.get("title")),
        "coordinator": text(metadata.get("coordinator")),
        "coordinator_actor": text(metadata.get("coordinator_actor")),
        "registered_at": text(metadata.get("project_registered_at")),
    }


def load_projects(issues=None):
    projects = []
    for issue in issues if issues is not None else list_issues():
        record = project_record(issue)
        if record:
            projects.append(record)

    project_ids = {}
    roots = {}
    for record in projects:
        project_key = record["project"]
        root_key = path_key(record["root"])
        if project_key in project_ids:
            raise ProjectError(
                "project %s is registered by both %s and %s"
                % (record["project"], project_ids[project_key], record["main_id"])
            )
        if root_key in roots:
            raise ProjectError(
                "project root %s is registered by both %s and %s"
                % (record["root"], roots[root_key], record["main_id"])
            )
        project_ids[project_key] = record["main_id"]
        roots[root_key] = record["main_id"]
    return sorted(projects, key=lambda row: (row["project"].lower(), row["main_id"]))


def resolve_current(projects, cwd):
    client_cwd = text(os.environ.get("AGENTOPS_PROJECT_CWD"))
    strict = not client_cwd
    current_root = canonical_root(cwd, strict=strict)
    matches = [row for row in projects if path_is_within(current_root, row["root"])]
    if not matches:
        raise ProjectError("no registered project contains %s" % current_root)
    matches.sort(key=lambda row: len(path_key(row["root"])), reverse=True)
    if len(matches) > 1 and len(path_key(matches[0]["root"])) == len(
        path_key(matches[1]["root"])
    ):
        raise ProjectError(
            "current directory is ambiguous between projects %s and %s"
            % (matches[0]["project"], matches[1]["project"])
        )
    return matches[0]


def update_metadata(actor, issue_id, values, unset=None):
    args = ["--actor", actor, "update", issue_id]
    for key, value in values.items():
        args.extend(["--set-metadata", "%s=%s" % (key, value)])
    for key in unset or []:
        args.extend(["--unset-metadata", key])
    process = run_bd(args)
    if process.returncode != 0:
        raise ProjectError(
            "update %s failed: %s"
            % (
                issue_id,
                (process.stderr or process.stdout or "bd update failed").strip()[:500],
            )
        )
    return process


def find_project(projects, project):
    matches = [row for row in projects if row["project"] == project]
    if not matches:
        raise ProjectError("project is not registered: %s" % project)
    return matches[0]


def register_project(args):
    actor = require_actor()
    project = validate_project_id(args.project)
    issue = read_issue(args.main)
    metadata = metadata_of(issue)
    if text(issue.get("status")).lower() == "closed":
        raise ProjectError("%s is closed" % args.main)
    if text(metadata.get("kind")).lower() != "main":
        raise ProjectError("%s is not a human main task" % args.main)
    if text(metadata.get("owner")) != "human":
        raise ProjectError("%s does not have owner=human" % args.main)
    if text(metadata.get("parent")):
        raise ProjectError("%s must not have a parent" % args.main)
    if not text(metadata.get("coordinator_actor")):
        raise ProjectError("%s has no registered coordinator" % args.main)
    if not text(metadata.get("coordinator_route_id")):
        raise ProjectError("%s has no coordinator route" % args.main)
    if actor != text(metadata.get("coordinator_actor")):
        raise ProjectError(
            "%s is registered to coordinator actor %s"
            % (args.main, metadata.get("coordinator_actor"))
        )

    client_cwd = text(os.environ.get("AGENTOPS_PROJECT_CWD"))
    root = canonical_root(args.root, cwd=client_cwd or ROOT, strict=not client_cwd)
    existing_project = text(metadata.get("project"))
    if existing_project and existing_project != project:
        raise ProjectError(
            "%s already belongs to project %s" % (args.main, existing_project)
        )
    existing_root = text(metadata.get("project_root"))
    if existing_root and path_key(existing_root) != path_key(root):
        raise ProjectError(
            "%s already has project root %s" % (args.main, existing_root)
        )

    projects = load_projects()
    for record in projects:
        if record["main_id"] == args.main:
            continue
        if record["project"] == project:
            raise ProjectError(
                "project %s is already registered by %s"
                % (project, record["main_id"])
            )
        if path_key(record["root"]) == path_key(root):
            raise ProjectError(
                "project root %s is already registered by %s"
                % (root, record["main_id"])
            )

    existing_status = text(metadata.get("project_status")).lower()
    if existing_status == "retired":
        raise ProjectError("%s is retired" % project)
    registered_at = text(metadata.get("project_registered_at")) or now_utc()
    result = {
        "project": project,
        "main_id": args.main,
        "root": root,
        "status": existing_status or "active",
        "registered_at": registered_at,
        "dry_run": bool(args.dry_run),
    }
    if args.dry_run:
        return result
    update_metadata(
        actor,
        args.main,
        {
            "project": project,
            "project_root": root,
            "project_status": result["status"],
            "project_registered_at": registered_at,
        },
    )
    return result


def command_register(args):
    result = register_project(args)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        verb = "would register" if result["dry_run"] else "registered"
        print(
            "%s project %s on %s: %s"
            % (verb, result["project"], result["main_id"], result["root"])
        )
    return 0


def command_current(args):
    cwd = text(os.environ.get("AGENTOPS_PROJECT_CWD")) or os.getcwd()
    project = resolve_current(load_projects(), cwd)
    if args.json:
        print(json.dumps(project, ensure_ascii=False))
    else:
        print(
            "%s\t%s\t%s\t%s"
            % (
                project["project"],
                project["status"],
                project["main_id"],
                project["root"],
            )
        )
    return 0


def command_list(args):
    projects = load_projects()
    if args.active:
        projects = [row for row in projects if row["status"] == "active"]
    if args.json:
        print(json.dumps({"projects": projects}, ensure_ascii=False))
        return 0
    if not projects:
        print("no projects registered")
        return 0
    for project in projects:
        print(
            "%s\t%s\t%s\t%s"
            % (
                project["project"],
                project["status"],
                project["main_id"],
                project["root"],
            )
        )
    return 0


def command_inherit(args):
    require_actor()
    project = find_project(load_projects(), args.project)
    inherit_args = argparse.Namespace(
        main=project["main_id"],
        session=args.session,
        signature=args.signature,
        dry_run=args.dry_run,
        json=args.json,
    )
    try:
        result = inherit_ops.inherit(inherit_args)
    except inherit_ops.InheritError as exc:
        raise ProjectError(str(exc)) from exc
    result["project"] = project["project"]
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(
            "project %s uses %s"
            % (project["project"], project["main_id"])
        )
        inherit_ops.print_result(result, False)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="ao project")
    subparsers = parser.add_subparsers(dest="command", required=True)

    register = subparsers.add_parser(
        "register", help="register a project on an existing human main"
    )
    register.add_argument("project")
    register.add_argument("--root", required=True)
    register.add_argument("--main", required=True)
    register.add_argument("--json", action="store_true")
    register.add_argument("--dry-run", action="store_true")
    register.set_defaults(handler=command_register)

    current = subparsers.add_parser(
        "current", help="show the project containing the current directory"
    )
    current.add_argument("--json", action="store_true")
    current.set_defaults(handler=command_current)

    list_projects = subparsers.add_parser("list", help="list registered projects")
    list_projects.add_argument("--active", action="store_true")
    list_projects.add_argument("--json", action="store_true")
    list_projects.set_defaults(handler=command_list)

    inherit = subparsers.add_parser(
        "inherit", help="inherit a project's human-main coordinator route"
    )
    inherit.add_argument("project")
    inherit.add_argument("--session", required=True)
    inherit.add_argument("--signature", default="")
    inherit.add_argument("--json", action="store_true")
    inherit.add_argument("--dry-run", action="store_true")
    inherit.set_defaults(handler=command_inherit)
    return parser


def main():
    args = build_parser().parse_args()
    try:
        return args.handler(args)
    except ProjectError as exc:
        print("project: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
