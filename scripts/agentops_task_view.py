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


def run(arguments, strict=False):
    process = subprocess.run([BD, *arguments], cwd=ROOT, capture_output=True, text=True, check=False)
    if process.returncode != 0:
        sys.stderr.write(process.stderr or process.stdout)
        raise SystemExit(process.returncode)
    try:
        return json.loads(process.stdout)
    except ValueError:
        if strict:
            raise SystemExit("compact: invalid storage response")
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
    result = sanitize({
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
    if task.get("status") == "blocked":
        from agentops_web_read import block_reason
        result["blocked_reason"] = block_reason(task, task.get("comments") or []) or "原因待补"
    return result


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
    show.add_argument("task", nargs="+")
    show.add_argument("--last", type=int)
    show.add_argument("--evidence")
    show.add_argument("--detail", action="store_true")
    show.set_defaults(handler=command_show)
    listing = commands.add_parser("list", help="list open tasks")
    listing.add_argument("--json", action="store_true")
    listing.add_argument("--status")
    listing.add_argument("--project")
    listing.add_argument("--role", help="filter by work role/scope")
    listing.add_argument("--limit", type=int)
    listing.add_argument("--offset", type=int, default=0)
    listing.set_defaults(handler=command_list)
    board = commands.add_parser("board", allow_abbrev=False)
    form = board.add_mutually_exclusive_group()
    form.add_argument("--json", action="store_true")
    form.add_argument("--text", action="store_true")
    board.add_argument("--since")
    board.add_argument("--snapshot", help="continuation from the previous board page")
    board.add_argument("--limit", type=int)
    board.add_argument("--offset", type=int, default=0)
    for command in (listing, show, board):
        command.add_argument("--compact", action="store_true")
    args = parser.parse_args(argv)
    terminal = os.getenv("AO_VIEW_TTY") == "1" or sys.stdout.isatty()
    if args.command in ("board", "list"):
        args.json |= os.getenv("AO_VIEW_JSON") == "1"
    if args.command == "list":
        args.text = terminal and not (args.json or args.compact)
        args.compact |= args.text
    if args.command == "board":
        args.text |= os.getenv("AO_VIEW_TEXT") == "1"
        if args.json and args.text:
            parser.error("choose either --text or --json")
        if not args.json and not args.since and not args.snapshot:
            args.text |= terminal or not (args.compact or args.offset or args.limit is not None)
    if args.command == "show":
        args.compact |= args.last is not None or bool(args.evidence) or len(args.task) > 1
        if args.compact and args.detail:
            parser.error("use --detail for a single full task")
        args.last = 2 if args.last is None else args.last
        if len(args.task) > 10 or not 0 <= args.last <= 20:
            parser.error("at most ten tasks and 0..20 comments")
        if not args.compact:
            args.task = args.task[0]
    else:
        if args.limit is None:
            args.limit = 10 if args.compact or args.command == "board" else 50
            if args.command == "board" and args.compact and args.text:
                args.limit = 6
        if not 1 <= args.limit <= 200 or args.offset < 0:
            parser.error("limit must be 1..200 and offset must be non-negative")
        if args.command == "list":
            args.status = args.status if args.status is not None else ("unclosed" if args.compact else "open")
    if args.compact or args.command == "board":
        from agentops_progress import compact
        return compact(args, lambda argv: run(argv, strict=True))
    return args.handler(args) or 0


if __name__ == "__main__":
    raise SystemExit(main())
