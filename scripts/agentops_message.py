#!/usr/bin/env python3
"""Exchange signed, non-authoritative handshake messages between projects."""

import argparse
import json
import os
import secrets
import sys

import agentops_notify as notify
import agentops_project as project
import agentops_route_vault as route_vault

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
DEFAULT_AO = os.path.join(SCRIPT_DIR, "agentops_bd.sh")
MAX_MESSAGE_CHARS = 4000


class MessageError(Exception):
    """Raised when a project message cannot be completed."""


def text(value):
    return str(value or "").strip()


def message_body(value):
    body = text(value)
    if not body:
        raise MessageError("message text is required")
    if len(body) > MAX_MESSAGE_CHARS:
        raise MessageError(
            "message text exceeds %d characters" % MAX_MESSAGE_CHARS
        )
    return body


def require_actor():
    try:
        return project.require_actor()
    except project.ProjectError as exc:
        raise MessageError(str(exc)) from exc


def new_message_id():
    return "pm_" + secrets.token_hex(8)


def metadata_of(issue):
    return project.metadata_of(issue)


def project_by_id(projects, project_id):
    try:
        return project.find_project(projects, project_id)
    except project.ProjectError as exc:
        raise MessageError(str(exc)) from exc


def current_project(projects):
    cwd = text(os.environ.get("AGENTOPS_PROJECT_CWD")) or os.getcwd()
    try:
        return project.resolve_current(projects, cwd)
    except project.ProjectError as exc:
        raise MessageError(str(exc)) from exc


def require_active(record, role):
    if record["status"] != "active":
        raise MessageError(
            "%s project %s is %s"
            % (role, record["project"], record["status"])
        )


def read_project_issue(record):
    try:
        return project.read_issue(record["main_id"])
    except project.ProjectError as exc:
        raise MessageError(str(exc)) from exc


def require_coordinator(issue, actor, role):
    metadata = metadata_of(issue)
    signature = text(metadata.get("coordinator"))
    registered_actor = text(metadata.get("coordinator_actor"))
    route_id = text(metadata.get("coordinator_route_id"))
    if not signature:
        raise MessageError("%s has no registered coordinator" % issue.get("id"))
    if not registered_actor:
        raise MessageError(
            "%s has no registered coordinator actor" % issue.get("id")
        )
    if not route_id:
        raise MessageError("%s has no coordinator route" % issue.get("id"))
    if role == "sender" and actor != registered_actor:
        raise MessageError(
            "%s is registered to coordinator actor %s"
            % (issue.get("id"), registered_actor)
        )
    return signature


def signed_record(
    *,
    message_id,
    message_type,
    parent_id,
    from_project,
    to_project,
    from_main,
    to_main,
    sender,
    recipient,
    body,
    sent_at,
):
    record = {
        "message_id": message_id,
        "thread_id": parent_id or message_id,
        "message_type": message_type,
        "parent_id": parent_id,
        "from_project": from_project,
        "to_project": to_project,
        "from_main": from_main,
        "to_main": to_main,
        "sender": sender,
        "recipient": recipient,
        "sender_role": "coordinator",
        "recipient_role": "coordinator",
        "human_decision": False,
        "authority": "none",
        "requires_human_approval": True,
        "sent_at": sent_at,
        "text": body,
        "status": "pending",
        "delivery_state": "pending",
    }
    record["signature_v1"] = route_vault.sign_project_message(record)
    return record


def wake_message(message_id):
    return "ao message show %s" % message_id


def build_delivery(args, target_issue, message_id):
    config = notify.load_route_config(args.config)
    routed_issue = dict(target_issue)
    routed_issue["external_ref"] = wake_message(message_id)
    delivery = notify.build_delivery(
        routed_issue,
        "coordinator",
        config,
        ao=args.ao,
    )
    if not delivery.ok:
        raise MessageError(
            "recipient coordinator has no deliverable route: %s"
            % delivery.reason
        )
    return delivery


def delivery_values(delivery):
    return {
        "delivery_state": delivery.reason,
        "delivery_reason": delivery.reason,
        "delivery_rc": delivery.rc,
        "delivery_transport": delivery.transport,
        "delivery_detail": delivery.detail,
    }


