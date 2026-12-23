"""Local projections of existing task records and independent comment evidence."""
import hashlib
import re
from datetime import datetime, timezone

from agentops_web import metadata_of
from agentops_web_read import clean, task
from agentops_work import work_rows
from handoff_submit_check import fields_from


def clip(value, size=100):
    value = " ".join(clean(value).split())
    return value[:size] + ("…" if len(value) > size else "")


def instant(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.replace(tzinfo=dt.tzinfo or timezone.utc).timestamp()
    except (ValueError, OverflowError, OSError):
        return 0


def reference(comment):
    ref = str(comment.get("id") or "")
    if not ref or clean(ref) != ref:
        return "#" + hashlib.sha256((ref or str(comment)).encode()).hexdigest()[:16]
    return ref


def evidence(row):
    seen = set()
    comments = row.get("comments") or []
    for _, c in sorted(enumerate(c for c in comments if isinstance(c, dict)), key=lambda pair: (instant(pair[1].get("created_at")), pair[0]), reverse=True):
        body = str(c.get("text") or "").strip()
        if not body or re.match(r"^(?:heartbeat|lease refreshed)(?:$|[: ])", body, re.I):
            continue
        ref = str(c.get("id") or "")
        key = body if body.startswith("role-route ") else ref or (body, c.get("created_at"))
        if key in seen:
            continue
        seen.add(key)
        fields = fields_from(body)
        kind = "note"
        if "handoff dispatch" in body or "handoff revision" in body:
            kind = "dispatch"
        elif "handoff result" in body:
            kind = "review"
        elif "handoff verdict" in body:
            kind = "verdict"
        elif re.match(r"^(?:PM maintenance|PM 维护|维护)[:：]", body, re.I):
            kind = "maintenance"
        if re.search(r"(?i)delivery_failed|status:\s*(failed|blocked)|rc=[1-9]|待决|需要决策|阻塞|失败|暂停|撤回|改派|解除依赖|解除阻塞|进入 Now|升至 P0", body):
            kind = "attention"
        if re.search("解除阻塞|已恢复|已解决|已解阻", body) and "待决" not in body:
            kind = "resolved"
        summary = fields.get("error_summary") or fields.get("notes") or fields.get("goal") or body
        yield dict(ref=reference(c), at=clean(c.get("created_at")), source=clip(c.get("author"), 36),
                   kind=kind, text=clip(summary), next=clip(fields.get("next_action"), 70))


def card(row, info, last=2):
    item = task(row, info)
    meta = metadata_of(row)
    events = list(evidence(row))
    selected = events[:last]
    for kinds in (("dispatch",), ("review",), ("attention",)):
        match = next((e for e in events if e["kind"] in kinds), None)
        if match and match not in selected:
            selected.append(match)
    return dict(id=item["id"], title=clip(item["title"]), status=item["status"],
                project=item["project"], roadmap=item["roadmap"], priority=item["priority"],
                owner=item["owner"], worker=item["worker"], blockers=item["blockers"],
                blocked_reason=item["reason"] or ("原因待补" if item["status"] == "blocked" else ""),
                goal=clip(row.get("description")), updated=item["updated"],
                brief=clip(item["brief"]) if meta.get("brief") or not row.get("description") else "",
                brief_source=clean(meta.get("brief_source")), brief_at=clean(meta.get("brief_at")),
                progress=selected, detail="ao task show " + item["id"] + " --detail")


def line(row, info):
    item = task(row, info)
    return [item[k] for k in ("id", "roadmap", "priority", "status", "project", "worker")] + [clip(item["title"], 48)]


def page(rows, offset, limit):
    end = offset + limit
    return dict(items=rows[offset:end], total=len(rows), next_offset=end if end < len(rows) else None)


def index(read):
    rows = read(["list", "--all", "--brief", "--flat", "--json", "--limit", "0"])
    if not isinstance(rows, list):
        raise SystemExit("compact: invalid list response")
    return list(work_rows(rows))


def details(read, ids):
    result = {}
    for start in range(0, len(ids), 40):
        chunk = ids[start:start + 40]
        rows = read(["show", *chunk, "--include-comments", "--json"])
        if isinstance(rows, dict):
            rows = [rows]
        for row in rows or []:
            if row.get("id") in chunk:
                result[row["id"]] = row
        if not set(chunk).issubset(result):
            raise SystemExit("compact: incomplete task read")
    return result


def marker_state(token, state=None):
    """Cache only fingerprints and counts. A read never consumes a marker."""
    import json
    import os
    from pathlib import Path
    import tempfile
    base = Path.home() / ".cache/agent-ops/board"
    if state is None:
        if not re.fullmatch("[a-f0-9]{24}", token or ""):
            return {}
        try:
            return json.loads((base / token).read_text())
        except (OSError, ValueError):
            return {}
    raw = json.dumps(state, sort_keys=True, separators=(",", ":"))
    token = hashlib.sha256(raw.encode()).hexdigest()[:24]
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=base, mode="w", delete=False) as f:
        f.write(raw)
    os.replace(f.name, base / token)
    files = [p for p in base.iterdir() if re.fullmatch("[a-f0-9]{24}", p.name)]
    try:
        for p in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)[64:]:
            p.unlink(missing_ok=True)
    except FileNotFoundError:
        pass  # A concurrent reader already removed an old marker.
    return token


