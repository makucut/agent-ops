#!/usr/bin/env python3
"""Authenticated JSON application served on port 8788."""

import hashlib
import json
import os
import socket
from urllib.parse import parse_qs, quote, unquote, urlsplit

import agentops_route_vault as vault
import agentops_web
import agentops_web_access
import agentops_role_routes
from agentops_web_http import WebResponse


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ApiProblem(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def text(value):
    return str(value or "").strip()


def require_capability(access, capability, action, project="", task_id=""):
    if agentops_web_access.allows(access, capability):
        return
    agentops_web_access.audit(
        access.get("access_id"), action, "denied",
        "missing_scope:%s" % capability, project=project, task_id=task_id,
    )
    raise ApiProblem(
        403, "insufficient_scope",
        "The token lacks the %s capability." % capability,
    )


def json_response(status, value, headers=None):
    result_headers = {
        "Cache-Control": "no-store",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    }
    result_headers.update(headers or {})
    return WebResponse(
        status,
        json.dumps(value, indent=2, sort_keys=True).encode("utf-8") + b"\n",
        content_type="application/json; charset=utf-8",
        headers=result_headers,
    )


def error_response(status, code, message, headers=None):
    result_headers = dict(headers or {})
    if status == 401:
        result_headers["WWW-Authenticate"] = "Bearer"
    return json_response(
        status,
        {"error": {"code": code, "message": message}},
        headers=result_headers,
    )


def bearer_password(headers):
    authorization = text(headers.get("Authorization"))
    if not authorization.startswith("Bearer "):
        raise ApiProblem(401, "unauthorized", "A Bearer work password is required.")
    password = authorization[len("Bearer ") :]
    if not password:
        raise ApiProblem(401, "unauthorized", "A Bearer work password is required.")
    return password


def actions_for(project, issue, access):
    row = []
    if agentops_web_access.allows(access, "claim") and agentops_web.task_claimable(
        project, issue, access_id=access["access_id"]
    ):
        row.append(
            {
                "name": "claim",
                "method": "POST",
                "href": "/api/v1/projects/%s/tasks/%s/claim"
                % (quote(project["project"]), quote(text(issue.get("id")))),
            }
        )
    if agentops_web_access.allows(access, "comment"):
        row.append(
            {
                "name": "comment",
                "method": "POST",
                "href": "/api/v1/projects/%s/tasks/%s/comments"
                % (quote(project["project"]), quote(text(issue.get("id")))),
            }
        )
    if agentops_web_access.allows(access, "notify"):
        row.append(
            {
                "name": "notify_coordinator",
                "method": "POST",
                "href": "/api/v1/projects/%s/tasks/%s/notify"
                % (quote(project["project"]), quote(text(issue.get("id")))),
            }
        )
    return row


class WriteApplication:
    max_body_bytes = 64 * 1024

    def __init__(self, client=None, public_web_url="", public_api_url=""):
        self.client = client or agentops_web.BdClient()
        self.public_web_url = public_web_url
        self.public_api_url = public_api_url
        self.machine = socket.gethostname()

    def request_too_large(self):
        return error_response(413, "request_too_large", "The request body is too large.")

    def handle(self, method, raw_path, headers, body):
        try:
            access = agentops_web_access.authenticate(bearer_password(headers))
            if access is None:
                raise ApiProblem(
                    401, "unauthorized", "The Bearer work password is not valid."
                )
            parsed = urlsplit(raw_path)
            parts = [unquote(part) for part in parsed.path.split("/") if part]
            query = parse_qs(parsed.query, keep_blank_values=True)
            return self._route(method, parts, query, headers, body, access)
        except ApiProblem as problem:
            return error_response(problem.status, problem.code, problem.message)
        except (agentops_web.WebDataError, agentops_web_access.AccessError, vault.VaultError):
            return error_response(
                503,
                "authority_unavailable",
                "The authority could not complete the request.",
            )

    def _route(self, method, parts, query, headers, body, access):
        if len(parts) < 2 or parts[:2] != ["api", "v1"]:
            raise ApiProblem(404, "not_found", "The requested resource does not exist.")
        route = parts[2:]
        if not route:
            if method not in ("GET", "HEAD"):
                raise ApiProblem(405, "method_not_allowed", "Method not allowed.")
            return json_response(
                200,
                {
                    "service": "agent-ops-web-api",
                    "version": "v1",
                    "openapi": "/api/v1/openapi.json",
                },
            )
        if route == ["health"]:
            self._require_method(method, "GET")
            require_capability(access, "read", "health")
            return json_response(
                200,
                {
                    "status": "ok",
                    "projects": list(access["projects"]),
                },
            )
        if route == ["me"]:
            self._require_method(method, "GET")
            require_capability(access, "read", "me")
            return json_response(200, {"access": access})
        if route == ["openapi.json"]:
            self._require_method(method, "GET")
            require_capability(access, "read", "openapi")
            return json_response(200, self.openapi())
        if route == ["projects"]:
            self._require_method(method, "GET")
            require_capability(access, "read", "projects")
            return self.projects_response(access)
        if len(route) >= 2 and route[0] == "projects":
            return self.project_route(
                method, route[1:], query, headers, body, access
            )
        raise ApiProblem(404, "not_found", "The requested resource does not exist.")

    def _require_method(self, method, expected):
        if method != expected:
            raise ApiProblem(405, "method_not_allowed", "Method not allowed.")

    def _published_project(self, access, key):
        projects = agentops_web.load_projects(self.client)
        project = agentops_web.find_project(projects, key)
        if project is None or project["project"] not in access["projects"]:
            agentops_web_access.audit(
                access.get("access_id"), "project_read", "denied",
                "project_not_allowed", project=key,
            )
            raise ApiProblem(
                404, "not_found", "The requested resource does not exist."
            )
        return project

    def _task_context(self, access, project_key, task_id):
        project = self._published_project(access, project_key)
        issues = self.client.list_issues()
        issue = agentops_web.find_public_task(issues, project, task_id)
        if issue is None:
            raise ApiProblem(
                404, "not_found", "The requested resource does not exist."
            )
        return project, issue, issues

    def projects_response(self, access):
        projects = agentops_web.load_projects(self.client)
        values = [
            agentops_web.public_project(
                project, self.public_web_url, self.public_api_url
            )
            for project in projects
            if project["project"] in access["projects"]
        ]
        return json_response(200, {"items": values})

    def project_route(self, method, route, query, headers, body, access):
        if not route:
            raise ApiProblem(404, "not_found", "The requested resource does not exist.")
        project_key = route[0]
        require_capability(access, "read", "project_read", project=project_key)
        if len(route) == 1:
            self._require_method(method, "GET")
            project = self._published_project(access, project_key)
            return json_response(
                200,
                {
                    "project": agentops_web.public_project(
                        project, self.public_web_url, self.public_api_url
                    )
                },
            )
        if route[1] in ("work", "activity"):
            self._require_method(method, "GET")
            return self.work_response(access, project_key, query, route[1])
        if len(route) >= 4 and route[1] == "tasks":
            task_id = route[2]
            action = route[3]
            if len(route) == 3:
                self._require_method(method, "GET")
                return self.task_response(access, project_key, task_id, headers)
            if len(route) != 4:
                raise ApiProblem(
                    404, "not_found", "The requested resource does not exist."
                )
            if action == "claim":
                self._require_method(method, "POST")
                require_capability(
                    access, "claim", "claim", project=project_key, task_id=task_id
                )
                return self.claim_response(access, project_key, task_id)
            if action == "comments":
                self._require_method(method, "POST")
                require_capability(
                    access, "comment", "comment", project=project_key, task_id=task_id
                )
                return self.comment_response(
                    access, project_key, task_id, headers, body
                )
            if action == "notify":
                self._require_method(method, "POST")
                require_capability(
                    access, "notify", "notify_coordinator", project=project_key,
                    task_id=task_id,
                )
                return self.notify_coordinator_response(
                    access, project_key, task_id, headers, body
                )
        if len(route) == 3 and route[1] == "tasks":
            self._require_method(method, "GET")
            return self.task_response(access, project_key, route[2], headers)
        raise ApiProblem(404, "not_found", "The requested resource does not exist.")

    def work_response(self, access, project_key, query, kind):
        project = self._published_project(access, project_key)
        issues = self.client.list_issues()
        rows = [
            agentops_web.public_task(
                project,
                issue,
                self.public_web_url,
                access_id=access["access_id"],
                api_base_url=self.public_api_url,
            )
            for issue in agentops_web.project_tasks(issues, project)
        ]
        if kind == "activity":
            since = text(query.get("since", [""])[0])
            if since:
                rows = [row for row in rows if row["updated_at"] > since]
        else:
            view = text(query.get("view", [""])[0])
            if view == "assigned":
                actor = "web-access:%s" % access["access_id"]
                assigned_ids = {
                    text(issue.get("id"))
                    for issue in issues
                    if text(issue.get("assignee")) == actor
                }
                rows = [row for row in rows if row["id"] in assigned_ids]
            rows = agentops_web.filter_public_tasks(
                rows,
                query=query.get("q", [""])[0],
                status=query.get("status", [""])[0],
            )
        limit = query.get("limit", ["50"])[0]
        offset = query.get("offset", ["0"])[0]
        try:
            page = agentops_web.page_rows(rows, limit=limit, offset=offset)
        except agentops_web.WebDataError as exc:
            raise ApiProblem(422, "invalid_request", str(exc)) from exc
        cursor = page["items"][0]["updated_at"] if page["items"] else None
        return json_response(
            200,
            {
                "items": page["items"],
                "next_offset": page["next_offset"],
                "cursor": cursor,
            },
        )

    def task_response(self, access, project_key, task_id, headers):
        project, issue, _ = self._task_context(access, project_key, task_id)
        comments = self.client.comments(task_id)
        public = agentops_web.public_task(
            project,
            issue,
            self.public_web_url,
            comments=comments,
            access_id=access["access_id"],
            api_base_url=self.public_api_url,
        )
        etag = public["etag"]
        if text(headers.get("If-None-Match")) == etag:
            return WebResponse(304, b"", headers={"ETag": etag})
        return json_response(
            200,
            {
                "task": public,
                "actions": actions_for(project, issue, access),
            },
            headers={"ETag": etag},
        )

    def claim_response(self, access, project_key, task_id):
        project, issue, issues = self._task_context(access, project_key, task_id)
        actor = "web-access:%s" % access["access_id"]
        assignee = text(issue.get("assignee"))
        if assignee == actor and text(issue.get("status")) == "in_progress":
            public = agentops_web.public_task(
                project,
                issue,
                self.public_web_url,
                access_id=access["access_id"],
                api_base_url=self.public_api_url,
            )
            return json_response(200, {"task": public, "claimed": True})
        if not agentops_web.task_claimable(
            project, issue, access_id=access["access_id"]
        ):
            raise ApiProblem(
                409,
                "claim_unavailable",
                "This task cannot be claimed by the current work password.",
            )
        worker = "external-access/%s@%s" % (access["name"], self.machine)
        started_at = vault.now_utc()
        process = self.client.run(
            [
                "update",
                task_id,
                "--claim",
                "--set-metadata",
                "worker=%s" % worker,
                "--set-metadata",
                "worker_client=external",
                "--set-metadata",
                "worker_machine=%s" % self.machine,
                "--set-metadata",
                "worker_actor=%s" % actor,
                "--set-metadata",
                "work_started_at=%s" % started_at,
                "--set-metadata",
                "last_heartbeat_at=%s" % started_at,
                "--set-metadata",
                "web_access_id=%s" % access["access_id"],
            ],
            actor=actor,
        )
        if process.returncode != 0:
            raise ApiProblem(
                409,
                "claim_unavailable",
                "Another actor claimed the task or it is no longer claimable.",
            )
        updated = self.client.show_issue(task_id)
        public = agentops_web.public_task(
            project,
            updated,
            self.public_web_url,
            access_id=access["access_id"],
            api_base_url=self.public_api_url,
        )
        return json_response(200, {"task": public, "claimed": True})

    def comment_response(self, access, project_key, task_id, headers, body):
        project, issue, _ = self._task_context(access, project_key, task_id)
        idempotency_key = text(headers.get("Idempotency-Key"))
        if not idempotency_key or len(idempotency_key) > 200:
            raise ApiProblem(
                422, "invalid_request", "A valid Idempotency-Key header is required."
            )
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError) as exc:
            raise ApiProblem(422, "invalid_request", "The request body must be JSON.") from exc
        if not isinstance(payload, dict):
            raise ApiProblem(422, "invalid_request", "The request body must be an object.")
        comment_text = str(payload.get("text") or "").strip()
        if not comment_text or len(comment_text) > 8000:
            raise ApiProblem(
                422,
                "invalid_request",
                "Comment text must contain 1 to 8000 characters.",
            )
        actor = "web-access:%s" % access["access_id"]
        cache_digest = hashlib.sha256(
            json.dumps(
                [access["access_id"], project["project"], task_id, idempotency_key],
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

        def store(value):
            existing = value["web_idempotency"].get(cache_digest)
            if isinstance(existing, dict):
                return existing
            process = self.client.run(
                ["comment", task_id, "--stdin"],
                input_text=comment_text + "\n",
                actor=actor,
            )
            if process.returncode != 0:
                raise ApiProblem(
                    409,
                    "comment_unavailable",
                    "The comment could not be added to this task.",
                )
            result = {
                "comment": {
                    "id": "ext_" + cache_digest[:20],
                    "author": "external collaborator",
                    "text": comment_text,
                    "created_at": vault.now_utc(),
                },
                "task": agentops_web.public_task(
                    project,
                    issue,
                    self.public_web_url,
                    access_id=access["access_id"],
                    api_base_url=self.public_api_url,
                ),
                "idempotency_key": idempotency_key,
            }
            value["web_idempotency"][cache_digest] = result
            return result

        result = vault.mutate_state(store)
        return json_response(201, result)

    def notify_coordinator_response(self, access, project_key, task_id, headers, body):
        project, issue, _ = self._task_context(access, project_key, task_id)
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError) as exc:
            raise ApiProblem(422, "invalid_request", "The request body must be JSON.") from exc
        if not isinstance(payload, dict):
            raise ApiProblem(422, "invalid_request", "The request body must be an object.")
        requested_task = text(payload.get("task_id"))
        target_role = text(payload.get("target_role"))
        message = text(payload.get("text"))
        if requested_task != task_id or target_role != "coordinator" or message != task_id:
            raise ApiProblem(
                422,
                "invalid_request",
                "task_id, target_role=coordinator, and text=task_id are required.",
            )
        actor = "web-access:%s" % access["access_id"]
        comment = (
            "role-route from=%s to=coordinator status=comment_written\n%s\n"
            % (actor, task_id)
        )
        written = self.client.run(
            ["comment", task_id, "--stdin"], input_text=comment, actor=actor
        )
        if written.returncode != 0:
            raise ApiProblem(
                409, "notify_unavailable", "The coordinator notification could not be recorded."
            )
        result = {
            "task": task_id,
            "to_role": "coordinator",
            "comment_written": True,
            "route_resolved": False,
            "session_available": False,
            "adapter_status": "undelivered",
            "target_session_receipt": "unverified",
            "states": ["comment_written"],
        }
        try:
            route = agentops_role_routes.vault.get_role_route("coordinator")
        except agentops_role_routes.vault.VaultError:
            route = None
        if route:
            result["route_resolved"] = True
            result["session_available"] = bool(route.get("session"))
            result["states"].append("route_resolved")
            delivery = agentops_role_routes.deliver_route(route, task_id)
            result["adapter_status"] = delivery.get("status", "undelivered")
            result["states"].append(result["adapter_status"])
            result["route_fingerprint"] = agentops_role_routes.vault.fingerprint(
                route.get("route_id", "")
            )
            if delivery.get("command"):
                result["adapter"] = delivery["command"][0]
            if delivery.get("returncode") is not None:
                result["adapter_rc"] = delivery["returncode"]
        return json_response(202, result)

    def openapi(self):
        security = {"bearerAuth": []}
        responses = {
            "200": {"description": "Successful response"},
            "401": {"description": "Missing or invalid work password"},
        }
        return {
            "openapi": "3.1.0",
            "info": {
                "title": "Agent Ops external collaborator API",
                "version": "1.0.0",
            },
            "components": {
                "securitySchemes": {
                    "bearerAuth": {
                        "type": "http",
                        "scheme": "bearer",
                    }
                }
            },
            "security": [security],
            "paths": {
                "/api/v1/me": {"get": {"security": [security], "responses": responses}},
                "/api/v1/projects": {
                    "get": {"security": [security], "responses": responses}
                },
                "/api/v1/projects/{project}/work": {
                    "get": {"security": [security], "responses": responses}
                },
                "/api/v1/projects/{project}/tasks/{task_id}": {
                    "get": {
                        "description": (
                            "Read the task and all comments on the visible task."
                        ),
                        "security": [security],
                        "responses": responses,
                    }
                },
                "/api/v1/projects/{project}/tasks/{task_id}/claim": {
                    "post": {"security": [security], "responses": responses}
                },
                "/api/v1/projects/{project}/tasks/{task_id}/comments": {
                    "post": {
                        "description": (
                            "Add a public comment to the visible task."
                        ),
                        "security": [security],
                        "responses": responses,
                    }
                },
            },
                "/api/v1/projects/{project}/tasks/{task_id}/notify": {
                    "post": {
                        "description": "Record and activate one coordinator notification.",
                        "security": [security],
                        "requestBody": {
                            "required": True,
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["task_id", "target_role", "text"],
                                        "properties": {
                                            "task_id": {"type": "string"},
                                            "target_role": {"type": "string", "enum": ["coordinator"]},
                                            "text": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        },
                        "responses": responses,
                    }
                },
        }