def public_delivery(delivery, message_id, from_project, to_project):
    detail = delivery.detail
    if delivery.route.session:
        detail = detail.replace(delivery.route.session, "[redacted]")
    return {
        "ok": delivery.ok,
        "rc": delivery.rc,
        "reason": delivery.reason,
        "message_id": message_id,
        "from_project": from_project,
        "to_project": to_project,
        "transport": delivery.transport,
        "notification_sent": delivery.ok,
        "human_decision": False,
        "authority": "none",
        "requires_human_approval": True,
        "detail": detail,
    }


def print_delivery(delivery, message_id, from_project, to_project, as_json):
    payload = public_delivery(
        delivery,
        message_id,
        from_project,
        to_project,
    )
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
        return
    if delivery.ok:
        print(
            "%s %s from %s to %s via %s"
            % (
                delivery.reason,
                message_id,
                from_project,
                to_project,
                delivery.transport,
            )
        )
        return
    print(
        "failed %s from %s to %s: %s"
        % (
            message_id,
            from_project,
            to_project,
            delivery.reason,
        ),
        file=sys.stderr,
    )
    if payload["detail"]:
        print(payload["detail"], file=sys.stderr)


def evidence_comment(record, delivery):
    stable = route_vault.project_message_payload(record)
    mutable = {
        "status": text(record.get("status")),
        "delivery-state": text(record.get("delivery_state")),
        "delivery-reason": text(record.get("delivery_reason")),
    }
    lines = [
        "```handoff project-message",
        "message-id: %s" % record["message_id"],
        "thread-id: %s" % record["thread_id"],
        "message-type: %s" % record["message_type"],
        "parent-id: %s" % (text(record.get("parent_id")) or "none"),
        "from-project: %s" % record["from_project"],
        "to-project: %s" % record["to_project"],
        "from-main: %s" % record["from_main"],
        "to-main: %s" % record["to_main"],
        "sender: %s" % record["sender"],
        "recipient: %s" % record["recipient"],
        "sender-role: coordinator",
        "recipient-role: coordinator",
        "sent-at: %s" % record["sent_at"],
        "human-decision: false",
        "authority: none",
        "requires-human-approval: true",
        "text-json: %s"
        % json.dumps(stable["text"], ensure_ascii=False),
        "status: %s" % mutable["status"],
        "delivery-state: %s" % mutable["delivery-state"],
        "delivery-reason: %s" % mutable["delivery-reason"],
        "signature-v1: %s" % record["signature_v1"],
        "```",
        "",
    ]
    if not delivery.ok and delivery.detail:
        detail = delivery.detail
        if delivery.route.session:
            detail = detail.replace(delivery.route.session, "[redacted]")
        lines.insert(-1, "delivery-detail-json: %s" % json.dumps(detail))
    return "\n".join(lines)


def append_evidence(args, record, delivery):
    body = evidence_comment(record, delivery)
    failures = []
    for issue_id in (record["from_main"], record["to_main"]):
        process = notify.run_ao(
            args.ao,
            ["comment", issue_id, "--stdin"],
            input_text=body,
        )
        if process.returncode != 0:
            failures.append(
                "%s: %s"
                % (
                    issue_id,
                    (
                        process.stderr
                        or process.stdout
                        or "ao comment failed"
                    ).strip()[:300],
                )
            )
    return failures


def resolve_send(args):
    actor = require_actor()
    try:
        projects = project.load_projects()
    except project.ProjectError as exc:
        raise MessageError(str(exc)) from exc
    source = current_project(projects)
    target = project_by_id(projects, args.project)
    require_active(source, "source")
    require_active(target, "target")
    if source["project"] == target["project"]:
        raise MessageError("source and target projects must differ")
    source_issue = read_project_issue(source)
    target_issue = read_project_issue(target)
    sender = require_coordinator(source_issue, actor, "sender")
    recipient = require_coordinator(target_issue, actor, "recipient")
    return actor, source, target, source_issue, target_issue, sender, recipient


