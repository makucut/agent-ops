#!/usr/bin/env python3
"""Send a bounded offline AO digest through the authority's mail sender."""

from __future__ import annotations

import argparse
import email.message
from agentops_progress import evidence
from agentops_web_read import SESSION_TOKEN
from agentops_web import metadata_of
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable


DEFAULT_STATE = Path.home() / ".local/state/agent-ops/offline-digest.json"
DIGEST_SENDER = Path.home() / ".config/agent-ops/digest-sender"
DEFAULT_INTERVAL = 15 * 60
LEGACY_DEBUG_INTERVAL = 3 * 60
DEBUG_CHECKS = 3

TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SESSION = re.compile(r"(?i)\b(?:rt_[a-z0-9]+|nt_[a-z0-9]+|[0-9a-f]{8}-[0-9a-f-]{27,})\b")
SECRET = re.compile(
    r"(?i)\b(?:token|password|secret|credential|api[_-]?key|authorization|bearer)\b\s*[:=]\s*[^\s,;]+"
)
PRIVATE_PATH = re.compile(r"/(?:Users|home|private|var)/[^\s,;|]+")


class DigestError(Exception):
    pass


def now_text() -> str:
    override = os.environ.get("AGENTOPS_NOW", "").strip()
    if override:
        return override
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def parse_time(value: str) -> datetime:
    candidate = str(value or "").strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise DigestError("invalid timestamp in digest state") from exc
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).astimezone(
        timezone.utc
    )


def text(value: Any) -> str:
    return str(value or "").strip()


def sanitize(value: Any, limit: int = 360) -> str:
    result = SESSION.sub("[redacted]", SESSION_TOKEN.sub("[redacted]", text(value)))
    result = SECRET.sub("[redacted]", result)
    result = PRIVATE_PATH.sub("[private-path]", result)
    result = re.sub(r"\s+", " ", result).strip()
    return result[:limit] + ("…" if len(result) > limit else "")


