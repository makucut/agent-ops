#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
One-way sync from the authority beads database to Apple Reminders.

The update is incremental and keyed by the stable ``agentops-id:`` marker.
Reminders that no longer belong to the recent board are intentionally left
alone. This script never rebuilds or deletes a list, avoiding thousands of
items accumulating in Apple's "Recently Deleted" area.

The AppleScript reads names, bodies, and completion state in batches and only
updates reminders whose visible fields changed. Internal heartbeat metadata
does not trigger AppleScript writes.

Usage:
  python3 sync_tasks_to_reminders.py --dry-run
  python3 sync_tasks_to_reminders.py --fingerprint
  python3 sync_tasks_to_reminders.py
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LIST_NAME = os.environ.get("AGENTOPS_REMINDERS_LIST", "Agent Ops · 近期")
STATUS_ORDER = {"doing": 0, "review": 1, "blocked": 2, "todo": 3, "done": 4}
ID_MARKER = "agentops-id:"
UNCLAIMED_WORKER = "待认领"
UNVERIFIED_OWNER = "待核实"
NO_PROGRESS = "暂无进展"
MAX_BRIEF_CHARS = 240
RECENT_TODO = 8
RECENT_CLOSED = 5
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")


BD_STATUS = {"open": "todo", "in_progress": "doing", "blocked": "blocked",
             "closed": "done", "deferred": "todo", "pinned": "todo", "hooked": "doing"}


def metadata_of(issue):
    metadata = issue.get("metadata") or {}
    if isinstance(metadata, dict):
        return metadata
    if isinstance(metadata, str):
        try:
            parsed = json.loads(metadata)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def coordinator_registry(issues):
    """Return registered coordinator duty identities keyed by human main ID."""
    registry = {}
    for issue in issues:
        metadata = metadata_of(issue)
        if str(metadata.get("kind", "")).lower() != "main":
            continue
        if str(metadata.get("owner", "")).lower() != "human":
            continue
        coordinator = str(metadata.get("coordinator") or "").strip()
        machine = str(metadata.get("coordinator_machine") or "").strip()
        if not coordinator:
            continue
        duty = coordinator_duty_name(metadata, issue.get("title"))
        registry[str(issue.get("id") or "")] = {
            "identity": identity_with_machine(duty, machine),
            "duty": duty,
        }
    return registry


def coordinator_duty_name(metadata, title):
    """Use a registered duty short name, never a model or machine inference."""
    raw = str(
        metadata.get("coordinator_duty") or metadata.get("duty") or title or ""
    ).strip()
    for separator in ("｜", "|"):
        if separator in raw:
            candidate = raw.split(separator, 1)[0].strip()
            if candidate:
                raw = candidate
                break
    return clip_text(raw, 80)


def display_task_title(project, title):
    """Remove a matching full- or half-width project title prefix."""
    title = str(title or "").strip()
    project = str(project or "").strip()
    if project and title.startswith(project):
        remainder = title[len(project):].lstrip(" \u3000")
        for separator in ("｜", "|"):
            if remainder.startswith(separator):
                return remainder[len(separator):].strip()
    return title


def identity_with_machine(signature, machine):
    """Use the registered identity without inferring a person from a machine."""
    signature = str(signature or "").strip()
    machine = str(machine or "").strip()
    if not signature:
        return UNVERIFIED_OWNER
    if "@" in signature:
        return signature
    if not machine:
        return UNVERIFIED_OWNER
    return "%s@%s" % (signature, machine)


def registered_owner(issue_id, metadata, registry):
    parent = str(metadata.get("parent") or "").strip()
    if parent in registry:
        return registry[parent]["identity"]
    if str(metadata.get("kind", "")).lower() == "main":
        if str(issue_id or "").strip() in registry:
            return registry[str(issue_id)]["identity"]
    return UNVERIFIED_OWNER


def worker_identity(issue, metadata):
    if not str(issue.get("assignee") or "").strip():
        return UNCLAIMED_WORKER
    signature = str(metadata.get("worker") or "").strip()
    machine = str(metadata.get("worker_machine") or "").strip()
    if signature:
        return identity_with_machine(signature, machine)
    model = str(metadata.get("worker_model") or metadata.get("model") or "").strip()
    client = str(metadata.get("worker_client") or "").strip()
    if model and client and machine:
        return "%s/%s@%s" % (model, client, machine)
    return UNVERIFIED_OWNER