def command_send(args):
    body = message_body(args.text)
    (
        _actor,
        source,
        target,
        _source_issue,
        target_issue,
        sender,
        recipient,
    ) = resolve_send(args)
    message_id = new_message_id()
    delivery = build_delivery(args, target_issue, message_id)
    if not delivery.ok:
        raise MessageError(
            "recipient coordinator has no deliverable route: %s"
            % delivery.reason
        )
    if args.dry_run:
        print_delivery(
            delivery,
            message_id,
            source["project"],
            target["project"],
            args.json,
        )
        return 0

    record = signed_record(
        message_id=message_id,
        message_type="message",
        parent_id="",
        from_project=source["project"],
        to_project=target["project"],
        from_main=source["main_id"],
        to_main=target["main_id"],
        sender=sender,
        recipient=recipient,
        body=body,
        sent_at=route_vault.now_utc(),
    )
    try:
        record = route_vault.store_project_message(record)
    except route_vault.VaultError as exc:
        raise MessageError(str(exc)) from exc

    delivery = notify.execute(delivery, args.timeout)
    values = delivery_values(delivery)
    if not delivery.ok:
        values["status"] = "delivery_failed"
    try:
        record = route_vault.update_project_message(
            message_id,
            values,
            clear_lock=not delivery.ok,
        )
    except route_vault.VaultError as exc:
        raise MessageError(str(exc)) from exc
    failures = append_evidence(args, record, delivery)
    print_delivery(
        delivery,
        message_id,
        source["project"],
        target["project"],
        args.json,
    )
    if failures:
        print(
            "message recorded, but handshake evidence failed: %s"
            % "; ".join(failures),
            file=sys.stderr,
        )
        return notify.EXIT_BOOKKEEPING
    return 0 if delivery.ok else delivery.rc


def resolve_reply(args, parent):
    actor = require_actor()
    try:
        projects = project.load_projects()
    except project.ProjectError as exc:
        raise MessageError(str(exc)) from exc
    source = current_project(projects)
    target = project_by_id(projects, text(parent.get("from_project")))
    require_active(source, "source")
    require_active(target, "target")
    if source["project"] != text(parent.get("to_project")):
        raise MessageError(
            "message %s belongs to project %s"
            % (parent.get("message_id"), parent.get("to_project"))
        )
    source_issue = read_project_issue(source)
    target_issue = read_project_issue(target)
    sender = require_coordinator(source_issue, actor, "sender")
    recipient = require_coordinator(target_issue, actor, "recipient")
    return source, target, target_issue, sender, recipient


def command_reply(args):
    body = message_body(args.text)
    parent_id = text(args.message_id)
    try:
        parent = route_vault.get_project_message(parent_id)
    except route_vault.VaultError as exc:
        raise MessageError(str(exc)) from exc
    if not parent:
        raise MessageError("project message not found: %s" % parent_id)
    if text(parent.get("message_type")) != "message":
        raise MessageError("only a top-level project message can be replied to")
    if text(parent.get("status")) == "replied" or text(parent.get("reply_id")):
        raise MessageError(
            "project message already has a reply: %s" % parent_id
        )
    source, target, target_issue, sender, recipient = resolve_reply(args, parent)
    reply_id = new_message_id()
    delivery = build_delivery(args, target_issue, reply_id)
    if not delivery.ok:
        raise MessageError(
            "recipient coordinator has no deliverable route: %s"
            % delivery.reason
        )
    if args.dry_run:
        print_delivery(
            delivery,
            reply_id,
            source["project"],
            target["project"],
            args.json,
        )
        return 0

    reply = signed_record(
        message_id=reply_id,
        message_type="reply",
        parent_id=parent_id,
        from_project=source["project"],
        to_project=target["project"],
        from_main=source["main_id"],
        to_main=target["main_id"],
        sender=sender,
        recipient=recipient,
        body=body,
        sent_at=route_vault.now_utc(),
    )
    try:
        reply, _lock_cleared = route_vault.reply_project_message(reply)
    except route_vault.VaultError as exc:
        raise MessageError(str(exc)) from exc

    delivery = notify.execute(delivery, args.timeout)
    values = delivery_values(delivery)
    if not delivery.ok:
        values["status"] = "delivery_failed"
    try:
        reply = route_vault.update_project_message(reply_id, values)
    except route_vault.VaultError as exc:
        raise MessageError(str(exc)) from exc
    failures = append_evidence(args, reply, delivery)
    print_delivery(
        delivery,
        reply_id,
        source["project"],
        target["project"],
        args.json,
    )
    if failures:
        print(
            "reply recorded, but handshake evidence failed: %s"
            % "; ".join(failures),
            file=sys.stderr,
        )
        return notify.EXIT_BOOKKEEPING
    return 0 if delivery.ok else delivery.rc