def safe_task_id(value: Any) -> str:
    candidate = text(value)
    return candidate if TASK_ID.fullmatch(candidate) else "unknown-task"


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "version": 1,
            "status": "online",
            "recipient": "",
            "cursor": "",
            "sent_keys": [],
            "last_sent_at": "",
            "pending": None,
            "interval_seconds": DEFAULT_INTERVAL,
            "debug_remaining": 0,
        }
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DigestError("offline digest state is unreadable") from exc
    if not isinstance(value, dict) or value.get("version") != 1:
        raise DigestError("offline digest state has an unsupported version")
    value.setdefault("pending", None)
    value.setdefault("sent_keys", [])
    value.setdefault("interval_seconds", DEFAULT_INTERVAL)
    value.setdefault("debug_remaining", 0)
    return value


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = None
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=".offline-digest.", dir=str(path.parent)
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=True, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def run_ao(ao_bin: str, args: list[str]) -> Any:
    try:
        process = subprocess.run(
            [ao_bin, *args], capture_output=True, text=True, check=False, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DigestError("AO read failed") from exc
    if process.returncode != 0:
        raise DigestError("AO read failed")
    try:
        return json.loads(process.stdout)
    except ValueError as exc:
        raise DigestError("AO returned invalid JSON") from exc


def normalize_records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        result = value.get("items") or value.get("tasks") or []
        return [row for row in result if isinstance(row, dict)]
    return []


def latest_comment(comments: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not comments:
        return None
    return max(reversed(comments), key=lambda row: text(row.get("created_at")))


def collect_events(
    ao_bin: str, cursor: str, sent_keys: list[str] | None = None, last_sent_at: str = "",
    comment_counts: dict[str, int] | None = None,
) -> list[dict[str, str]]:
    rows = normalize_records(
        run_ao(ao_bin, ["--readonly", "list", "--all", "--brief", "--json", "--limit", "0"])
    )
    boundary = parse_time(cursor) if cursor else None
    sent = set(sent_keys or [])
    events: list[dict[str, str]] = []
    # A new comment does not necessarily advance the issue's updated_at.
    counts = comment_counts if comment_counts is not None else {}
    candidates = []
    for row in rows:
        task_id = safe_task_id(row.get("id"))
        updated = text(row.get("updated_at") or row.get("created_at"))
        if not updated:
            continue
        count = int(row.get("comment_count") or 0)
        previous = counts.get(task_id)
        counts[task_id] = count
        changed = count != previous if previous is not None else task_id + "@[redacted]" in sent
        if boundary and parse_time(updated) < boundary and not changed:
            continue
        candidates.append((task_id, updated, previous, changed))
    records = {}
    for pos in range(0, len(candidates), 40):
        ids = [item[0] for item in candidates[pos:pos + 40]]
        data = run_ao(ao_bin, ["--readonly", "show", *ids, "--json", "--include-comments"])
        for detail in data if isinstance(data, list) else [data]:
            if isinstance(detail, dict):
                records[detail.get("id")] = detail
        if not set(ids).issubset(records):
            raise DigestError("incomplete task read; cursor unchanged")
    for task_id, updated, previous, changed in candidates:
        detail = records[task_id]
        comments = detail.get("comments")
        comments = comments if isinstance(comments, list) else []
        comment = latest_comment([item for item in comments if isinstance(item, dict)])
        commented = text((comment or {}).get("created_at"))
        if commented and (not updated or parse_time(commented) > parse_time(updated)):
            updated = commented
        if not updated or (boundary and parse_time(updated) < boundary and not changed):
            continue
        recent = [e for e in evidence(detail) if not boundary or not e["at"] or parse_time(e["at"]) >= boundary]
        if changed and not recent:
            recent = list(evidence(detail))[:1]
        # A waiting note adds context but cannot resolve an earlier report.
        waiting = []
        progress = []
        for event in recent:
            if re.match(r"^(?:等待|waiting\b)", event["text"], re.I) and event["kind"] not in ("review", "verdict"):
                if not progress:
                    waiting.append(event["text"])
            elif event["kind"] != "maintenance":
                progress.append(event)
        effective = progress[0] if progress else None
        if not effective and recent and not waiting:
            effective = recent[0]
        decision = next((note for note in waiting if re.search(
            r"人工|确认|审批|授权|决策|裁决|待决|decision|approval|confirmation|human", note, re.I)), "")
        report = text((comment or {}).get("text") or detail.get("notes")
                      or detail.get("description") or "状态有更新")
        summary = sanitize(report)
        fields = dict(re.findall(
            r"(?im)^[ \t]*(error_summary|blocked_reason|next_action|notes|evidence|goal|summary):[ \t]*(.+)$",
            report,
        ))
        fields = {key.lower(): value.strip() for key, value in fields.items()
                  if value.strip().lower() not in {"", "none", "n/a", "无"}}
        result = (fields.get("error_summary") or fields.get("blocked_reason") or fields.get("summary")
                  or fields.get("notes") or fields.get("evidence") or fields.get("goal"))
        action = fields.get("next_action")
        brief = sanitize(result or action or summary, 80)
        if result and action:
            brief = sanitize(result, 38) + " → " + sanitize(action, 38)
        status = sanitize(detail.get("status") or "unknown", 80)
        meta = metadata_of(detail)
        role = meta.get("workerRole") or meta.get("worker_role") or meta.get("worker") or detail.get("assignee")
        kind = recent[0]["kind"] if recent else "note"
        if effective:
            kind = effective["kind"]
            brief = effective["text"] + (" → " + effective["next"] if effective["next"] else "")
        if effective and kind not in ("resolved", "verdict") and status != "closed":
            for prior in progress:
                if prior["kind"] in ("resolved", "verdict"):
                    break
                if prior["kind"] == "attention" and prior != effective:
                    brief = prior["text"] + " → " + brief
                    kind = "attention"
                    break
        if waiting:
            context = decision or waiting[0]
            if not effective or kind in ("resolved", "verdict"):
                kind, brief = "note", context
            elif context.strip("。… .").lower() not in ("等待", "waiting"):
                brief = sanitize(brief, 120) + " → " + context
        pending = "是" if (decision or
            status.lower() == "blocked" or kind == "attention" or meta.get("wait_human") or meta.get("pending_decision")
            or any(word in summary.lower() for word in ("human", "decision", "pending", "待决"))
        ) else "否"
        if kind == "resolved":
            pending = "否"
        identity = text((comment or {}).get("id")) or updated
        if commented and parse_time(updated) > parse_time(commented):
            identity = updated
        legacy = sanitize("%s@%s" % (task_id, identity), 180)
        event_key = legacy
        if legacy != "%s@%s" % (task_id, identity):
            # Old redacted UUID keys cannot distinguish successive comments.
            event_key = task_id + "@" + hashlib.sha256(identity.encode()).hexdigest()[:24]
            if previous is None and legacy in sent and last_sent_at and parse_time(updated) <= parse_time(last_sent_at):
                continue
        if event_key in sent:
            continue
        events.append(
            {
                "key": event_key,
                "task": task_id,
                "status": status,
                "summary": summary,
                "brief": brief,
                "role": sanitize(role, 40),
                "kind": kind,
                "pending": pending,
                "updated_at": updated,
            }
        )
    events.sort(key=lambda item: (item["updated_at"], item["key"]))
    return events


def digest_message(recipient: str, events: list[dict[str, str]], trace_id: str = "",
                   start: str = "", end: str = "") -> str:
    message = email.message.EmailMessage()
    message["To"] = recipient
    zone = timezone(timedelta(hours=8))
    end = end or now_text()
    start = start or min((e.get("updated_at") or end for e in events), default=end)
    times = [parse_time(t).astimezone(zone).strftime("%m-%d %H:%M:%S") for t in (start, end)]
    unique = {}
    for event in sorted(events, key=lambda e: e.get("updated_at", "")):
        prior = unique.get(event["task"])
        if prior and event.get("kind") == "maintenance" and prior.get("kind") != "maintenance":
            continue
        if prior and prior["pending"] == "是" and event["pending"] != "是" and event["status"] != "closed":
            if not re.search("恢复|解除|已解决|resolved", event.get("brief") or event["summary"], re.I):
                event = dict(event, pending="是", brief=(prior.get("brief") or prior["summary"]) + " → " +
                             (event.get("brief") or event["summary"]))
        unique[event["task"]] = event
    pending_count = sum(e["pending"] == "是" for e in unique.values())
    message["Subject"] = (f"Agent Ops 离线摘要 {times[0]}–{times[1]} +08:00"
                          f" · {len(unique)} 项 · 待决 {pending_count}")
    lines = ["Agent Ops 离线摘要"]
    maintenance = []
    for event in sorted(unique.values(), key=lambda e: (e["pending"] != "是", e.get("kind") != "review")):
        if event.get("kind") == "maintenance" and event["pending"] != "是":
            maintenance.append(event["task"])
            continue
        label = "待决" if event["pending"] == "是" else "待验" if event.get("kind") == "review" else "进展"
        brief = sanitize(event.get("brief") or event["summary"], 240 if event.get("brief") and label != "进展" else 80)
        role = sanitize(event.get("role") or "未指定", 40)
        lines.append(f'任务: {event["task"]} [{label} · {sanitize(event["status"])} · {role}] {brief}')
    if maintenance:
        lines.append("维护 " + str(len(maintenance)) + " 项 · " + " ".join(maintenance))
    if trace_id:
        lines.append("AO 追踪编号: " + trace_id)
    message.set_content("\n".join(lines))
    return message.as_string()


ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts/agentops_bd.sh"


def check_authority() -> None:
    # Use the same path validation as CLI reads, including status-only calls.
    if subprocess.run([str(WRAPPER), "--authority", "role"], stdout=subprocess.DEVNULL).returncode:
        raise DigestError("remote_repo is not an AO authority")


def authority_command(argv: list[str]) -> list[str] | None:
    config = Path.home() / ".config/agent-ops/agentops.conf"
    if not os.access(config, os.R_OK):
        config = ROOT / "config/agentops.conf"
    if os.environ.get("AGENTOPS_CONFIG"):
        config = Path(os.environ["AGENTOPS_CONFIG"])
    values = {}
    if config.is_file():
        for line in config.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep:
                values[key.strip()] = value.strip()
    host = os.getenv("AGENTOPS_SSH_HOST") or values.get("ssh_host")
    repo = os.getenv("AGENTOPS_SSH_REPO") or values.get("remote_repo") or "~/agent-ops"
    role = os.getenv("AGENTOPS_ROLE") or values.get("role")
    if role == "authority" or (not role and not host and (ROOT / ".beads").is_dir()):
        check_authority()
        return None
    if not host:
        raise DigestError("set ssh_host in AO config")
    directory = shlex.quote(repo)
    for prefix in ("~/", "$HOME/"):
        if repo.startswith(prefix):
            directory = '"$HOME"/' + shlex.quote(repo[len(prefix):])
    command = "cd %s && exec %s" % (
        directory, shlex.join(["python3", "scripts/agentops_offline_digest.py", *argv])
    )
    return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=8", "--", host, command]


def send_mail(message: str, *, to: str) -> None:
    # Optional authority-local executable. Never retry via SMTP on bridge failure.
    if os.path.lexists(DIGEST_SENDER):
        subprocess.run(
            [str(DIGEST_SENDER), to], input=message, text=True,
            capture_output=True, timeout=45, check=True,
        )
        return
    load_dev_viewer_sender()(message, to=to)


def load_dev_viewer_sender() -> Callable[..., None]:
    configured = os.environ.get("DEV_VIEWER_MANAGER", "").strip()
    if not configured:
        for candidate in (
            os.environ.get("AGENTOPS_ROUTE_CONFIG", "").strip(),
            os.environ.get("AGENTOPS_ROUTES_CONFIG", "").strip(),
            os.path.expanduser("~/.agents/agentops-routes.json"),
            str(ROOT / "config" / "agentops-routes.json"),
        ):
            if candidate and Path(candidate).is_file():
                try:
                    data = json.loads(Path(candidate).read_text(encoding="utf-8"))
                    digest = data.get("digest") if isinstance(data, dict) else None
                    if isinstance(digest, dict):
                        configured = str(digest.get("viewer_script") or "").strip()
                    break
                except (OSError, ValueError):
                    break
    if not configured:
        raise DigestError("dev-viewer SMTP manager is unavailable")
    module_path = Path(configured).expanduser()
    if not module_path.is_file():
        raise DigestError("dev-viewer SMTP manager is unavailable")
    spec = importlib.util.spec_from_file_location("agentops_dev_viewer_manager", module_path)
    if spec is None or spec.loader is None:
        raise DigestError("dev-viewer SMTP manager is unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    sender = getattr(module, "send_email", None)
    if not callable(sender):
        raise DigestError("dev-viewer SMTP sender is unavailable")
    smtp_url = getattr(module, "DEFAULT_SMTP_URL", "smtp://smtp.gmail.com:587")
    credentials = getattr(module, "DEFAULT_SMTP_CREDENTIAL_FILE", None)
    if credentials is None:
        raise DigestError("dev-viewer SMTP credentials path is unavailable")

    def send(message: str, *, to: str, **_ignored: Any) -> None:
        sender(
            message,
            to=to,
            smtp_url=smtp_url,
            smtp_credential_file=credentials,
        )

    return send


def offline(path: Path, recipient: str, debug: bool = False) -> dict[str, Any]:
    state = load_state(path)
    state["status"] = "offline"
    state["interval_seconds"] = 0 if debug else DEFAULT_INTERVAL
    state["debug_remaining"] = DEBUG_CHECKS if debug else 0
    if recipient:
        state["recipient"] = recipient
    if not state.get("cursor"):
        state["cursor"] = now_text()
    save_state(path, state)
    return state


def online(path: Path) -> dict[str, Any]:
    state = load_state(path)
    state["status"] = "online"
    state["debug_remaining"] = 0
    save_state(path, state)
    return state


def send_digest(
    path: Path,
    ao_bin: str,
    sender: Callable[..., None] | None,
    recipient: str = "",
    interval: int | None = None,
    dry_run: bool = False,
    trace_id: str = "",
) -> str:
    state = load_state(path)
    if state.get("status") != "offline":
        return "online: no digest sent"
    remaining = int(state.get("debug_remaining") or 0)
    if remaining == 0 and state.get("interval_seconds") in (0, LEGACY_DEBUG_INTERVAL):
        return "debug: checks complete"
    interval = int(state.get("interval_seconds") or interval or DEFAULT_INTERVAL)
    target = text(recipient or state.get("recipient"))
    if not target or "@" not in target:
        raise DigestError("recipient is required while offline")
    pending = state.get("pending")
    if remaining:
        events = [{
            "task": "offline-debug",
            "status": "debug",
            "summary": "离线摘要测试邮件，未查询任务板",
            "pending": "否",
        }]
    elif pending is not None:
        events = pending["events"]
    else:
        if state.get("last_sent_at"):
            elapsed = (parse_time(now_text()) - parse_time(state["last_sent_at"])).total_seconds()
            if elapsed < interval:
                return "interval: no digest sent"
        cutoff = now_text()
        events = collect_events(
            ao_bin, text(state.get("cursor")), state.get("sent_keys") or [],
            text(state.get("last_sent_at")), state.setdefault("comment_counts", {}),
        )
        if not events:
            if not dry_run:
                save_state(path, state)
            return "no-new-events: no digest sent"
        pending = {
            "events": events,
            "cursor": max(filter(None, [state.get("cursor")] + [item["updated_at"] for item in events]), key=parse_time),
            "recipient": target,
            "created_at": cutoff,
        }
        state["pending"] = pending
        if not dry_run:
            save_state(path, state)
    end = (pending or {}).get("created_at") if not remaining else None
    body = digest_message(target, events, trace_id, text(state.get("cursor")), end)
    if dry_run:
        return body
    try:
        if sender is None:
            sender = send_mail
        sender(body, to=target)
    except Exception as exc:  # sender errors must leave pending state intact
        if remaining:
            raise DigestError("Mail test failed, debug count unchanged") from exc
        raise DigestError("Mail send failed; pending digest retained") from exc
    accepted_at = now_text()
    if trace_id:
        state["last_accepted"] = {"trace_id": trace_id, "at": accepted_at}
    if remaining:
        state["debug_remaining"] = remaining - 1
        save_state(path, state)
        return "sent: 1 event(s)"
    state["cursor"] = pending["cursor"]
    state["sent_keys"] = list(
        dict.fromkeys(
            list(state.get("sent_keys") or [])
            + [event["key"] for event in pending["events"]]
        )
    )[-2000:]
    state["last_sent_at"] = accepted_at
    state["pending"] = None
    save_state(path, state)
    return "sent: %d event(s)" % len(pending["events"])


def state_summary(state: dict[str, Any]) -> str:
    pending = state.get("pending") or {}
    last = state.get("last_accepted") or {}
    return json.dumps({
        "status": state["status"], "recipient": state.get("recipient", ""),
        "interval_seconds": state.get("interval_seconds"), "debug_remaining": state.get("debug_remaining", 0),
        "pending_events": len(pending.get("events", [])),
        "last_sent_at": last.get("at") or state.get("last_sent_at"),
        "last_trace_id": last.get("trace_id"),
    }, ensure_ascii=False)


def send_report(path: Path, ao_bin: str, recipient: str) -> int:
    trace_id = "ao-" + secrets.token_hex(8)
    state = load_state(path)
    previous = state.get("last_accepted") or {}
    try:
        detail = send_digest(path, ao_bin, None, recipient, trace_id=trace_id)
    except (DigestError, OSError, subprocess.SubprocessError) as exc:
        detail = str(exc) if isinstance(exc, DigestError) else "authority or state error"
        status = "failed"
    else:
        status = "accepted" if detail.startswith("sent:") else "skipped"
    zone = timezone(timedelta(hours=8))
    timestamp = parse_time(now_text()).astimezone(zone).isoformat()
    if status == "skipped":
        reason = detail.split(":", 1)[0]
        output = f"{timestamp} | status=skipped | {reason}"
    else:
        if status == "accepted":
            detail = re.sub(r"^sent: (\d+) event\(s\)$", r"\1 条事件", detail)
        output = f"{timestamp} | status={status} trace_id={trace_id} | {detail}"
    if status != "accepted":
        last = previous.get("at") or state.get("last_sent_at")
        if last:
            last_at = parse_time(last).astimezone(zone).strftime("%m-%d %H:%M:%S")
            output += f" | 上次受理 {last_at} last_trace_id={previous.get('trace_id') or 'unknown'}"
    print(output, file=sys.stderr if status == "failed" else sys.stdout)
    return 2 if status == "failed" else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentops_offline_digest")
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--ao-bin", default=os.environ.get("AGENTOPS_AO_BIN") or str(WRAPPER))
    parser.add_argument("--to", default=os.environ.get("AGENTOPS_DIGEST_TO", ""))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--debug", action="store_true", help="allow three immediate test sends without reading tasks")
    parser.add_argument("command", choices=("status", "offline", "online", "send"))
    parser.add_argument("--authority", action="store_true", help=argparse.SUPPRESS)
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv)
    try:
        if args.authority:
            check_authority()
        else:
            if args.to and not any(a == "--to" or a.startswith("--to=") for a in argv):
                argv.extend(["--to", args.to])
            remote = authority_command(["--authority", *argv])
            if remote:
                return subprocess.run(remote, check=False).returncode
        if args.command == "status":
            print(state_summary(load_state(args.state_file)))
        elif args.command == "offline":
            print(state_summary(offline(args.state_file, args.to, args.debug)))
        elif args.command == "online":
            print(state_summary(online(args.state_file)))
        elif args.dry_run:
            print(send_digest(args.state_file, args.ao_bin, None, args.to, dry_run=True))
        else:
            return send_report(args.state_file, args.ao_bin, args.to)
        return 0
    except (OSError, subprocess.SubprocessError):
        print("offline digest: authority unavailable", file=sys.stderr)
        return 2
    except DigestError as exc:
        print("offline digest: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
