"""Local projections of existing task records and independent comment evidence."""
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


def evidence(row):
    seen = set()
    comments = row.get("comments") or []
    for index, c in sorted(enumerate(comments), key=lambda pair: (instant(pair[1].get("created_at")), pair[0]), reverse=True):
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
        summary = fields.get("error_summary") or fields.get("notes") or fields.get("goal") or body
        yield dict(ref=clean(ref), at=clean(c.get("created_at")), source=clip(c.get("author"), 36),
                   kind=kind, text=clip(summary), next=clip(fields.get("next_action"), 70))


def card(row, info, last=2):
    item = task(row, info)
    meta = metadata_of(row)
    events = list(evidence(row))
    selected = events[:last]
    for kinds in (("dispatch",), ("review", "attention")):
        match = next((e for e in events if e["kind"] in kinds), None)
        if match and match not in selected:
            selected.append(match)
    return dict(id=item["id"], title=clip(item["title"]), status=item["status"],
                project=item["project"], roadmap=item["roadmap"], priority=item["priority"],
                owner=item["owner"], worker=item["worker"], blockers=item["blockers"],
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


def focus(pairs, offset, limit):
    selected, later = [], []
    for row, info in pairs:
        if info["status"] == "closed":
            continue
        if info["status"] == "blocked" or info["priority"] == "P0" or info["blockers"]:
            selected.append((0, line(row, info)))
        elif info["roadmap"] == "Now":
            selected.append((1, line(row, info)))
        elif info["roadmap"] == "Next":
            later.append((2, line(row, info)))
    selected.sort(key=lambda pair: pair[0])
    return page([entry for _, entry in selected + later[:3]], offset, limit) | {"more_next": max(0, len(later) - 3)}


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
                match = next((c for c in row.get("comments", []) if str(c.get("id")) == args.evidence), None)
                if not match:
                    raise SystemExit("compact: evidence not found")
                output.append(dict(task=key, ref=args.evidence, text=clean(match.get("text"))))
            else:
                output.append(card(row, lookup.get(key) or next(work_rows([row]))[1], args.last))
        result = output[0] if len(ids) == 1 else output
    elif args.command == "board":
        result = focus(pairs, args.offset, args.limit)
    else:
        rows = []
        for row, info in pairs:
            if args.status == "unclosed" and info["status"] == "closed":
                continue
            if args.status not in ("unclosed", "all", info["status"]):
                continue
            if args.project and project_key(args.project) != info["project"]:
                continue
            if args.role and args.role not in (task(row, info)["owner"], task(row, info)["worker"]):
                continue
            rows.append(line(row, info))
        rows.sort(key=lambda r: (r[3] not in ("blocked", "in_progress"), r[2], r[0]))
        result = page(rows, args.offset, args.limit)
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