def focus(pairs, offset, limit, read, since, snapshot_id=None, browse=False):
    import agentops_route_vault as vault
    first_page = bool(snapshot_id and snapshot_id.startswith("first-"))
    old = marker_state(since) if since else {}
    overview = browse and (not old or first_page)
    notifications = {}
    for job in vault.load().get("role_notifications", {}).values():
        per_role = notifications.setdefault(job["task"], {})
        role = job["to_role"]
        if role not in per_role or job["start"] > per_role[role]["start"]:
            per_role[role] = job
    snapshot, fetch = {}, []
    for row, info in pairs:
        key = row["id"]
        meta = metadata_of(row)
        fingerprint = [row.get("comment_count"), row.get("updated_at"), info["status"],
                       info["priority"], info["roadmap"], bool(info["blockers"]),
                       clip(meta.get("workerRole") or row.get("assignee"))]
        for role, job in sorted(notifications.get(key, {}).items()):
            fingerprint.append([role, job["notification_id"], job["status"]])
        before = old.get(key, {})
        snapshot[key] = {"f": fingerprint}
        if info["status"] == "closed" and (not old or before.get("f") == fingerprint):
            continue
        changed = (before.get("f") or [])[:7] != fingerprint[:7]
        if not overview and row.get("comment_count") != 0 and (
                changed or before.get("watch") or row.get("comment_count") is None):
            fetch.append(key)
    records = details(read, fetch)
    buckets, maintenance, next_rows, history = [], [], [], []
    titles = {row["id"]: clip(row.get("title"), 36) for row, _ in pairs}
    for row, info in pairs:
        key = row["id"]
        before = old.get(key, {})
        after = snapshot[key]
        previous, current = before.get("f"), after["f"]
        meta = metadata_of(row)
        pending = meta.get("wait_human") or meta.get("pending_decision")
        if overview:
            if info["status"] == "closed":
                continue
            item = task(row, info)
            entry = [item[k] for k in ("id", "roadmap", "priority", "status", "project", "worker")] + [clip(item["title"], 48)]
            if pending:
                entry.append("待决")
            if item["reason"] or info["status"] == "blocked":
                entry.append("阻塞原因：" + (item["reason"] or "原因待补"))
            for dep in filter(None, info["blockers"].split(", ")):
                entry.append("等待 #" + clean(dep) + " " + (titles.get(dep) or "待核"))
            entry.extend(" ".join(d) for d in current[7:] if d[2] != "received")
            if item["brief"]:
                entry.append(clip(item["brief"], 60))
            stage = {"Now": 0, "Next": 1, "Later": 2}.get(info["roadmap"], 3)
            urgent = pending or info["status"] == "blocked" or info["priority"] == "P0" or bool(info["blockers"])
            buckets.append(((not urgent, stage, info["priority"]), entry))
            continue
        events = list(evidence(records[key])) if key in records else []
        def identity(event):
            return hashlib.sha256(str(event).encode()).hexdigest()[:16]
        seen = before.get("ids", [])
        fresh = [e for e in events if identity(e) not in seen] if old else []
        if previous and not seen and isinstance(previous[0], int) and isinstance(current[0], int):
            # A cold page has counts but no comment IDs. Ignore only the known prefix.
            comments = records.get(key, {}).get("comments") or []
            if 0 < previous[0] < current[0] == len(comments):
                fresh = list(evidence({"comments": comments[previous[0]:]}))
        after["ids"] = [identity(e) for e in events] if key in records else seen
        changes = []
        for delivery in current[7:]:
            if delivery[2] != "received" or (previous and delivery not in previous[7:]):
                changes.append(" ".join(delivery))
        if previous:
            for col, value, label in ((2, "closed", "关闭"), (2, "deferred", "暂缓"),
                                      (3, "P0", "升 P0"), (4, "Now", "进入 Now")):
                if previous[col] != value and current[col] == value:
                    changes.append(label)
            if (previous[5] and not current[5]) or (previous[2] == "blocked" and current[2] != "blocked"):
                changes.append("解阻")
            if previous[6] != current[6]:
                changes.append("改派")
        if info["status"] == "closed" and not changes and not any(e["kind"] in ("review", "attention", "verdict") for e in fresh):
            continue
        if pending:
            changes.append("待决")
        active = []
        for event in events:
            if event["kind"] in ("verdict", "resolved"):
                break
            if event["kind"] in ("attention", "review"):
                active.append(event)
                break
        after["watch"] = bool(active)
        if info["blockers"]:
            changes.append("依赖 " + clip(info["blockers"], 60))
        urgent = bool(changes or active or info["status"] == "blocked" or info["priority"] == "P0" or current[5])
        if not urgent and fresh and all(e["kind"] == "maintenance" for e in fresh):
            maintenance.append(clean(key))
            fresh = []
        elif not urgent and old and previous != current and not fresh:
            if previous and previous[:1] == current[:1] and previous[2] == current[2] and previous[3:5] != current[3:5]:
                maintenance.append(clean(key))
            elif not previous or previous[0] == current[0] or previous[2] != current[2]:
                changes.append("变动待核")
        notes = [e for e in fresh if e["kind"] != "maintenance"]
        if active and active[0] not in notes:
            notes.append(active[0])
        notes.sort(key=lambda e: e["kind"] not in ("attention", "review"))
        if info["status"] == "blocked":
            changes.append("阻塞原因：" + (task(records.get(key, row), info)["reason"] or "原因待补"))
        entry = line(row, info) + changes
        entry.extend([e["kind"], e["ref"], e["at"], e["source"], e["text"], e["next"]] for e in notes[:3])
        if len(notes) > 3:
            entry.append(f"+{len(notes)-3} · --detail")
        if info["status"] == "closed":
            history.append(entry)
        elif urgent or notes or changes:
            rank = 0 if urgent else 1
            if old and (fresh or previous != current):
                rank -= 2
            buckets.append((rank, entry))
        elif info["roadmap"] == "Now":
            buckets.append((2, entry))
        elif info["roadmap"] == "Next":
            next_rows.append(entry)
    buckets.sort(key=lambda pair: pair[0])
    entries = [e for _, e in buckets] + next_rows[:3] + history
    result = page(entries, offset, limit)
    # Bind the continuation to the original baseline, page boundary and ordered output.
    token = marker_state(None, snapshot)
    baseline = since if old and not overview else "initial"

    def continuation(position):
        data = (baseline, token, position, entries)
        return ("first-" if overview else "") + hashlib.sha256(repr(data).encode()).hexdigest()[:24]

    if offset and snapshot_id != continuation(offset):
        result.update(restart=True, reason="snapshot changed or missing; repeat from offset 0",
                      marker=baseline, next_offset=None, reset=True)
    elif result["next_offset"] is not None:
        result.update(marker=token if overview else baseline, snapshot=continuation(result["next_offset"]))
    else:
        result["marker"] = token
    result.update(reset=result.get("reset", overview or not bool(old)),
                  maintenance=len(maintenance), more_next=max(0, len(next_rows)-3))
    return result


