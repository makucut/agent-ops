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
PREFIX = {"todo": "⬜", "doing": "⏳", "review": "👀", "blocked": "⛔", "done": "✅"}
STATUS_ORDER = {"doing": 0, "review": 1, "blocked": 2, "todo": 3, "done": 4}
ID_MARKER = "agentops-id:"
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


def parse_bd():
    """从 beads 读任务。id 用 external_ref（T0xx）保持与历史一致。"""
    process = subprocess.run(
        [BD, "list", "--all", "--json", "--limit", "0"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise RuntimeError("bd list failed: %s" % (process.stderr or process.stdout)[:300])
    rows = []
    for i in json.loads(process.stdout):
        status = BD_STATUS.get(i.get("status"), i.get("status") or "todo")
        labels = [str(x).lower() for x in (i.get("labels") or [])]
        metadata = metadata_of(i)
        if status == "doing" and "review" in labels:
            status = "review"
        ev = (i.get("description") or "").replace("\n", " ").strip()
        for pref in ("TASKS.md 证据：", "TASKS.md 证据:"):
            if ev.startswith(pref):
                ev = ev[len(pref):]
                break
        rows.append({
            "id": i.get("external_ref") or i.get("id"),
            "task": i.get("title") or "",
            "kind": metadata.get("kind") or (
                "subtask" if metadata.get("parent") else "task"
            ),
            "status": status,
            "evidence": ev or "—",
            "owner": metadata.get("owner") or "legacy",
            "worker": (metadata.get("worker") or "—") if i.get("assignee") else "—",
            "updated_at": i.get("updated_at") or "",
            "closed_at": i.get("closed_at") or "",
        })
    rows.sort(key=lambda r: r["id"])
    return rows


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
    """Return the agent the user can see doing the work."""
    worker = str(row.get("worker") or "").strip()
    if worker and worker != "—":
        return worker
    return str(row.get("owner") or "legacy").strip() or "legacy"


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
    return "%s [%s] %s %s" % (
        PREFIX.get(row["status"], "•"),
        visible_signature(row),
        row["id"],
        row["task"],
    )


def reminder_body(row):
    return "\n".join([
        "%s %s" % (ID_MARKER, row["id"]),
        "状态: %s" % row["status"],
        "类型: %s" % row.get("kind", "task"),
        "owner: %s" % row.get("owner", "legacy"),
        "worker: %s" % row.get("worker", "—"),
        "证据: %s" % row["evidence"],
    ])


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
        lines.append('  set taskBody to %s' % body)
        lines.append('  set taskDone to %s' % done)
        lines.append('  set matchedIndex to 0')
        lines.append('  repeat with i from 1 to candidateCount')
        lines.append('    set candidateName to item i of candidateNames')
        lines.append('    set candidateBody to item i of candidateBodies')
        lines.append(
            '    if candidateBody contains taskMarker or '
            'candidateName contains (" " & "%s" & " ") then' % esc(r["id"])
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
    if args.fingerprint:
        print(visible_fingerprint(rows))
        return 0

    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("近期看板 %d 条，状态分布: %s" % (len(rows), counts), flush=True)

    if args.dry_run:
        for r in rows[:6]:
            print("  %s %s %s" % (PREFIX.get(r["status"], "•"), r["id"], r["task"]))
        print("(dry-run，未写入提醒事项)")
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
