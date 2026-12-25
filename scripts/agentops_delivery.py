"""Finite task-ID delivery jobs. Only the authority mutates pending entries."""
import hashlib
import json
import os
import subprocess
import sys
import time

import agentops_notify as notify
import agentops_route_vault as vault
import agentops_role_routes as routes

CHECK_ONLY_FROM = 120
RECEIPT_DEADLINE = 300
CHECKS = (15, 30, 60, CHECK_ONLY_FROM, RECEIPT_DEADLINE)
FINAL = {"failed", "received", "unconfirmed"}


def public(row):
    return {k: row[k] for k in ("task", "from_role", "to_role", "notification_id", "status",
                                "attempts", "elapsed_ms", "reason", "adapter_rc",
                                "error_category", "hint") if k in row}


def records(data):
    return data.setdefault("role_notifications", {})


def change(row, status, reason, now):
    row.update(status=status, reason=reason, elapsed_ms=max(0, int(1000 * (now - row["start"]))))
    row.setdefault("events", []).append(public(row))
    return row


def find(data, task, role=None, identifier=None):
    return [r for r in records(data).values() if r["task"] == task
            and (not role or r["to_role"] == role)
            and (not identifier or r["notification_id"] == identifier)]


def current(data, row):
    route = data["role_routes"].get(row["to_role"], {}).get("current") or {}
    return route if route.get("route_id") == row["target"] else None


def stopped(issue):
    meta = routes.task_metadata(issue)
    for value in (issue.get("status"), meta.get("communication_state"), meta.get("notification_state")):
        if value in ("closed", "deferred", "paused", "withdrawn", "cancelled", "canceled", "waiting_human", "ended"):
            return value
    if meta.get("paused") is True or meta.get("withdrawn") is True:
        return "stopped"
    return ""


