#!/usr/bin/env python3
"""Bounded task list and summary/detail views for the grouped AO CLI."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")
SESSION_KEYS = {"coordinator_session", "worker_session", "reviewer_session", "session", "session_id"}


def sanitize(value):
    if isinstance(value, dict):
        return {key: sanitize(item) for key, item in value.items() if key not in SESSION_KEYS}
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, str):
        return re.sub(r"(?i)\b(?:rt|nt)_[a-z0-9]+\b", "[redacted]", value)
    return value


def run(arguments):
    process = subprocess.run([BD, *arguments], cwd=ROOT, capture_output=True, text=True, check=False)
    if process.returncode != 0:
        sys.stderr.write(process.stderr or process.stdout)
        raise SystemExit(process.returncode)
    try:
        return json.loads(process.stdout)
    except ValueError:
        sys.stdout.write(process.stdout)
        return None


def one(value):
    if isinstance(value, list):
        return value[0] if value else {}
    return value if isinstance(value, dict) else {}


def metadata(task):
    value = task.get("metadata") or {}
    if isinstance(value, dict):
        return value
    try:
        value = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def summary(task):
    meta = metadata(task)
    return sanitize({
        "id": task.get("id"),
        "title": task.get("title"),
        "status": task.get("status"),
        "project": meta.get("project"),
        "ownerRole": meta.get("ownerRole"),
        "workerRole": meta.get("workerRole"),
        "private": meta.get("private"),
        "assignee": task.get("assignee"),
        "updated_at": task.get("updated_at"),
        "description": task.get("description"),
    })


def command_show(args):
    task = one(run(["show", args.task, "--json", *(["--include-comments"] if args.detail else [])]))
    output = sanitize(task if args.detail else summary(task))
    print(json.dumps(output, ensure_ascii=False, sort_keys=True))


def command_list(args):
    rows = run(["list", "--all", "--json", "--limit", "0"])
    rows = rows if isinstance(rows, list) else []
    selected = []
    for task in rows:
        if args.status and str(task.get("status") or "").lower() != args.status:
            continue
        meta = metadata(task)
        if args.project and str(meta.get("project") or "") != args.project:
            continue
        if args.role and args.role not in (str(meta.get("ownerRole") or ""), str(meta.get("workerRole") or "")):
            continue
        selected.append(task)
    selected.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    page = selected[args.offset : args.offset + args.limit]
    result = {
        "items": [summary(item) for item in page],
        "offset": args.offset,
        "limit": args.limit,
        "next_offset": args.offset + args.limit if args.offset + args.limit < len(selected) else None,
        "total": len(selected),
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ao task")
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("show", help="show a task summary")
    show.add_argument("task")
    show.add_argument("--detail", action="store_true")
    show.set_defaults(handler=command_show)
    listing = commands.add_parser("list", help="list open tasks")
    listing.add_argument("--status", default="open")
    listing.add_argument("--project")
    listing.add_argument("--role", help="filter by work role/scope")
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0)
    listing.set_defaults(handler=command_list)
    args = parser.parse_args(argv)
    if args.command == "list" and (args.limit < 1 or args.limit > 200 or args.offset < 0):
        parser.error("limit must be 1..200 and offset must be non-negative")
    return args.handler(args) or 0


if __name__ == "__main__":
    raise SystemExit(main())
