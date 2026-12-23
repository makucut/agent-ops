#!/usr/bin/env python3
"""Read-only HTML application served on port 8787."""

import html
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

import agentops_web
from agentops_work import PHASES, project_key, work_rows
from agentops_web_http import WebResponse


STYLE = """
body { max-width:68rem; margin:auto; padding:1.2rem; font:16px/1.6 system-ui,sans-serif; color:#203348; background:#f4f7fa; overflow-wrap:anywhere }
a,b { color:#09675f; text-decoration:none }
a:hover { text-decoration:underline }
h1 { font-size:1.65rem }
h2 { margin:.3rem 0; font-size:1.15rem }
p { margin:.55rem 0 }
.projects { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,25rem),1fr)); gap:.6rem }
article,.projects a { background:white; border:1px solid #d7e0e8; border-radius:.65rem; padding:.9rem 1.1rem }
.projects [aria-current=page] { background:#e2f5ef; border-color:#168475 }
small,.meta { display:block; color:#526578; font-size:.85rem }
article,form { margin:.85rem 0 }
form { display:flex; gap:.6rem; align-items:center; flex-wrap:wrap }
input,select,button { font:inherit; border-radius:.4rem; padding:.5rem; border:1px solid #adbbc6; min-width:0 }
button { background:#09675f; color:white; padding-inline:1rem }
.waiting { border-left:3px solid #c98229; padding-left:.6rem; margin:.35rem 0; color:#804309 }
.meta time { display:inline-block }
.comment p { white-space:pre-wrap }
""".strip()


def escape(value):
    return html.escape(str(value or ""), quote=True)


def layout(title, body):
    return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s · Agent Ops</title>