def spawn(identifier):
    subprocess.Popen([sys.executable, os.path.abspath(__file__), identifier],
                     cwd=routes.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def submit(args, issue, role, sender):
    role = vault.normalize_role(role)
    task = args.task
    key = args.idempotency_key
    request = hashlib.sha256(json.dumps([routes.actor(), key]).encode()).hexdigest() if key else None
    content = hashlib.sha256(json.dumps([task, role, sender, args.text]).encode()).hexdigest()
    identifier = notify.new_notification_id()
    start = time.time()

    def reserve(data):
        jobs = records(data)
        if request:
            for existing in jobs.values():
                if existing.get("request") == request:
                    if content != existing["content"]:
                        raise vault.VaultError("idempotency key already used for a different request")
                    return existing
        route = data["role_routes"].get(role, {}).get("current") or {}
        row = dict(task=task, from_role=sender, to_role=role, notification_id=identifier, start=start,
                   target=route.get("route_id"), attempts=0, request=request, content=content,
                   pending_notification_id=identifier, pending_to=role)
        jobs[identifier] = change(row, "submitting", "comment_pending", start)
        return row

    row = vault.mutate_state(reserve)
    if row["notification_id"] != identifier:
        return report(row, duplicate=True)
    comment = f"role-route from={sender} to={role} status=comment_written notification={identifier}\n{args.text.strip()}\n"
    try:
        routes.bd_run(["comment", task, "--actor", routes.actor(), "--stdin"], comment)
    except vault.VaultError:
        # A lost response cannot establish whether the write committed.
        raise vault.VaultError(f"comment not confirmed; reconcile {identifier}") from None
    return enqueue(identifier, issue)


def report(row, duplicate=False):
    result = public(row)
    result["states"] = []
    if row["status"] != "submitting":
        result["states"].append("comment_written")
    if row.get("target"):
        result["states"].append("route_resolved")
        result["route_id"] = row["target"]
    result["states"].append(row["status"])
    if duplicate:
        result["duplicate"] = True
    if row["reason"] in ("adapter_not_available", "undelivered"):
        result["status"] = row["reason"]
    routes.emit(result)
    return 2 if row["status"] in ("failed", "submitting") else 0


def enqueue(identifier, issue):
    def commit(data):
        row = records(data)[identifier]
        if row["status"] != "submitting":
            return row
        route = current(data, row)
        reason = stopped(issue)
        if not route:
            reason = "route_changed" if row["target"] else "undelivered"
        elif route.get("client") in notify.DESKTOP_CLIENTS:
            row["hint"] = notify.DESKTOP_DELIVERY_HINT
            reason = "adapter_not_available"
        return change(row, "failed" if reason else "queued", reason or "pending", time.time())

    row = vault.mutate_state(commit)
    if row["status"] == "queued":
        try:
            spawn(identifier)
        except OSError:
            raise vault.VaultError(f"worker not started; resume {identifier}") from None
    return report(row)


def tick(identifier, now, read, deliver):
    prior = records(vault.load())[identifier]
    if prior["status"] in FINAL:
        return prior
    try:
        issue = read(["show", prior["task"]])
    except vault.VaultError:
        issue = None

    def claim(data):
        row = records(data)[identifier]
        if row["status"] in FINAL:
            return row, None
        route = current(data, row)
        age = now - row["start"]
        reason = "route_changed" if not route else stopped(issue) if issue else ""
        if reason:
            return change(row, "failed", reason, now), None
        if age >= RECEIPT_DEADLINE:
            if (route.get("client") and notify.adapter_family(
                    route["client"], "") in notify.HEADLESS_CLI_CLIENTS
                    and not row.get("adapter_rc")):
                row["hint"] = notify.CLI_RUNNING_HINT
            return change(row, "unconfirmed", "receipt_missing", now), None
        # The extension allows receipts only, including after worker recovery.
        if age >= CHECK_ONLY_FROM:
            return row, None
        if issue is None:
            return change(row, row["status"], "task_read_failed", now), None
        if row["status"] != "queued" or age < row.get("due", 0):
            return row, None
        row["attempts"] += 1
        return change(row, "delivering", "started", now), route

    row, route = vault.mutate_state(claim)
    if not route:
        return row
    headless = notify.adapter_family(
        route.get("client") or "", route.get("signature") or ""
    ) in notify.HEADLESS_CLI_CLIENTS
    began = time.monotonic()
    try:
        result = deliver(route, row["task"])
        outcome = result["status"]
    except Exception:
        result = {}
        outcome = "unknown"

    def finish(data):
        job = records(data)[identifier]
        if job["status"] != "delivering" or job["attempts"] != row["attempts"]:
            return job
        at = now + time.monotonic() - began
        rc = result.get("returncode")
        if type(rc) is int and rc:
            # A nonzero process exit never proves that the target missed the task.
            command = result.get("command") or []
            category = "signal" if rc < 0 else "ssh_exit" if command[:1] == ["ssh"] else "adapter_exit"
            job.update(adapter_rc=rc, error_category=category)
            if headless and at - job["start"] <= 10000:
                job["hint"] = notify.CLI_INVALID_SESSION_HINT
            return change(job, "delivering", "outcome_unknown", at)
        if outcome == "unknown":
            job["error_category"] = "adapter_exception"
        elif outcome == "delivery_failed":
            job["error_category"] = "adapter_error"
        if outcome == "delivery_running" and headless:
            job["hint"] = notify.CLI_RUNNING_HINT
        if outcome == "adapter_not_available":
            return change(job, "failed", outcome, at)
        if outcome == "not_started_temporary":
            for due in (30, 60):
                if at - job["start"] < due:
                    job["due"] = due
                    return change(job, "queued", outcome, at)
            return change(job, "failed", "retry_exhausted", at)
        reason = {"delivery_timeout": "timeout", "delivery_running": "running",
                  "delivery_delivered": "adapter_accepted", "adapter_completed": "adapter_accepted"}
        return change(job, "delivering", reason.get(outcome, "outcome_unknown"), at)

    return vault.mutate_state(finish)


def work(identifier):
    row = records(vault.load())[identifier]
    for due in (0, *CHECKS):
        if row["status"] in FINAL:
            return
        delay = row["start"] + due - time.time()
        if delay > 0:
            time.sleep(delay)
        elif due and due != RECEIPT_DEADLINE:
            continue
        row = tick(identifier, time.time(), routes.bd_json,
                   lambda route, task: routes.deliver_route(route, task, detached=True))


def acknowledge(task, role, identifier, session):
    def ack(data):
        candidates = find(data, task, role, identifier)
        if not identifier:
            candidates = [r for r in candidates if r["status"] in ("delivering", "unconfirmed")]
        if len(candidates) != 1:
            raise vault.VaultError("no unique pending notification")
        row = candidates[0]
        route = current(data, row)
        if not session or not route or route["session"] != session:
            raise vault.VaultError("target mismatch")
        if row["status"] == "received":
            return public(row)
        if row["status"] not in ("delivering", "unconfirmed") or not row["attempts"]:
            raise vault.VaultError("notification not awaiting receipt")
        row.pop("pending_notification_id", None)
        return public(change(row, "received", "target_ack", time.time()))
    return vault.mutate_state(ack)


def resume(task, identifier):
    rows = find(vault.load(), task, identifier=identifier)
    if not rows:
        raise vault.VaultError("unknown notification")
    row = rows[0]
    if row["status"] == "submitting":
        issue = routes.bd_json(["show", task, "--include-comments"])
        if not any(str(c.get("text", "")).split("\n")[0].endswith(" notification=" + identifier)
                   for c in issue.get("comments", [])):
            raise vault.VaultError("comment not confirmed; no resend")
        return enqueue(identifier, issue)
    if row["status"] not in FINAL:
        try:
            spawn(identifier)
        except OSError:
            raise vault.VaultError("worker unavailable") from None
    return report(row)


def command(args):
    if args.operation == "ack":
        if sys.stdin.isatty():
            raise vault.VaultError("pipe the receiving session identifier via stdin")
        routes.emit(acknowledge(args.task, args.to, args.notification, sys.stdin.readline().strip()))
    elif args.operation == "resume-delivery":
        return resume(args.task, args.notification)
    else:
        rows = find(vault.load(), args.task, args.to, args.notification)
        if args.notification and not rows:
            raise vault.VaultError("unknown notification")
        rows.sort(key=lambda r: r["start"], reverse=True)
        result = {"total": len(rows), "items": [public(r) for r in rows[:10]]}
        if args.notification:
            result["events"] = rows[0]["events"]
        routes.emit(result)


def add_commands(commands):
    for name in ("delivery", "ack", "resume-delivery"):
        parser = commands.add_parser(name)
        parser.add_argument("task")
        parser.add_argument("--notification", required=name == "resume-delivery")
        if name != "resume-delivery":
            parser.add_argument("--to", required=name == "ack")
        parser.set_defaults(handler=command, operation=name)


if __name__ == "__main__":
    work(sys.argv[1])
