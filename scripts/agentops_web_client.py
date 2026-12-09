#!/usr/bin/env python3
"""Local collaborator client for the authenticated Agent Ops web API."""

import argparse
import getpass
import json
import os
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit, urlunsplit

import agentops_web_access


DEFAULT_PROFILE = os.path.expanduser(
    "~/.local/state/agent-ops/web-access-profile.json"
)


class ClientError(Exception):
    """Raised for a user-facing collaborator client error."""


def text(value):
    return str(value or "").strip()


def profile_path():
    configured = text(os.environ.get("AGENTOPS_WEB_PROFILE"))
    return os.path.abspath(os.path.expanduser(configured or DEFAULT_PROFILE))


def normalize_base_url(value):
    parsed = urlsplit(text(value))
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ClientError("base URL must be an absolute HTTP or HTTPS URL")
    if parsed.username or parsed.password:
        raise ClientError("base URL must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ClientError("base URL must not contain a query or fragment")
    path = parsed.path.rstrip("/")
    if not path.endswith("/api/v1"):
        path += "/api/v1"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def read_password(stdin=False):
    if stdin:
        return agentops_web_access.normalize_password(sys.stdin.buffer.read())
    return agentops_web_access.normalize_password(
        getpass.getpass("Work permission password: ")
    )


def api_request(profile, method, path, payload=None, headers=None):
    base = text(profile.get("api_base_url")).rstrip("/")
    if not base:
        raise ClientError("the local access profile has no API base URL")
    request_headers = {
        "Accept": "application/json",
        "Authorization": "Bearer %s" % profile.get("password", ""),
    }
    request_headers.update(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        base + path,
        data=data,
        headers=request_headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        body = exc.read()
        try:
            error = json.loads(body).get("error", {})
        except (ValueError, AttributeError):
            error = {}
        message = text(error.get("message")) or "request failed with HTTP %s" % exc.code
        raise ClientError(
            "%s (%s)" % (message, text(error.get("code")) or "http_error")
        ) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise ClientError("could not reach the Agent Ops API: %s" % exc) from exc
    try:
        value = json.loads(body) if body else {}
    except ValueError as exc:
        raise ClientError("the Agent Ops API returned invalid JSON") from exc
    if status >= 400:
        raise ClientError("the Agent Ops API rejected the request")
    return value


def write_profile(profile):
    path = profile_path()
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, mode=0o700, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".agentops-web-profile.",
            delete=False,
        ) as handle:
            temporary = handle.name
            json.dump(profile, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except OSError as exc:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise ClientError("could not write local access profile: %s" % exc) from exc


def load_profile():
    path = profile_path()
    if not os.path.isfile(path):
        raise ClientError("no local access profile; run ao web connect first")
    mode = stat.S_IMODE(os.stat(path).st_mode)
    if mode & 0o077:
        raise ClientError("local access profile permissions must not exceed 0600")
    try:
        with open(path, encoding="utf-8") as handle:
            profile = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ClientError("could not read local access profile: %s" % exc) from exc
    if not isinstance(profile, dict):
        raise ClientError("local access profile is invalid")
    return profile


def project_id(profile, requested=""):
    projects = list(profile.get("projects") or [])
    if requested:
        if requested not in projects:
            raise ClientError("project is not allowed by this access profile")
        return requested
    if len(projects) == 1:
        return projects[0]
    raise ClientError("use --project because this access profile has multiple projects")


def print_project_summary(projects):
    if not projects:
        print("No published projects.")
        return
    for project in projects:
        print(
            "%s  %s  %s"
            % (
                project.get("id", ""),
                project.get("title", ""),
                project.get("links", {}).get("web", ""),
            )
        )


def command_connect(args):
    password = read_password(stdin=args.stdin)
    api_base = normalize_base_url(args.base_url)
    temporary_profile = {
        "api_base_url": api_base,
        "password": password,
    }
    me = api_request(temporary_profile, "GET", "/me")
    projects = api_request(temporary_profile, "GET", "/projects").get("items", [])
    access = me.get("access") or {}
    profile = {
        "version": 1,
        "name": text(args.name) or text(access.get("name")),
        "api_base_url": api_base,
        "password": password,
        "access": access,
        "projects": list(access.get("projects") or []),
        "connected_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
    }
    write_profile(profile)
    if args.json:
        public = dict(profile)
        public.pop("password", None)
        public["projects_detail"] = projects
        print(json.dumps(public, indent=2, sort_keys=True))
        return
    print("Connected as %s." % profile["name"])
    print("Projects: %s" % ", ".join(profile["projects"]))
    print_project_summary(projects)
    print("Profile: %s" % profile_path())


def command_status(args):
    profile = load_profile()
    value = {
        "name": profile.get("name"),
        "api_base_url": profile.get("api_base_url"),
        "projects": profile.get("projects") or [],
        "access_id": (profile.get("access") or {}).get("access_id"),
        "connected_at": profile.get("connected_at"),
    }
    if args.json:
        print(json.dumps(value, indent=2, sort_keys=True))
        return
    print("Name: %s" % value["name"])
    print("API: %s" % value["api_base_url"])
    print("Projects: %s" % ", ".join(value["projects"]))


def command_board(args):
    profile = load_profile()
    project = project_id(profile, args.project)
    path = "/projects/%s/work?limit=%d" % (quote(project), args.limit)
    result = api_request(profile, "GET", path)
    rows = result.get("items") or []
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return
    if not rows:
        print("No public tasks.")
        return
    for row in rows:
        print(
            "%s  %-11s  %s  %s"
            % (
                row.get("id", ""),
                row.get("status", ""),
                row.get("title", ""),
                row.get("links", {}).get("web", ""),
            )
        )


def command_claim(args):
    profile = load_profile()
    project = project_id(profile, args.project)
    result = api_request(
        profile,
        "POST",
        "/projects/%s/tasks/%s/claim" % (quote(project), quote(args.task_id)),
    )
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return
    row = result.get("task") or {}
    print("Claimed %s: %s" % (row.get("id", args.task_id), row.get("title", "")))


def comment_text(args):
    if args.stdin:
        value = sys.stdin.buffer.read().decode("utf-8")
    else:
        value = args.text
    value = str(value or "").strip()
    if not value:
        raise ClientError("provide comment text with --text or --stdin")
    if len(value) > 8000:
        raise ClientError("comment text must not exceed 8000 characters")
    return value


def command_comment(args):
    profile = load_profile()
    project = project_id(profile, args.project)
    result = api_request(
        profile,
        "POST",
        "/projects/%s/tasks/%s/comments" % (quote(project), quote(args.task_id)),
        payload={"text": comment_text(args)},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return
    print("Comment added to %s." % args.task_id)


def build_parser():
    parser = argparse.ArgumentParser(prog="ao web")
    subparsers = parser.add_subparsers(dest="command", required=True)

    connect = subparsers.add_parser("connect")
    connect.add_argument("base_url")
    connect.add_argument("--name", required=True)
    connect.add_argument("--stdin", action="store_true")
    connect.add_argument("--json", action="store_true")
    connect.set_defaults(handler=command_connect)

    status = subparsers.add_parser("status")
    status.add_argument("--json", action="store_true")
    status.set_defaults(handler=command_status)

    board = subparsers.add_parser("board")
    board.add_argument("--project")
    board.add_argument("--limit", type=int, default=50)
    board.add_argument("--json", action="store_true")
    board.set_defaults(handler=command_board)

    claim = subparsers.add_parser("claim")
    claim.add_argument("task_id")
    claim.add_argument("--project")
    claim.add_argument("--json", action="store_true")
    claim.set_defaults(handler=command_claim)

    comment = subparsers.add_parser("comment")
    comment.add_argument("task_id")
    comment.add_argument("--project")
    comment.add_argument("--text")
    comment.add_argument("--stdin", action="store_true")
    comment.add_argument("--json", action="store_true")
    comment.set_defaults(handler=command_comment)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.handler(args)
    except (ClientError, agentops_web_access.AccessError) as exc:
        print("Agent Ops web: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