def show_payload(record):
    lock = route_vault.project_lock(
        record.get("from_project"),
        record.get("to_project"),
    )
    payload = dict(record)
    payload["signature_verified"] = True
    payload["channel_state"] = "locked" if lock else "open"
    payload["lock_message_id"] = text(lock.get("message_id")) if lock else ""
    payload["lock_expires_at"] = text(lock.get("expires_at")) if lock else ""
    return payload


def print_record(record, as_json):
    payload = show_payload(record)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return
    fields = (
        ("message", "message_id"),
        ("thread", "thread_id"),
        ("type", "message_type"),
        ("parent", "parent_id"),
        ("from-project", "from_project"),
        ("to-project", "to_project"),
        ("sender", "sender"),
        ("recipient", "recipient"),
        ("sender-role", "sender_role"),
        ("recipient-role", "recipient_role"),
        ("sent-at", "sent_at"),
        ("status", "status"),
        ("delivery-state", "delivery_state"),
        ("human-decision", "human_decision"),
        ("authority", "authority"),
        ("requires-human-approval", "requires_human_approval"),
        ("signature-v1", "signature_v1"),
        ("signature-verified", "signature_verified"),
        ("channel-state", "channel_state"),
        ("lock-message", "lock_message_id"),
        ("lock-expires-at", "lock_expires_at"),
    )
    for label, key in fields:
        value = payload.get(key)
        if isinstance(value, bool):
            value = "true" if value else "false"
        print("%s: %s" % (label, text(value)))
    print("text:")
    print(payload["text"])


def command_show(args):
    try:
        record = route_vault.get_project_message(args.message_id)
    except route_vault.VaultError as exc:
        raise MessageError(str(exc)) from exc
    if not record:
        raise MessageError("project message not found: %s" % args.message_id)
    print_record(record, args.json)
    return 0


def common_parser(prog):
    parser = argparse.ArgumentParser(prog=prog)
    parser.add_argument("--ao", default=DEFAULT_AO)
    parser.add_argument("--config", default=notify.DEFAULT_CONFIG)
    parser.add_argument("--json", action="store_true")
    return parser


def send_parser():
    parser = common_parser("ao message")
    parser.add_argument("project", help="target project ID")
    parser.add_argument("--text", required=True)
    parser.add_argument("--timeout", type=int, default=8)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def reply_parser():
    parser = common_parser("ao message reply")
    parser.add_argument("message_id")
    parser.add_argument("--text", required=True)
    parser.add_argument("--timeout", type=int, default=8)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def show_parser():
    parser = common_parser("ao message show")
    parser.add_argument("message_id")
    return parser


def print_help():
    print(
        "\n".join(
            [
                "Usage:",
                "  ao message <project> --text <text> [--dry-run] [--json]",
                "  ao message show <message-id> [--json]",
                "  ao message reply <message-id> --text <text> [--dry-run] [--json]",
                "",
                "Project messages are signed coordinator handshakes.",
                "They carry human-decision: false and authority: none.",
            ]
        )
    )


def main(argv=None):
    values = list(sys.argv[1:] if argv is None else argv)
    if not values or values[0] in ("-h", "--help", "help"):
        print_help()
        return 0
    command_index = 0
    while command_index < len(values):
        value = values[command_index]
        if value in ("--ao", "--config"):
            command_index += 2
            continue
        if value.startswith("--ao=") or value.startswith("--config="):
            command_index += 1
            continue
        break
    command = values[command_index] if command_index < len(values) else ""
    try:
        if command == "show":
            del values[command_index]
            args = show_parser().parse_args(values)
            return command_show(args)
        if command == "reply":
            del values[command_index]
            args = reply_parser().parse_args(values)
            return command_reply(args)
        args = send_parser().parse_args(values)
        return command_send(args)
    except MessageError as exc:
        print("message: %s" % exc, file=sys.stderr)
        return 1
    except (route_vault.VaultError, RuntimeError) as exc:
        print("message: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
