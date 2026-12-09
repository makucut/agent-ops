#!/usr/bin/env python3
"""Build a strict public read model from authority task records."""

import hashlib
import json
import os
import re
import subprocess
from urllib.parse import quote


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
EXTERNAL_COMMENT_PREFIX = "[agent-ops external comment v1]\n"
PROJECT_SLUG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class WebDataError(Exception):
    """Raised when authority task data cannot be read."""


def text(value):
    return str(value or "").strip()


def metadata_of(issue):
    metadata = issue.get("metadata") or {}
    if isinstance(metadata, dict):
        return metadata
    if isinstance(metadata, str):
        try:
            value = json.loads(metadata)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}
    return {}


def bool_value(value):
    if isinstance(value, bool):
        return value
    return text(value).lower() in ("1", "true", "yes", "on")


def issue_kind(issue):
    metadata = metadata_of(issue)
    kind = text(metadata.get("kind")).lower()
    if kind:
        return kind
    if text(issue.get("parent")):
        return "subtask"
    return "task"


def issue_parent(issue):
    metadata = metadata_of(issue)
    return text(issue.get("parent")) or text(metadata.get("parent"))


def project_slug(record):
    metadata = metadata_of(record["issue"])
    candidate = text(metadata.get("web_slug")) or record["project"]
    if not PROJECT_SLUG_RE.fullmatch(candidate):
        return record["project"]
    return candidate


