#!/usr/bin/env python3
"""Render the authoritative beads database as a read-only TASKS.md board.

Use ``ao`` for task operations. This script is the authority-side renderer and
is the only code that writes TASKS.md.

Usage:
  python3 scripts/tasks_view.py            # render and write TASKS.md
  python3 scripts/tasks_view.py --stdout   # print without writing
  python3 scripts/tasks_view.py --check    # 0 when the file is current
"""
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile

# launchd / 非登录 shell 的 PATH 很贫瘠（ao-t938）：显式补上常见 bd 安装位置
for _p in ("/opt/homebrew/bin", "/usr/local/bin"):
    if _p not in os.environ.get("PATH", "").split(":"):
        os.environ["PATH"] = _p + ":" + os.environ.get("PATH", "")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(SCRIPT_DIR)
OUT_PATH = os.path.abspath(
    os.environ.get("AGENTOPS_TASKS", os.path.join(ROOT, "TASKS.md"))
)
OUT = os.path.relpath(OUT_PATH, ROOT)
LOCK_TAG = hashlib.sha256(OUT_PATH.encode()).hexdigest()[:12]
LOCK_PATH = os.path.join(tempfile.gettempdir(), f"agentops-tasks-view-{LOCK_TAG}.lock")
MAX_EVIDENCE = 120
RECENT_TODO = 8
RECENT_CLOSED = 5
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")
SESSION_TOKEN_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:codex|opencode|claude|workbuddy)-[a-z0-9._-]+"
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r")\b"
)

# bd 状态 → 板面用语
STATUS = {"open": "todo", "in_progress": "doing", "blocked": "blocked",
          "closed": "closed", "deferred": "deferred", "pinned": "pinned",
          "hooked": "doing"}