def clip_text(value, limit=MAX_BRIEF_CHARS):
    return " ".join(str(value or "").split())[:limit]


def deduplicate_rows(rows):
    """Keep one latest row for each project and visible issue ID."""
    latest = {}
    for row in rows:
        key = (str(row.get("project") or "unknown"), str(row.get("id") or "unknown"))
        previous = latest.get(key)
        if previous is None or row_time(row) >= row_time(previous):
            latest[key] = row
    return sorted(
        latest.values(),
        key=lambda row: (str(row.get("project") or ""), str(row.get("id") or "")),
    )


def parse_bd(issues=None):
    """Read the current board into safe reminder rows.

    ``issues`` is injectable for offline tests. Visible IDs come from the issue
    ID, while owner identity is resolved from the parent coordinator
    registration rather than from a machine or historical worker.
    """
    if issues is None:
        process = subprocess.run(
            [BD, "list", "--all", "--json", "--limit", "0"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if process.returncode != 0:
            raise RuntimeError(
                "bd list failed: %s" % (process.stderr or process.stdout)[:300]
            )
        issues = json.loads(process.stdout)
    registry = coordinator_registry(issues)
    rows = []
    for issue in issues:
        metadata = metadata_of(issue)
        status = BD_STATUS.get(issue.get("status"), issue.get("status") or "todo")
        labels = [str(label).lower() for label in (issue.get("labels") or [])]
        if status == "doing" and "review" in labels:
            status = "review"
        closed_reason = str(issue.get("close_reason") or "").strip()
        brief = clip_text(closed_reason) if status == "done" else ""
        rows.append({
            "id": issue.get("id"),
            "project": str(metadata.get("project") or "unknown"),
            "task": display_task_title(
                metadata.get("project"), issue.get("title")
            ),
            "kind": metadata.get("kind") or (
                "subtask" if metadata.get("parent") else "task"
            ),
            "status": status,
            "brief": brief,
            "owner": registered_owner(issue.get("id"), metadata, registry),
            "worker": worker_identity(issue, metadata),
            "updated_at": issue.get("updated_at") or "",
            "closed_at": issue.get("closed_at") or "",
        })
    return deduplicate_rows(rows)

def select_recent_rows(rows):
    """选择看板需要展示的近期任务，避免同步整库。"""
    active = [r for r in rows if r["status"] in ("doing", "review", "blocked")]
    todo = [r for r in rows if r["status"] == "todo"]
    closed = [r for r in rows if r["status"] == "done"]
    active.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    todo.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    closed.sort(
        key=lambda r: r.get("closed_at") or r.get("updated_at") or "",
        reverse=True,
    )
    return sort_reminder_rows(active + todo[:RECENT_TODO] + closed[:RECENT_CLOSED])


def visible_signature(row):
    """Return the visible worker, falling back to the registered owner."""
    worker = str(row.get("worker") or "").strip()
    if worker and worker not in (UNCLAIMED_WORKER, UNVERIFIED_OWNER):
        return worker
    owner = str(row.get("owner") or "").strip()
    return owner or UNVERIFIED_OWNER


def row_time(row):
    return str(row.get("updated_at") or row.get("closed_at") or "")


def sort_reminder_rows(rows):
    """Keep each visible agent contiguous and put active agents first."""
    grouped = {}
    for row in rows:
        grouped.setdefault(visible_signature(row), []).append(row)

    def has_active(signature):
        return any(
            row["status"] in ("doing", "review", "blocked")
            for row in grouped[signature]
        )

    def latest(signature):
        return max((row_time(row) for row in grouped[signature]), default="")

    signatures = sorted(grouped, key=lambda value: value.lower())
    signatures.sort(key=latest, reverse=True)
    signatures.sort(key=lambda value: 0 if has_active(value) else 1)

    result = []
    for signature in signatures:
        ordered = sorted(grouped[signature], key=lambda row: row["id"])
        ordered.sort(key=row_time, reverse=True)
        ordered.sort(key=lambda row: STATUS_ORDER.get(row["status"], 9))
        result.extend(ordered)
    return result


def esc(s):
    """转义 AppleScript 字符串字面量。"""
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _account_pick():
    """生成挑选“同步账户”（非本地）的 AppleScript 片段。"""
    return [
        '  set targetAccount to missing value',
        '  repeat with a in (accounts)',
        '    set an to (name of a)',
        '    if an is not "On My Mac" and an is not "On My Macintosh" and an is not "在我的电脑上" and an is not "本机" then',
        '      set targetAccount to a',
        '      exit repeat',
        '    end if',
        '  end repeat',
        '  if targetAccount is missing value then set targetAccount to (account 1)',
    ]


def reminder_title(row):
    return "%s : %s | %s" % (
        row["id"],
        row.get("project", "unknown"),
        display_task_title(row.get("project"), row.get("task")),
    )


def reminder_body(row):
    return "\n".join([
        "状态: %s" % row["status"],
        "owner: %s" % row.get("owner", UNVERIFIED_OWNER),
        "worker: %s" % row.get("worker", UNCLAIMED_WORKER),
        "brief: %s" % clip_text(row.get("brief") or NO_PROGRESS),
    ])


def render_preview(row):
    return "\n".join([reminder_title(row), *reminder_body(row).splitlines()])


def visible_fingerprint(rows):
    """只对提醒事项实际显示的字段取指纹。"""
    visible = []
    for row in sorted(rows, key=lambda r: r["id"]):
        visible.append({
            "title": reminder_title(row),
            "body": reminder_body(row),
            "completed": row["status"] == "done",
        })
    raw = json.dumps(visible, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def latest_progress_brief(comments, closed_reason="", issue_id=None):
    """Return the newest standard result, or the owner close reason when closed."""
    closed_reason = clip_text(closed_reason)
    if closed_reason:
        return closed_reason
    for comment in reversed(comments):
        text = str(comment.get("text") or comment.get("body") or "")
        fields = parse_standard_result(text)
        if not fields:
            continue
        result_task = str(fields.get("task") or "").strip()
        if issue_id and result_task and result_task != str(issue_id):
            continue
        status = str(fields.get("status") or "").strip().lower()
        value = str(fields.get("notes") or fields.get("evidence") or "").strip()
        if status == "blocked":
            value = "阻塞: %s" % (value or NO_PROGRESS)
        return clip_text(value or NO_PROGRESS)
    return NO_PROGRESS


def parse_standard_result(text):
    """Parse only a fenced ``handoff result`` block."""
    lines = str(text or "").splitlines()
    fields = {}
    active = False
    for line in lines:
        stripped = line.strip()
        if stripped == "```handoff result":
            if active:
                return {}
            active = True
            fields = {}
            continue
        if active and stripped == "```":
            return fields
        if not active or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower().replace(" ", "_")
        if key in {"task", "status", "notes", "evidence"}:
            fields[key] = value.strip()
    return {}


def read_comments(issue_id):
    process = subprocess.run(
        [BD, "comments", str(issue_id), "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise RuntimeError(
            "bd comments failed: %s" % (process.stderr or process.stdout)[:300]
        )
    comments = json.loads(process.stdout or "[]")
    return comments if isinstance(comments, list) else []


def refresh_briefs(rows, comments_loader=None):
    """Refresh only the selected rows from current result evidence."""
    loader = comments_loader or read_comments
    for row in rows:
        if row["status"] == "done" and row.get("brief"):
            continue
        closed_reason = row.get("brief", "") if row["status"] == "done" else ""
        row["brief"] = latest_progress_brief(
            loader(row["id"]), closed_reason, row["id"]
        )
    return rows


def build_applescript(rows):
    L = LIST_NAME
    lines = ['with timeout of 600 seconds', 'tell application "Reminders"']
    lines += _account_pick()
    lines.append('  if not (exists (list "%s" of targetAccount)) then' % L)
    lines.append('    make new list at end of (lists of targetAccount) with properties {name:"%s"}' % L)
    lines.append('  end if')
    lines.append('  set L to (list "%s" of targetAccount)' % L)
    lines.append('  set createdCount to 0')
    lines.append('  set updatedCount to 0')
    # Read the existing index once. Reading name/body inside a per-task loop
    # sends hundreds of AppleEvents and becomes unusably slow at board scale.
    lines.append('  set candidateNames to name of every reminder of L')
    lines.append('  set candidateBodies to body of every reminder of L')
    lines.append('  set candidateCompleted to completed of every reminder of L')
    lines.append('  set candidateCount to count of candidateNames')
    for r in rows:
        title = esc(reminder_title(r))
        marker = esc("%s %s" % (ID_MARKER, r["id"]))
        body_lines = [esc(line) for line in reminder_body(r).split("\n")]
        body = ' & linefeed & '.join('"%s"' % line for line in body_lines)
        done = "true" if r["status"] == "done" else "false"
        lines.append('  set taskTitle to "%s"' % title)
        lines.append('  set taskMarker to "%s"' % marker)
        lines.append(
            '  set taskTitleKey to "%s : %s |"' % (
                esc(r["id"]), esc(r.get("project", "unknown"))
            )
        )
        lines.append('  set taskBody to %s' % body)
        lines.append('  set taskDone to %s' % done)
        lines.append('  set matchedIndex to 0')
        lines.append('  repeat with i from 1 to candidateCount')
        lines.append('    set candidateName to item i of candidateNames')
        lines.append('    set candidateBody to item i of candidateBodies')
        lines.append(
            '    if candidateBody contains taskMarker or '
            'candidateName starts with taskTitleKey then'
        )
        lines.append('      set matchedIndex to i')
        lines.append('      exit repeat')
        lines.append('    end if')
        lines.append('  end repeat')
        lines.append('  if matchedIndex is 0 then')
        lines.append(
            '    make new reminder at end of L with properties '
            '{name:taskTitle, body:taskBody, completed:taskDone}'
        )
        lines.append('    set createdCount to createdCount + 1')
        lines.append('  else')
        lines.append('    set currentName to item matchedIndex of candidateNames')
        lines.append('    set currentBody to item matchedIndex of candidateBodies')
        lines.append('    set currentCompleted to item matchedIndex of candidateCompleted')
        lines.append(
            '    if currentName is not taskTitle or currentBody is not taskBody '
            'or currentCompleted is not taskDone then'
        )
        lines.append(
            '      set properties of reminder matchedIndex of L to '
            '{name:taskTitle, body:taskBody, completed:taskDone}'
        )
        lines.append('      set updatedCount to updatedCount + 1')
        lines.append('    end if')
        lines.append('  end if')
    lines.append(
        '  return ((count of reminders of L) as text) & "|" & '
        '(createdCount as text) & "|" & (updatedCount as text)'
    )
    lines.append('end tell')
    lines.append('end timeout')
    return "\n".join(lines)


def verify_script():
    L = LIST_NAME
    body = ['with timeout of 600 seconds', 'tell application "Reminders"']
    body += _account_pick()
    body.append('  if exists (list "%s" of targetAccount) then' % L)
    body.append('    return count of reminders of (list "%s" of targetAccount)' % L)
    body.append('  else')
    body.append('    return 0')
    body.append('  end if')
    body.append('end tell')
    body.append('end timeout')
    return "\n".join(body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只解析并打印，不修改提醒事项")
    ap.add_argument("--fingerprint", action="store_true", help="只输出近期看板的稳定指纹")
    args = ap.parse_args()

    rows = parse_bd()
    rows = select_recent_rows(rows)
    refresh_briefs(rows)
    if args.fingerprint:
        print(visible_fingerprint(rows))
        return 0

    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("近期看板 %d 条，状态分布: %s" % (len(rows), counts), flush=True)

    if args.dry_run:
        for index, row in enumerate(rows):
            if index:
                print()
            print(render_preview(row))
        print("\n(dry-run，未写入提醒事项)")
        return 0

    script = build_applescript(rows)
    p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if p.returncode != 0:
        print("osascript 执行失败 (exit %d):\n%s" % (p.returncode, p.stderr or p.stdout),
              file=sys.stderr, flush=True)
        low = (p.stderr or "").lower()
        if "not authorized" in low or "-1743" in low or "not allowed" in low:
            print(
                "=> 需要在 系统设置 → 隐私与安全性 → 自动化 / 提醒事项 中，"
                "允许 AgentOpsReminders（或启动它的 app）控制“提醒事项”，然后重跑。",
                file=sys.stderr, flush=True,
            )
        return 1

    got = (p.stdout or "").strip()
    print("已增量同步 %d 条任务到提醒事项列表「%s」；读回(total/created/updated)：%s"
          % (len(rows), LIST_NAME, got.replace("|", "/")), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
