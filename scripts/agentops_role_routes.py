#!/usr/bin/env python3
"""Unvalidated role declarations with Beads-backed task and comment routing."""

from __future__ import annotations

import argparse
import errno
from pathlib import Path
import uuid
import json
import os
import subprocess
import sys
import tempfile

import agentops_route_vault as vault
import agentops_notify

ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")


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


def bd_run(arguments, input_text=""):
    try:
        process = subprocess.run(
            [BD, *arguments], cwd=ROOT, input=input_text,
            capture_output=True, text=True, check=False,
        )
    except OSError as exc:
        raise vault.VaultError("could not run Beads") from exc
    if process.returncode != 0:
        raise vault.VaultError(
            (process.stderr or process.stdout or "Beads command failed").strip()[:500]
        )
    return process


def bd_json(arguments):
    process = bd_run([*arguments, "--json"])
    try:
        value = json.loads(process.stdout)
    except ValueError as exc:
        raise vault.VaultError("Beads returned invalid JSON") from exc
    if isinstance(value, list):
        value = value[0] if value else None
    if not isinstance(value, dict):
        raise vault.VaultError("Beads returned no task")
    return value


def task_metadata(task):
    value = task.get("metadata") or {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def claude_workspace(route, local):
    if not route.get("executor"):
        return None
    if route.get("executor_cwd"):
        return route["executor_cwd"]
    # Legacy local executors recorded only the session. Never guess by mtime.
    if local:
        try:
            session = str(uuid.UUID(route["session"]))
            home = Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
            transcript, = (home / "projects").glob("*/" + session + ".jsonl")
            with transcript.open(encoding="utf-8") as stream:
                for line in stream:
                    entry = json.loads(line)
                    if entry.get("sessionId") == session and entry.get("cwd"):
                        if os.path.isabs(entry["cwd"]):
                            return entry["cwd"]
                        break
        except (ValueError, OSError, TypeError):
            pass
    return None


def deliver_route(route, task_id, runner=None, config=None, detached=False):
    """Run the existing Codex/Claude adapter and return a real delivery state."""
    route_obj = agentops_notify.Route(
        route.get("role", ""), route.get("signature", ""),
        route.get("session", ""), route.get("client", ""),
        route.get("machine", ""), route.get("route_id", ""),
    )
    if config is None:
        config_path = os.environ.get(
            "AGENTOPS_ROUTE_CONFIG", agentops_notify.DEFAULT_CONFIG
        )
        try:
            config = agentops_notify.load_route_config(config_path)
        except (OSError, RuntimeError):
            config = {}
    command = agentops_notify.adapter_command(route_obj, task_id, config=config)
    if not command:
        result = {"status": "adapter_not_available", "command": []}
        if route_obj.client in agentops_notify.DESKTOP_CLIENTS:
            result["hint"] = agentops_notify.DESKTOP_DELIVERY_HINT
        return result
    transport = agentops_notify.machine_transport(route_obj.machine, config)
    if not transport:
        return {"status": "adapter_not_available", "command": command}
    claude = agentops_notify.adapter_family(route_obj.client, route_obj.signature) == "claude"
    workspace = claude_workspace(route, transport["kind"] == "local") if claude else None
    if transport["kind"] == "ssh":
        command = [
            "ssh", "-T", "-o", "BatchMode=yes", "-o",
            "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
            "--", transport["host"],
            agentops_notify.remote_command(command, workspace or transport["repo"]),
        ]
    if runner is not None:
        try:
            result = runner(command)
        except FileNotFoundError:
            return {"status": "adapter_not_available", "command": command}
        except subprocess.TimeoutExpired:
            return {"status": "delivery_timeout", "command": command}
        except Exception as exc:  # test and adapter boundary
            return {"status": "delivery_failed", "command": command, "error": str(exc)}
        if getattr(result, "timed_out", False):
            return {"status": "delivery_timeout", "command": command}
        if getattr(result, "returncode", 1) == 0:
            return {"status": "delivery_delivered", "command": command}
        return {
            "status": "delivery_failed", "command": command,
            "returncode": getattr(result, "returncode", 1),
        }
    try:
        if claude or detached:
            env = os.environ.copy()
            if claude and route.get("executor") and transport["kind"] == "local":
                env["AO_WORKER"] = route_obj.role
                env["AGENTOPS_ACTOR"] = route_obj.role
            err_file = tempfile.TemporaryFile(mode="w+b")
            try:
                process = subprocess.Popen(
                    command, env=env, cwd=(workspace or ROOT) if transport["kind"] == "local" else ROOT,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=err_file, start_new_session=True,
                )
                try:
                    rc = process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    running = {"status": "delivery_running", "command": command}
                    if agentops_notify.adapter_family(
                            route_obj.client, route_obj.signature
                    ) in agentops_notify.HEADLESS_CLI_CLIENTS:
                        running["hint"] = agentops_notify.CLI_RUNNING_HINT
                    return running
                outcome = {"status": "delivery_failed" if rc else "adapter_completed",
                           "command": command, "returncode": rc}
                if rc:
                    err_file.seek(0, os.SEEK_END)
                    size = err_file.tell()
                    err_file.seek(max(0, size - 512))
                    snippet = err_file.read().decode("utf-8", errors="replace").strip()
                    if route_obj.session:
                        snippet = snippet.replace(route_obj.session, "[redacted]")
                    if snippet:
                        snippet = snippet[:200].replace("\n", " ")
                        _log_delivery_error(task_id, route_obj.role, route_obj.route_id, rc, snippet)
                return outcome
            finally:
                err_file.close()
        completed = subprocess.run(
            command, cwd=ROOT, capture_output=True, text=True,
            timeout=10, check=False,
        )
    except FileNotFoundError:
        return {"status": "adapter_not_available", "command": command}
    except subprocess.TimeoutExpired:
        return {"status": "delivery_timeout", "command": command}
    except OSError as exc:
        if detached and isinstance(exc, PermissionError):
            return {"status": "adapter_not_available"}
        if detached and exc.errno in (errno.EAGAIN, errno.ENOMEM):
            return {"status": "not_started_temporary"}
        return {"status": "delivery_failed", "command": command, "error": str(exc)}
    if completed.returncode == 0:
        return {"status": "delivery_delivered", "command": command}
    failed = {
        "status": "delivery_failed", "command": command,
        "returncode": completed.returncode,
    }
    snippet = (completed.stderr or "").strip()
    if route_obj.session:
        snippet = snippet.replace(route_obj.session, "[redacted]")
    if snippet:
        _log_delivery_error(task_id, route_obj.role, route_obj.route_id,
                            completed.returncode, snippet[:200].replace("\n", " "))
    return failed


def _log_delivery_error(task_id, role, route_id, rc, snippet):
    """Append redacted adapter stderr to a mode-0600 local diagnostic log."""
    try:
        log_dir = Path.home() / ".local" / "state" / "agent-ops"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "delivery-errors.log"
        fd = os.open(str(log_path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as stream:
            stream.write(json.dumps({
                "task": task_id, "role": role, "route_id": route_id,
                "rc": rc, "stderr": snippet,
            }, ensure_ascii=False) + "\n")
    except OSError:
        pass


def command_declare(args):
    client = str(args.client or "").strip().lower()
    preset_clients = agentops_notify.DESKTOP_CLIENTS | agentops_notify.HEADLESS_CLI_CLIENTS | {"codex"}
    if client not in preset_clients:
        print(
            "ao role declare: warning: non-preset --client %r "
            "(known: %s)" % (args.client, ", ".join(sorted(preset_clients))),
            file=sys.stderr,
        )
    elif client in agentops_notify.HEADLESS_CLI_CLIENTS:
        print(
            "ao role declare: warning: --client %r is a CLI client; "
            "verify this session is actually running in a CLI environment "
            "(desktop sessions cannot receive direct delivery and must declare *-desktop)" % args.client,
            file=sys.stderr,
        )
    emit(public_route(vault.declare_role(
        args.role, args.session, args.client, args.machine, actor(),
        executor=getattr(args, "executor", False), executor_cwd=args.executor_cwd
    )))


def metadata_values(owner_role, worker_role, project=""):
    owner_role = vault.normalize_role(owner_role)
    worker_role = vault.normalize_role(worker_role)
    metadata = {
        "ownerRole": owner_role,
        "workerRole": worker_role,
        "private": "true" if owner_role == worker_role else "false",
    }
    if project:
        metadata["project"] = project
    return owner_role, worker_role, metadata


def create_beads_task(title, owner_role, worker_role, description, acceptance, project=""):
    owner_role, worker_role, metadata = metadata_values(owner_role, worker_role, project)
    arguments = [
        "create", title, "--type", "task",
        "--metadata", json.dumps(metadata, separators=(",", ":")),
        "--actor", actor(), "--json",
    ]
    if description:
        arguments.extend(("--description", description))
    if acceptance:
        arguments.extend(("--acceptance", acceptance))
    task = bd_json(arguments)
    task["ownerRole"] = owner_role
    task["workerRole"] = worker_role
    return task


def command_create(args):
    emit(create_beads_task(
        args.title, args.owner_role, args.worker_role,
        args.description, args.acceptance, args.project,
    ))


def command_bind(args):
    owner_role, worker_role, metadata = metadata_values(
        args.owner_role, args.worker_role, getattr(args, "project", "")
    )
    arguments = ["update", args.task, "--actor", actor()]
    for key, value in metadata.items():
        arguments.extend(("--set-metadata", "%s=%s" % (key, value)))
    task = bd_json(arguments)
    task["ownerRole"] = owner_role
    task["workerRole"] = worker_role
    emit(task)


def command_send(args):
    task = bd_json(["show", args.task])
    metadata = task_metadata(task)
    # Notifications target the current coordinator by default.  The legacy
    # --from flag remains accepted as a sender label, but no longer chooses a
    # recipient implicitly.
    target_role = getattr(args, "to", "")
    sender_arg = getattr(args, "sender", "")
    if target_role:
        recipient_role = str(target_role).strip()
    elif sender_arg:
        # Keep the explicit legacy task-channel form working while the
        # no-flag form remains the coordinator notification shorthand.
        metadata = task_metadata(task)
        owner_role = str(metadata.get("ownerRole") or "").strip()
        worker_role = str(metadata.get("workerRole") or "").strip()
        recipient_role = worker_role if sender_arg == "owner" else owner_role
    else:
        recipient_role = "coordinator"
    recipient_role = recipient_role or "coordinator"
    if not recipient_role:
        recipient_role = "unbound"
    if getattr(args, "background", False):
        from agentops_delivery import submit
        return submit(args, task, recipient_role, sender_arg or actor())
    route = None
    if recipient_role != "unbound":
        try:
            route = vault.get_role_route(recipient_role)
        except vault.VaultError:
            route = None
    sender = str(sender_arg or os.environ.get("AGENTOPS_ACTOR") or "notify").strip()
    comment = "role-route from=%s to=%s status=comment_written\n%s" % (
        sender, recipient_role, args.text.strip()
    )
    bd_run(["comment", args.task, "--actor", actor(), "--stdin"], comment + "\n")
    states = ["comment_written"]
    delivery = {"status": "undelivered", "command": []}
    if route:
        states.append("route_resolved")
        delivery = deliver_route(route, args.task)
        states.append(delivery["status"])
    else:
        states.append("undelivered")
    result = {
        "task": args.task,
        "from": sender,
        "from_role": sender,
        "to_role": recipient_role,
        "status": states[-1],
        "states": states,
    }
    if route:
        result["route_id"] = route.get("route_id", "")
        result["route_fingerprint"] = vault.fingerprint(route.get("route_id", ""))
        result["session_available"] = bool(route.get("session"))
    if delivery.get("command"):
        result["adapter"] = delivery["command"][0]
    if delivery.get("hint"):
        result["hint"] = delivery["hint"]
    if delivery.get("returncode") is not None:
        result["adapter_rc"] = delivery["returncode"]
    if getattr(args, "compact", False):
        result = {k: result[k] for k in ("task", "from_role", "to_role", "status", "adapter_rc") if k in result}
        result["next"] = "verify receipt" if states[-1] in ("delivery_queued", "delivery_delivered") else "check route and adapter"
    emit(result)


def command_show(args):
    emit(bd_json(["show", args.task]))


def command_revoke(args):
    """Remove only a matching ordinary role contact; keep declarations intact."""
    role = vault.normalize_role(args.role)
    with vault.state_lock():
        data = vault.load()
        record = data["role_routes"].get(role) or {}
        current = record.get("current") or {}
        if not args.route_id or current.get("route_id") != args.route_id:
            raise vault.VaultError("current route missing or changed")
        if current.get("executor"):
            raise vault.VaultError("executor contact; use executor removal")
        for job in data.get("role_notifications", {}).values():
            if (job.get("to_role") == role or job.get("target") == args.route_id) and job.get("status") not in ("received", "failed"):
                raise vault.VaultError("pending or unconfirmed role notification")
        try:
            issues = json.loads(bd_run(["list", "--all", "--flat", "--brief", "--limit", "0", "--json"]).stdout)
        except (ValueError, vault.VaultError):
            raise vault.VaultError("cannot verify task bindings") from None
        if not isinstance(issues, list) or not all(isinstance(i, dict) for i in issues):
            raise vault.VaultError("invalid task list")
        identities = {role, current.get("declared_by")} - {None, ""}
        bound = {r.get("task") for r in data["routes"].values()
                 if r.get("session") == current.get("session") and not r.get("revoked_at")}
        for issue in issues:
            meta = task_metadata(issue)
            assigned = [issue.get("assignee")] + [meta.get(k) for k in (
                "role", "workerRole", "ownerRole", "worker_role", "owner_role", "worker_actor",
                "owner_actor", "coordinator_actor", "worker", "owner", "coordinator")]
            linked = issue.get("id") in bound or any(name in assigned for name in identities)
            if issue.get("status") == "in_progress" and linked:
                raise vault.VaultError("role has work in progress")
            if meta.get("pending_notification_id") and (linked or meta.get("pending_to") in identities
                                                        or meta.get("pending_from") in identities):
                raise vault.VaultError("pending task notification")
        if not args.dry_run:
            del record["current"]
            vault.write(data)
    emit({"role": role, "status": "would_revoke" if args.dry_run else "revoked"})


def command_history(args):
    emit({
        "role": args.role,
        "history": [public_route(item) for item in vault.get_role_history(args.role)],
    })


def command_show_role(args):
    emit(public_route(vault.get_role_route(args.role) or {"role": args.role}))


def command_resolve_session(args):
    """Internal lookup returning session metadata for an exact (role, route_id)."""
    actor()
    role = vault.normalize_role(args.role)
    record = (vault.load().get("role_routes") or {}).get(role) or {}
    candidates = []
    if isinstance(record.get("current"), dict):
        candidates.append(record["current"])
    for item in record.get("history") or []:
        if isinstance(item, dict):
            candidates.append(item)
    for item in candidates:
        if item.get("route_id") == args.route_id and item.get("session"):
            emit({
                "role": role,
                "route_id": item["route_id"],
                "session": item["session"],
                "client": item.get("client", ""),
                "executor_cwd": item.get("executor_cwd", ""),
            })
            return
    raise vault.VaultError("route_id not found for role %s" % role)


def command_list(args):
    rows = []
    for role, record in sorted((vault.load().get("role_routes") or {}).items()):
        current = record.get("current") if isinstance(record, dict) else None
        if current:
            rows.append(public_route(current))
    if getattr(args, "compact", False):
        from collections import Counter
        from agentops_web import metadata_of
        try:
            issues = json.loads(bd_run(["list", "--status", "in_progress", "--brief", "--flat", "--limit", "0", "--json"]).stdout)
        except ValueError as exc:
            raise vault.VaultError("invalid in-progress task list") from exc
        if not isinstance(issues, list):
            raise vault.VaultError("missing in-progress task list")
        counts = Counter(metadata_of(issue).get("workerRole") or metadata_of(issue).get("worker_role")
                         for issue in issues)
        rows = [dict(role=r["role"], client=r["client"], machine=r["machine"],
                     in_progress=counts[r["role"]]) for r in rows]
    emit({"items": rows})


def parser():
    root = argparse.ArgumentParser(prog="ao role")
    commands = root.add_subparsers(dest="command", required=True)
    from agentops_delivery import add_commands
    add_commands(commands)

    declare = commands.add_parser(
        "declare", help="declaratively register the current contact; latest declaration wins"
    )
    declare.add_argument("role")
    declare.add_argument("--session", required=True)
    declare.add_argument("--client", required=True)
    declare.add_argument("--machine", required=True)
    declare.add_argument("--executor", action="store_true", help=argparse.SUPPRESS)
    declare.add_argument("--executor-cwd", default="", help=argparse.SUPPRESS)
    declare.set_defaults(handler=command_declare)

    revoke = commands.add_parser("revoke", help="remove a matching idle role contact while preserving history")
    revoke.add_argument("role", help="role name whose current contact to remove")
    revoke.add_argument("--route-id", required=True, help="current route ID that must match")
    revoke.add_argument("--dry-run", action="store_true", help="validate without removing the route")
    revoke.set_defaults(handler=command_revoke)

    remove = commands.add_parser("remove-executor")
    remove.add_argument("role")
    remove.add_argument("--route-id", required=True)
    remove.add_argument("--machine", required=True)
    remove.set_defaults(handler=lambda args: emit({
        "status": vault.remove_executor(args.role, args.route_id, args.machine)
    }))

    resolve = commands.add_parser("resolve-session", help=argparse.SUPPRESS)
    resolve.add_argument("role")
    resolve.add_argument("--route-id", required=True)
    resolve.set_defaults(handler=command_resolve_session)

    create = commands.add_parser("create", help="create a Beads task with role metadata")
    create.add_argument("title")
    create.add_argument("--owner-role", required=True)
    create.add_argument("--worker-role", required=True)
    create.add_argument("--description", default="")
    create.add_argument("--acceptance", default="")
    create.add_argument("--project", default="")
    create.set_defaults(handler=command_create)

    bind = commands.add_parser("bind", help="set role metadata on an existing Beads task")
    bind.add_argument("task")
    bind.add_argument("--owner-role", required=True)
    bind.add_argument("--worker-role", required=True)
    bind.add_argument("--project", default="")
    bind.set_defaults(handler=command_bind)

    send = commands.add_parser("send", help="comment on a Beads task and resolve a role route")
    send.add_argument("task")
    send.add_argument("--from", dest="sender", choices=("owner", "worker"))
    send.add_argument("--to", dest="to", default="")
    send.add_argument("--text", required=True)
    send.add_argument("--compact", action="store_true")
    send.add_argument("--idempotency-key")
    send.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    send.set_defaults(handler=command_send)

    show = commands.add_parser("show")
    show.add_argument("task")
    show.set_defaults(handler=command_show)

    history = commands.add_parser("history")
    history.add_argument("role")
    history.set_defaults(handler=command_history)
    show_role = commands.add_parser("show-role")
    show_role.add_argument("role")
    show_role.set_defaults(handler=command_show_role)
    listing = commands.add_parser("list", help="list current role contacts")
    listing.add_argument("--compact", action="store_true")
    listing.set_defaults(handler=command_list)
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