def board_text(result, short):
    from agentops_web_read import STATES
    if result.get("restart"):
        return "数据已变化，请从第 1 页重读 · " + result["marker"]
    heading = "未关闭" if result["reset"] else "本轮变化与重点"
    lines = [f"{heading} · {result['total']} 项"]
    for key, stage, priority, status, project, worker, title, *extras in result["items"]:
        tags = [s for s in (stage, priority) if s != "unset"]
        fields = [*tags, STATES.get(status, status), key, project or "未分类", worker, title]
        lines.append((" " if short else " · ").join(fields))
        for extra in extras:
            if isinstance(extra, list):
                extra = " → ".join(filter(None, extra[-2:]))
            lines.append("  " + clip(extra, 38 if short else 140))
    if result["next_offset"] is not None:
        lines.append(f"还有 {result['total'] - result['next_offset']} 项 · --text --offset {result['next_offset']} --snapshot {result['snapshot']}")
    if result["maintenance"] or result["more_next"]:
        lines.append(f"维护 {result['maintenance']} 项 · Next 另有 {result['more_next']} 项")
    return "\n".join(lines)


def compact(args, read):
    import json
    from agentops_work import project_key
    pairs = index(read)
    if args.command == "show":
        ids = list(dict.fromkeys(args.task))
        records = details(read, ids)
        lookup = {row["id"]: info for row, info in pairs}
        output = []
        for key in ids:
            row = records[key]
            if args.evidence:
                match = next((c for c in row.get("comments", []) if reference(c) == args.evidence), None)
                if not match:
                    raise SystemExit("compact: evidence not found")
                output.append(dict(task=key, ref=args.evidence, text=clean(match.get("text"))))
            else:
                output.append(card(row, lookup.get(key) or next(work_rows([row]))[1], args.last))
        result = output[0] if len(ids) == 1 else output
    elif args.command == "board":
        result = focus(pairs, args.offset, args.limit, read, args.since, getattr(args, "snapshot", None), browse=True)
        if getattr(args, "text", False):
            print(board_text(result, args.compact))
            return
    else:
        rows = []
        for row, info in pairs:
            if args.status == "unclosed" and info["status"] == "closed":
                continue
            if args.status not in ("unclosed", "all", info["status"]):
                continue
            if args.project and project_key("" if args.project == "~" else args.project) != info["project"]:
                continue
            if args.role and args.role not in (task(row, info)["owner"], task(row, info)["worker"]):
                continue
            rows.append(line(row, info))
        rows.sort(key=lambda r: (r[3] not in ("blocked", "in_progress"), r[2], r[0]))
        result = page(rows, args.offset, args.limit)
        if args.text:
            from agentops_web_read import STATES
            lines = []
            for key, stage, priority, status, project, worker, title in result["items"]:
                lines.append(" · ".join((key, STATES.get(status, status),
                                         stage if stage != "unset" else "未排期",
                                         priority if priority != "unset" else "未定级",
                                         project or "未分类", worker, title)))
            footer = f"共 {result['total']} 项"
            if result["next_offset"] is not None:
                footer += f" · 下一页 --offset {result['next_offset']}"
            print("\n".join([*lines, footer]))
            return
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