<style>%s</style>
</head>
<body>
<header><nav><a href="/">Agent Ops · 工作看板</a></nav></header>
<main>%s</main>
</body>
</html>
""" % (escape(title), STYLE, body)


def response_html(status, title, body, extra_headers=None):
    headers = {
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'unsafe-inline'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        ),
        "Cache-Control": "no-store",
    }
    headers.update(extra_headers or {})
    return WebResponse(
        status,
        layout(title, body),
        content_type="text/html; charset=utf-8",
        headers=headers,
    )


STATES = {"open": "待办", "in_progress": "进行中", "blocked": "阻塞", "deferred": "暂缓", "closed": "已关闭", "unknown": "未知"}
PAGE = 30
SESSION_TOKEN = re.compile(r"(?<![A-Za-z0-9_-])ses_[A-Za-z0-9_-]+", re.I | re.ASCII)
SENSITIVE = re.compile(
    r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"
    r"|\b(?:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|(?:ses-|(?:rt|rr|nt|sk|ghp|github_pat|xox[baprs])[_-])[\w.-]+)"
    r"|(?:session(?:[_-]?id)?|cookie|authorization|thread[_-]?id|token|password|secret|api[_-]?key|handoff[_-]?code)"
    r"""["']?\s*[:=]\s*["']?(?:(?:bearer|basic)\s+)?[^\s,"']+|(?:bearer|basic)\s+[\w+/=.-]+"""
)


def clean(value):
    return SENSITIVE.sub("[已隐藏]", SESSION_TOKEN.sub("[已隐藏]", agentops_web.text(value)))


def stamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return "未记录"
    if not dt.tzinfo:
        return dt.strftime("%Y-%m-%d %H:%M") + " 时区未知"
    return dt.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M +08:00")


def project_name(key):
    return "Agent Ops" if key == "agent-ops" else key or "未分类"


def path(key):
    if key is None:
        return "/"
    return "/p/" + (quote(key, safe="").replace("~", "~~") if key else "~")


def maintenance_text(value):
    return re.search(r"handoff maintenance|no result/release after|\bidle \d+s\b", str(value), re.I)


def block_reason(row, comments=()):
    meta = agentops_web.metadata_of(row)
    for source in (meta, row):
        for key in ("blocked_reason", "block_reason", "blockedReason", "blockReason"):
            value = clean(source.get(key))
            if value and not maintenance_text(value):
                return value.splitlines()[0][:180]
    messages = [c.get("text") for c in reversed(comments)
                if isinstance(c, dict) and c.get("author") != "agentops-bd-maintenance"]
    for value in [row.get("notes"), row.get("description"), *messages]:
        if not isinstance(value, str) or maintenance_text(value):
            continue
        match = re.search(r"(?im)^[ \t]*(?:阻塞原因|block(?:ed)?[ _]reason)[ \t]*[:：][ \t]*(.+)$", value)
        if match:
            return clean(match.group(1))[:180]
    return ""


def waiting_lines(item, lookup):
    lines = []
    if item["status"] == "blocked":
        lines.append("阻塞原因：" + escape(item["reason"] or "原因待补"))
    for key in item["blockers"].split(", "):
        if not key:
            continue
        target = lookup.get(key)
        if not target:
            lines.append("等待 #%s 待核" % escape(key))
        else:
            url = path(target["project"]) + "/tasks/" + quote(key, safe="")
            lines.append('<a href="%s">等待 #%s %s</a>' %
                         (escape(url), escape(key), escape(target["title"])))
    return "".join('<div class="waiting">%s</div>' % line for line in lines)


def task(row, info):
    meta = agentops_web.metadata_of(row)

    def person(side, fallback):
        for key in (side + "Role", side + "_role", side + "_actor", side + "Agent", side + "_agent", side):
            value = clean(meta.get(key) or row.get(key))
            if value:
                return value
        return clean(row.get(fallback)) or "未指定"

    title = clean(row.get("title")) or "未命名"
    alt = clean(meta.get("external_title"))
    if alt and alt != title:
        title += " · " + alt
    summary = (meta.get("brief") or row.get("brief") or meta.get("summary") or meta.get("external_summary")
               or row.get("summary") or row.get("description") or row.get("notes"))
    if isinstance(summary, dict):
        summary = " · ".join(clean(summary.get(k)) for k in ("summary", "instruction", "evidence", "next_action")
                             if summary.get(k)) or row.get("description")
    brief = "" if maintenance_text(summary) else " ".join(clean(summary).split())
    return dict(id=clean(row.get("id")), title=title,
                reason=block_reason(row, row.get("comments") or []) if info["status"] == "blocked" else "",
                brief=brief[:180] + ("…" if len(brief) > 180 else ""),
                **{k: clean(v) for k, v in info.items()},
                owner=person("owner", "owner"), worker=person("worker", "assignee"),
                created=stamp(row.get("created_at")), updated=stamp(row.get("updated_at")),
                labels=" ".join(clean(v) for v in row.get("labels") or []))


def card(item, lookup):
    project = item["project"]
    link = path(project) + "/tasks/" + quote(item["id"], safe="")
    badges = [item["roadmap"] if item["roadmap"] != "unset" else "路线未设置",
              item["priority"] if item["priority"] != "unset" else "优先级未设置"]
    if item["progress"]:
        badges.append("子任务完成 " + item["progress"])
    state = STATES.get(item["status"], item["status"])
    header = (
        '<article class="task"><div class="meta"><b>%s</b> · %s · %s</div>'
        '<h2><a href="%s">%s</a></h2><p>%s</p>'
    ) % tuple(map(escape, (state, item["id"], project_name(project) + " · " + " · ".join(badges),
                           link, item["title"], item["brief"] or "暂无摘要")))
    footer = '<div>负责 · %s　执行 · %s</div><div class="meta"><time>创建 %s</time> <time>更新 %s</time></div></article>'
    return header + waiting_lines(item, lookup) + footer % tuple(
        escape(item[k]) for k in ("owner", "worker", "created", "updated"))


def board(items, groups, current, query, titles, lookup, reason_lookup):
    status = query.get("status", [""])[0]
    phase = query.get("roadmap", [""])[0]
    priority = query.get("priority", [""])[0]
    term = clean(query.get("q", [""])[0])
    rows = items if current is None else groups[current]
    counts = Counter(t["status"] for t in rows)
    labels = dict(STATES)
    labels.update({s: s for s in counts if s not in STATES})
    heading = "全部工作" if current is None else project_name(current)
    body = ['<h1>%s · 未关 %d</h1>' % (escape(heading), len(rows) - counts['closed']), '<nav class="projects">']
    for key in [None] + sorted(groups, key=lambda k: (not k, k.lower())):
        group = items if key is None else groups[key]
        tally = Counter(t["status"] for t in group)
        name = "全部工作" if key is None else project_name(key)
        subtitle = titles.get(key)
        stats = "　".join(f"{STATES.get(s, s)} {tally[s]}" for s in [*STATES, *sorted(tally.keys() - STATES.keys())])
        body.append('<a href="%s" aria-current="%s"><strong>%s · 未关 %d</strong> / 历史总数 %d%s<small>%s</small></a>' %
                    (path(key), "page" if key == current else "false", escape(name), len(group) - tally["closed"], len(group),
                     " · " + escape(subtitle) if subtitle and subtitle != name else "", escape(stats)))
    body.append('</nav><form><input name="q" aria-label="搜索" placeholder="搜索任务、成员或标签" value="%s">'
                % escape(term))
    for name, title, selected, values in (
        ("status", "状态", status, {"": "未关闭", "all": "全部状态", **labels}),
        ("roadmap", "路线图", phase, {"": "全部路线", **{v: v for v in PHASES}, "unset": "路线未设置"}),
        ("priority", "优先级", priority, {"": "全部优先级", **{f"P{i}": f"P{i}" for i in range(5)}, "unset": "优先级未设置"}),
    ):
        body.append('<select name="%s" aria-label="%s">' % (name, title))
        for key, label in values.items():
            body.append('<option value="%s"%s>%s</option>' %
                        (escape(key), " selected" if key == selected else "", escape(label)))
        body.append("</select>")
    body.append('<button>筛选</button> <a href="%s">清除筛选</a> · <a href="/">全部项目</a></form>' % path(current))
    matches = [t for t in rows if (status == "all" or (t["status"] == status if status else t["status"] != "closed"))
               and (not phase or t["roadmap"] == phase) and (not priority or t["priority"] == priority)
               and term.casefold() in " ".join(t.values()).casefold()]
    if not phase:
        matches.sort(key=lambda t: (*PHASES, "unset").index(t["roadmap"]))
    try:
        page = max(1, min(int(query.get("page", ["1"])[0]), (len(matches) + PAGE - 1) // PAGE))
    except ValueError:
        page = 1
    start = (page - 1) * PAGE
    body.append('<p class="meta">匹配 %d 项 · 第 %d 页</p>' % (len(matches), page))
    for item in matches[start:start + PAGE]:
        if item["status"] == "blocked" and not item["reason"]:
            item["reason"] = reason_lookup(item["id"])
        body.append(card(item, lookup))
    for n, name in ((page - 1, "上一页"), (page + 1, "下一页")):
        if 0 < n and (n - 1) * PAGE < len(matches):
            body.append('<a href="?%s">%s</a> ' % (escape(urlencode(dict(q=term, status=status, roadmap=phase, priority=priority, page=n))), name))
    return response_html(200, heading, "".join(body))


def detail(item, comments, lookup):
    body = ['<a href="%s">返回项目</a>' % path(item["project"]), card(item, lookup), "<h2>讨论</h2>"]
    for row in comments:
        message = str(row.get("text") or "")
        if message.startswith(agentops_web.EXTERNAL_COMMENT_PREFIX):
            message = message[len(agentops_web.EXTERNAL_COMMENT_PREFIX):]
        body.append('<article class="comment"><b>%s · %s</b><p>%s</p></article>' %
                    (escape(clean(row.get("author")) or "未署名"), stamp(row.get("created_at")), escape(clean(message))))
    return response_html(200, item["title"], "".join(body) + ("" if comments else "<p>暂无讨论</p>"))


def not_found():
    return response_html(
        404,
        "Not found",
        "<h1>Not found</h1><p>The requested public resource does not exist.</p>",
    )


class ReadApplication:
    max_body_bytes = 1024

    def __init__(self, client=None, web_base_url=""):
        self.client = client or agentops_web.BdClient()
        self.web_base_url = web_base_url

    def handle(self, method, raw_path, headers, body):
        if method not in ("GET", "HEAD"):
            return response_html(
                405,
                "Method not allowed",
                "<h1>Method not allowed</h1><p>This surface is read-only.</p>",
                extra_headers={"Allow": "GET, HEAD"},
            )
        parsed = urlsplit(raw_path)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        query = parse_qs(parsed.query, keep_blank_values=True)
        try:
            issues = self.client.list_issues()
            groups, aliases, titles = {}, {}, {}
            items = []
            with_comments = set()
            for row, info in work_rows(issues):
                item = task(row, info)
                key = item["project"]
                if row.get("comment_count") and not row.get("comments") and item["status"] == "blocked":
                    with_comments.add(item["id"])
                items.append(item)
                groups.setdefault(key, []).append(item)
                meta = agentops_web.metadata_of(row)
                if meta.get("web_slug"):
                    aliases[clean(meta["web_slug"])] = key
                if meta.get("web_title"):
                    titles[key] = clean(meta["web_title"])
            lookup = {item["id"]: item for item in items}
            current = None
            if parts:
                if len(parts) < 2 or parts[0] != "p":
                    return not_found()
                name = parts[1]
                current = "" if name == "~" else project_key(name.replace("~~", "~"))
                if current not in groups:
                    current = aliases.get(name)
                if current not in groups:
                    return not_found()
                if len(parts) == 4 and parts[2] == "tasks":
                    for item in groups[current]:
                        if item["id"] == parts[3]:
                            comments = self.client.comments(item["id"])
                            if item["status"] == "blocked" and not item["reason"]:
                                item["reason"] = block_reason({}, comments)
                            return detail(item, comments, lookup)
                    return not_found()
                if len(parts) != 2 and parts[2:] != ["search"]:
                    return not_found()
            def reason_lookup(key):
                if key not in with_comments:
                    return ""
                try:
                    return block_reason({}, self.client.comments(key))
                except agentops_web.WebDataError:
                    return ""

            return board(items, groups, current, query, titles, lookup, reason_lookup)
        except agentops_web.WebDataError:
            return response_html(503, "看板暂不可用", "<h1>看板暂不可用</h1>")