class BdClient:
    """Read authority state through the existing bd command boundary."""

    def __init__(self, command=None, cwd=None, env=None):
        self.command = command or os.environ.get("AGENTOPS_BD_BIN", "bd")
        self.cwd = cwd or ROOT
        self.env = dict(os.environ if env is None else env)

    def run(self, args, input_text=None, actor=None, timeout=15):
        command = [self.command]
        if actor:
            command.extend(["--actor", text(actor)])
        command.extend(args)
        try:
            return subprocess.run(
                command,
                cwd=self.cwd,
                env=self.env,
                input=input_text,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise WebDataError("cannot run bd: %s" % exc) from exc

    def run_json(self, args, actor=None):
        process = self.run(args, actor=actor)
        if process.returncode != 0:
            message = (process.stderr or process.stdout or "bd command failed").strip()
            raise WebDataError(message[:500])
        try:
            return json.loads(process.stdout)
        except json.JSONDecodeError as exc:
            raise WebDataError("bd returned invalid JSON") from exc

    def list_issues(self):
        value = self.run_json(["list", "--all", "--flat", "--json", "--limit", "0"])
        if not isinstance(value, list):
            raise WebDataError("bd list returned no issue list")
        return [issue for issue in value if isinstance(issue, dict)]

    def show_issue(self, issue_id):
        value = self.run_json(["show", text(issue_id), "--json"])
        if isinstance(value, list):
            value = value[0] if value else None
        if not isinstance(value, dict):
            raise WebDataError("task not found")
        return value

    def comments(self, issue_id):
        value = self.run_json(["comments", text(issue_id), "--json"])
        if not isinstance(value, list):
            raise WebDataError("bd comments returned no comment list")
        return [row for row in value if isinstance(row, dict)]


def project_records(issues):
    records = []
    for issue in issues:
        metadata = metadata_of(issue)
        if text(metadata.get("kind")).lower() != "main":
            continue
        if text(metadata.get("owner")) != "human":
            continue
        if text(metadata.get("web_access")).lower() != "readonly":
            continue
        if text(issue.get("status")).lower() == "closed":
            continue
        project = text(metadata.get("project"))
        if not PROJECT_SLUG_RE.fullmatch(project):
            continue
        records.append(
            {
                "project": project,
                "slug": "",
                "title": text(metadata.get("web_title")) or text(issue.get("title")),
                "summary": text(metadata.get("web_summary")),
                "main_id": text(issue.get("id")),
                "issue": issue,
            }
        )
    slugs = {}
    for record in records:
        record["slug"] = project_slug(record)
        if record["slug"] in slugs:
            raise WebDataError("published project slug is not unique")
        slugs[record["slug"]] = record["project"]
    return sorted(records, key=lambda item: (item["title"].lower(), item["project"]))


def load_projects(client=None):
    client = client or BdClient()
    return project_records(client.list_issues())


def find_project(projects, key):
    key = text(key)
    for project in projects:
        if key in (project["project"], project["slug"]):
            return project
    return None


def project_tasks(issues, project):
    tasks = []
    for issue in issues:
        metadata = metadata_of(issue)
        if text(metadata.get("project")) != project["project"]:
            continue
        if issue_kind(issue) == "private":
            continue
        visibility = metadata.get("external_visible")
        if visibility not in (None, "") and not bool_value(visibility):
            continue
        tasks.append(issue)
    tasks.sort(
        key=lambda issue: (
            text(issue.get("updated_at")),
            text(issue.get("created_at")),
            text(issue.get("id")),
        ),
        reverse=True,
    )
    return tasks


def task_claimable(project, issue, access_id=""):
    metadata = metadata_of(issue)
    claimability = metadata.get("external_claimable")
    if claimability not in (None, "") and not bool_value(claimability):
        return False
    if issue_kind(issue) != "subtask":
        return False
    if issue_parent(issue) != project["main_id"]:
        return False
    if text(issue.get("status")).lower() not in ("open", "in_progress"):
        return False
    assignee = text(issue.get("assignee"))
    if not assignee:
        return text(issue.get("status")).lower() == "open"
    return bool(access_id) and assignee == "web-access:%s" % access_id


def external_comments(rows):
    comments = []
    for row in rows:
        author = text(row.get("author"))
        body = str(row.get("text") or "")
        if body.startswith(EXTERNAL_COMMENT_PREFIX):
            body = body[len(EXTERNAL_COMMENT_PREFIX) :]
        display_author = (
            "external collaborator"
            if author.startswith("web-access:")
            else "project participant"
        )
        comments.append(
            {
                "id": text(row.get("id")),
                "author": display_author,
                "text": body.rstrip(),
                "created_at": text(row.get("created_at")),
            }
        )
    return comments


def task_etag(public_row):
    stable = {
        "id": public_row.get("id"),
        "title": public_row.get("title"),
        "status": public_row.get("status"),
        "summary": public_row.get("external_summary"),
        "updated_at": public_row.get("updated_at"),
    }
    digest = hashlib.sha256(
        json.dumps(stable, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]
    return '"%s"' % digest


def public_api_url(base_url, path):
    base = text(base_url).rstrip("/")
    if not base:
        return "/api/v1" + path
    if base.endswith("/api/v1"):
        return base + path
    return base + "/api/v1" + path


def public_task(
    project,
    issue,
    web_base_url="",
    comments=None,
    access_id="",
    api_base_url="",
):
    metadata = metadata_of(issue)
    issue_id = text(issue.get("id"))
    kind = issue_kind(issue)
    summary = text(metadata.get("external_summary"))
    title = text(metadata.get("external_title")) or text(issue.get("title"))
    owner = text(metadata.get("owner"))
    if text(metadata.get("owner")).lower() == "human":
        owner = "human"
    slug = project["slug"]
    web_base = text(web_base_url).rstrip("/")
    web_path = "/p/%s/tasks/%s" % (quote(slug), quote(issue_id))
    row = {
        "id": issue_id,
        "title": title,
        "status": text(issue.get("status")),
        "kind": kind,
        "project": project["project"],
        "external_summary": summary,
        "owner": owner or "legacy",
        "labels": list(issue.get("labels") or []),
        "created_at": text(issue.get("created_at")),
        "updated_at": text(issue.get("updated_at")),
        "claimable": task_claimable(project, issue, access_id=access_id),
        "links": {
            "web": web_base + web_path if web_base else web_path,
            "self": public_api_url(
                api_base_url,
                "/projects/%s/tasks/%s"
                % (quote(project["project"]), quote(issue_id)),
            ),
        },
    }
    if comments is not None:
        row["comments"] = external_comments(comments)
    row["etag"] = task_etag(row)
    return row


def public_project(project, web_base_url="", api_base_url=""):
    base = text(web_base_url).rstrip("/")
    path = "/p/%s" % quote(project["slug"])
    return {
        "id": project["project"],
        "slug": project["slug"],
        "title": project["title"],
        "summary": project["summary"],
        "links": {
            "web": base + path if base else path,
            "self": public_api_url(
                api_base_url, "/projects/%s" % quote(project["project"])
            ),
        },
    }


def find_public_task(issues, project, task_id):
    for issue in project_tasks(issues, project):
        if text(issue.get("id")) == text(task_id):
            return issue
    return None


def filter_public_tasks(tasks, query="", status=""):
    query = text(query).casefold()
    statuses = {
        value.strip().lower()
        for value in text(status).split(",")
        if value.strip()
    }
    selected = []
    for task in tasks:
        if statuses and text(task.get("status")).lower() not in statuses:
            continue
        haystack = "%s\n%s" % (
            text(task.get("title")),
            text(task.get("external_summary")),
        )
        if query and query not in haystack.casefold():
            continue
        selected.append(task)
    return selected


def page_rows(rows, limit=50, offset=0):
    try:
        limit = int(limit)
        offset = int(offset)
    except (TypeError, ValueError) as exc:
        raise WebDataError("limit and offset must be integers") from exc
    if limit < 1 or limit > 200:
        raise WebDataError("limit must be between 1 and 200")
    if offset < 0:
        raise WebDataError("offset must not be negative")
    return {
        "items": rows[offset : offset + limit],
        "next_offset": offset + limit if offset + limit < len(rows) else None,
    }