def load():
    # Authority-side renderer: read the local beads database directly.
    process = subprocess.run(
        [BD, "list", "--all", "--json", "--limit", "0"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        sys.exit("bd list failed:\n%s" % (process.stderr or process.stdout))
    issues = json.loads(process.stdout)
    for i in issues:
        ref = i.get("external_ref") or ""
        i["_sort"] = int(ref[1:]) if ref.startswith("T") and ref[1:].isdigit() else 9999
    return issues


def status_of(i):
    st = STATUS.get(i["status"], i["status"])
    labels = i.get("labels") or []
    if st == "doing" and any(str(l).lower() == "review" for l in labels):
        return "review"
    return st


def metadata_of(i):
    value = i.get("metadata") or {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def clean_cell(value):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text.replace("|", "\\|")


def display_time(i):
    value = str(i.get("updated_at") or i.get("closed_at") or "")
    if len(value) >= 16 and value[10] == "T":
        return "%s %sZ" % (value[:10], value[11:16])
    return value


def owner_of(i):
    owner = clean_cell(metadata_of(i).get("owner"))
    return owner or "legacy"


def kind_of(i):
    metadata = metadata_of(i)
    kind = str(metadata.get("kind") or "").strip().lower()
    if kind in ("main", "subtask", "private", "task"):
        return kind
    if str(metadata.get("parent") or "").strip():
        return "subtask"
    return "task"


def group_of(i):
    """Group by the visible owner; private tasks therefore group under themselves."""
    return owner_of(i)


def worker_of(i):
    worker = clean_cell(metadata_of(i).get("worker"))
    if not worker:
        return "—"
    if i.get("status") != "closed" and not str(i.get("assignee") or "").strip():
        return "—"
    return worker


def progress_of(i):
    # bd list 不返回 comment 正文；只有列表实现提供 comments 时才使用最新一条。
    text = i.get("notes") or i.get("description") or ""
    comments = i.get("comments")
    if isinstance(comments, list) and comments:
        latest = comments[-1]
        if isinstance(latest, dict):
            text = latest.get("text") or latest.get("body") or text
        else:
            text = str(latest) or text
    text = re.sub(r"\s+", " ", str(text)).strip()
    text = SESSION_TOKEN_RE.sub("[session]", text)
    if len(text) > MAX_EVIDENCE:
        text = text[:MAX_EVIDENCE] + "…"
    stamp = display_time(i)
    if not text:
        return stamp or "—"
    return clean_cell(("%s · %s" % (stamp, text)) if stamp else text)


def render(issues):
    live = [i for i in issues if i["status"] != "closed"]
    active_statuses = {"doing", "review", "blocked"}
    active = sorted(
        [i for i in live if status_of(i) in active_statuses],
        key=lambda x: str(x.get("updated_at") or ""),
        reverse=True,
    )
    recent_todo = sorted(
        [i for i in live if status_of(i) not in active_statuses],
        key=lambda x: str(x.get("updated_at") or ""),
        reverse=True,
    )[:RECENT_TODO]
    closed = sorted([i for i in issues if i["status"] == "closed"],
                    key=lambda x: str(x.get("closed_at") or x.get("updated_at") or ""),
                    reverse=True)[:RECENT_CLOSED]
    rows = active + recent_todo + closed
    grouped = {}
    for issue in rows:
        grouped.setdefault(group_of(issue), []).append(issue)

    def issue_time(issue):
        return str(
            issue.get("updated_at")
            or issue.get("closed_at")
            or ""
        )

    def group_priority(item):
        _group, group_rows = item
        has_active = any(status_of(issue) in active_statuses for issue in group_rows)
        all_closed = all(issue.get("status") == "closed" for issue in group_rows)
        return 0 if has_active else 1 if not all_closed else 2

    def group_latest(item):
        _group, group_rows = item
        return max((issue_time(issue) for issue in group_rows), default="")

    def row_priority(issue):
        status = status_of(issue)
        if status in active_statuses:
            return 0
        if issue.get("status") == "closed":
            return 2
        return 1

    ordered_groups = sorted(grouped.items(), key=lambda item: item[0].lower())
    ordered_groups.sort(key=group_latest, reverse=True)
    ordered_groups.sort(key=group_priority)
    counts = {}
    for i in issues:
        counts[status_of(i)] = counts.get(status_of(i), 0) + 1

    lines = [
        "# TASKS",
        "",
        "> Generated by `scripts/tasks_view.py` from beads. Do not edit by hand.",
        "> Use `ao board` from a client or `ao --readonly list` for other views.",
        "> Rows are grouped by the visible owner signature; session IDs are hidden.",
        "",
        "Summary: %d issues | %s" % (
            len(issues),
            " | ".join("%s %d" % (key, counts[key]) for key in
                       ("todo", "doing", "review", "blocked", "closed")
                       if counts.get(key)),
        ),
        "",
    ]
    for group, group_rows in ordered_groups:
        lines.extend([
            "",
            "## %s" % group,
            "",
            "| ID | Task | Kind | Owner | Worker | Status | Recent activity |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ])
        recent_first = sorted(group_rows, key=issue_time, reverse=True)
        for i in sorted(recent_first, key=row_priority):
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                clean_cell(i.get("external_ref") or i["id"]),
                clean_cell(i.get("title")),
                kind_of(i),
                owner_of(i),
                worker_of(i),
                status_of(i),
                progress_of(i),
            ))
    hidden_live = len(live) - len(active) - len(recent_todo)
    hidden_closed = len([i for i in issues if i["status"] == "closed"]) - len(closed)
    lines.append("")
    if hidden_live > 0:
        lines.append(
            "> %d older todo issue(s) omitted; use `ao --readonly ready`."
            % hidden_live
        )
    if hidden_closed > 0:
        lines.append(
            "> %d closed issue(s) omitted; use "
            "`ao --readonly list --status closed`." % hidden_closed
        )
    lines.append(
        "> All doing/review/blocked issues are shown; the latest %d todo and "
        "%d closed issues are shown." % (RECENT_TODO, RECENT_CLOSED)
    )
    lines.append(
        "> Kind, owner, and worker values come from metadata. Session IDs are not displayed."
    )
    lines.append(
        "> Authoritative data lives in the authority checkout under `.beads/`."
    )
    return "\n".join(lines) + "\n"


def locked_render():
    """Serialize reads and writes so watcher and manual renders cannot race."""
    lock = open(LOCK_PATH, "a+", encoding="utf-8")
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
    return render(load()), lock


def atomic_write(text):
    tmp = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=os.path.dirname(OUT_PATH),
        prefix=".TASKS.md.", suffix=".tmp", delete=False,
    )
    try:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            mode = stat.S_IMODE(os.stat(OUT_PATH).st_mode)
        except FileNotFoundError:
            mode = 0o644
        os.chmod(tmp.name, mode)
        os.replace(tmp.name, OUT_PATH)
    finally:
        tmp.close()


def main():
    text, lock = locked_render()
    try:
        if "--stdout" in sys.argv:
            sys.stdout.write(text)
            return 0
        if "--check" in sys.argv:
            try:
                cur = open(OUT_PATH, encoding="utf-8").read()
            except FileNotFoundError:
                cur = ""
            if cur != text:
                print("TASKS.md is stale; rerun tasks_view.py")
                return 1
            print("TASKS.md is current")
            return 0
        atomic_write(text)
        print("Rendered %s (%d bytes)" % (OUT, len(text.encode())))
        return 0
    finally:
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
