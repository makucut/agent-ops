#!/usr/bin/env python3
"""Read-only HTML application served on port 8787."""

import html
import os
from urllib.parse import parse_qs, quote, unquote, urlsplit

import agentops_web
from agentops_web_http import WebResponse


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STYLE = """
:root { color-scheme: light dark; font-family: ui-sans-serif, system-ui, sans-serif; }
body { max-width: 72rem; margin: 0 auto; padding: 2rem; line-height: 1.55; }
header { border-bottom: 1px solid #8884; margin-bottom: 2rem; }
nav a, .task a { margin-right: 1rem; }
.task, .project, .comment { border: 1px solid #8884; border-radius: .6rem; padding: 1rem; margin: 1rem 0; }
.meta { color: #777; font-size: .9rem; }
.label { display: inline-block; border: 1px solid #8886; border-radius: 99rem; padding: .1rem .5rem; margin: .1rem; }
input, select { padding: .45rem; margin-right: .5rem; }
code { overflow-wrap: anywhere; }
""".strip()


def escape(value):
    return html.escape(str(value or ""), quote=True)


def layout(title, body):
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s · Agent Ops</title>
<style>%s</style>
</head>
<body>
<header><nav><a href="/">Agent Ops task board</a></nav></header>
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


def labels_html(labels):
    return "".join(
        '<span class="label">%s</span>' % escape(label) for label in labels or []
    )


def project_picker(projects):
    if not projects:
        content = "<p>No projects have been published.</p>"
    else:
        content = "".join(
            (
                '<article class="project"><h2><a href="/p/%s">%s</a></h2>'
                '<p>%s</p><p class="meta">Project: <code>%s</code></p></article>'
            )
            % (
                escape(project["slug"]),
                escape(project["title"]),
                escape(project["summary"]),
                escape(project["project"]),
            )
            for project in projects
        )
    return response_html(
        200,
        "Projects",
        "<h1>Published projects</h1>%s" % content,
    )


def task_cards(tasks):
    if not tasks:
        return "<p>No matching public tasks.</p>"
    cards = []
    for task in tasks:
        cards.append(
            (
                '<article class="task"><h2><a href="%s">%s</a></h2>'
                '<p>%s</p><p class="meta">%s · %s · updated %s</p>'
                "<p>%s</p></article>"
            )
            % (
                escape(urlsplit(task["links"]["web"]).path),
                escape(task["title"]),
                escape(task["external_summary"]),
                escape(task["kind"]),
                escape(task["status"]),
                escape(task["updated_at"]),
                labels_html(task["labels"]),
            )
        )
    return "".join(cards)


def project_page(project, issues, query="", status=""):
    tasks = [
        agentops_web.public_task(project, issue)
        for issue in agentops_web.project_tasks(issues, project)
    ]
    tasks = agentops_web.filter_public_tasks(tasks, query=query, status=status)
    search = (
        "<form action=\"/p/%s/search\" method=\"get\">"
        '<input name="q" value="%s" placeholder="Title or summary">'
        '<select name="status"><option value="">Any status</option>%s</select>'
        "<button type=\"submit\">Search</button></form>"
    ) % (
        escape(project["slug"]),
        escape(query),
        "".join(
            '<option value="%s"%s>%s</option>'
            % (
                escape(value),
                " selected" if status == value else "",
                escape(value),
            )
            for value in ("open", "in_progress", "blocked", "closed")
        ),
    )
    return response_html(
        200,
        project["title"],
        "<h1>%s</h1><p>%s</p>%s%s"
        % (
            escape(project["title"]),
            escape(project["summary"]),
            search,
            task_cards(tasks),
        ),
    )


def task_page(project, issue, comments):
    public = agentops_web.public_task(
        project,
        issue,
        comments=comments,
    )
    comment_html = "".join(
        '<article class="comment"><p>%s</p><p class="meta">%s · %s</p></article>'
        % (
            escape(comment["text"]).replace("\n", "<br>"),
            escape(comment["author"]),
            escape(comment["created_at"]),
        )
        for comment in public["comments"]
    )
    if not comment_html:
        comment_html = "<p>No external comments.</p>"
    return response_html(
        200,
        public["title"],
        (
            '<p><a href="/p/%s">Back to project</a></p>'
            "<h1>%s</h1><p>%s</p>"
            '<p class="meta">%s · %s · updated %s</p><p>%s</p>'
            "<h2>External comments</h2>%s"
        )
        % (
            escape(project["slug"]),
            escape(public["title"]),
            escape(public["external_summary"]),
            escape(public["kind"]),
            escape(public["status"]),
            escape(public["updated_at"]),
            labels_html(public["labels"]),
            comment_html,
        ),
    )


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
            projects = agentops_web.project_records(issues)
        except agentops_web.WebDataError:
            return response_html(
                503,
                "Task board unavailable",
                "<h1>Task board unavailable</h1>",
            )
        if not parts:
            return project_picker(projects)
        if len(parts) < 2 or parts[0] != "p":
            return not_found()
        project = agentops_web.find_project(projects, parts[1])
        if project is None:
            return not_found()
        if len(parts) == 2:
            return project_page(project, issues)
        if len(parts) == 3 and parts[2] == "search":
            return project_page(
                project,
                issues,
                query=query.get("q", [""])[0],
                status=query.get("status", [""])[0],
            )
        if len(parts) == 4 and parts[2] == "tasks":
            issue = agentops_web.find_public_task(issues, project, parts[3])
            if issue is None:
                return not_found()
            try:
                comments = self.client.comments(parts[3])
            except agentops_web.WebDataError:
                return response_html(
                    503,
                    "Task board unavailable",
                    "<h1>Task board unavailable</h1>",
                )
            return task_page(project, issue, comments)
        return not_found()
