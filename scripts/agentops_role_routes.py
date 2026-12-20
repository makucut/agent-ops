#!/usr/bin/env python3
"""Unvalidated role declarations and role-targeted task messages."""

from __future__ import annotations

import argparse
import json
import os
import sys

import agentops_route_vault as vault


def actor() -> str:
    value = str(os.environ.get("AGENTOPS_ACTOR") or "").strip()
    if not value:
        raise vault.VaultError("set AGENTOPS_ACTOR before this operation")
    return value


def emit(value):
    print(json.dumps(value, ensure_ascii=False, sort_keys=True))


def public_route(route):
    if not isinstance(route, dict):
        return route
    return {
        "role": route.get("role", ""),
        "route_id": route.get("route_id", ""),
        "route_fingerprint": vault.fingerprint(route.get("route_id", "")),
        "client": route.get("client", ""),
        "machine": route.get("machine", ""),
        "declared_at": route.get("declared_at", ""),
        "declared_by": route.get("declared_by", ""),
    }


def command_declare(args):
    emit(public_route(vault.declare_role(
        args.role, args.session, args.client, args.machine, actor()
    )))


def command_create(args):
    emit(vault.save_role_task(args.task, args.owner_role, args.worker_role))


def command_bind(args):
    emit(vault.save_role_task(args.task, args.owner_role, args.worker_role))


def command_send(args):
    emit(vault.send_role_task(args.task, args.sender, args.text))


def command_show(args):
    task = vault.get_role_task(args.task)
    if task is None:
        raise vault.VaultError("role task not found: %s" % args.task)
    emit(task)


def command_history(args):
    emit({
        "role": args.role,
        "history": [public_route(item) for item in vault.get_role_history(args.role)],
    })


def parser():
    root = argparse.ArgumentParser(prog="ao role-route")
    commands = root.add_subparsers(dest="command", required=True)

    declare = commands.add_parser("declare", help="replace the current route for a role")
    declare.add_argument("role")
    declare.add_argument("--session", required=True)
    declare.add_argument("--client", required=True)
    declare.add_argument("--machine", required=True)
    declare.set_defaults(handler=command_declare)

    for name, handler in (("create", command_create), ("bind", command_bind)):
        command = commands.add_parser(name)
        command.add_argument("task")
        command.add_argument("--owner-role", required=True)
        command.add_argument("--worker-role", required=True)
        command.set_defaults(handler=handler)

    send = commands.add_parser("send")
    send.add_argument("task")
    send.add_argument("--from", dest="sender", choices=("owner", "worker"), required=True)
    send.add_argument("--text", required=True)
    send.set_defaults(handler=command_send)

    show = commands.add_parser("show")
    show.add_argument("task")
    show.set_defaults(handler=command_show)

    history = commands.add_parser("history")
    history.add_argument("role")
    history.set_defaults(handler=command_history)
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return args.handler(args) or 0
    except vault.VaultError as exc:
        print("role-route: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
