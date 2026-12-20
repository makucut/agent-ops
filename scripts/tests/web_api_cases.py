#!/usr/bin/env python3
"""HTTP acceptance tests for authenticated JSON reads."""

import json
import os
import sys
import unittest
from urllib.parse import quote
from unittest import mock

from web_fixtures import ApiTestCase
import agentops_web_access
import agentops_role_routes


class WebApiCases(ApiTestCase):
    def test_notify_scope_records_comment_and_reports_layered_delivery(self):
        password = "notify password"
        self.register_access("notify-client", password, ["read", "notify"])
        headers = {
            "Authorization": "Bearer %s" % password,
            "Idempotency-Key": "notify-once",
        }
        with mock.patch.object(
            agentops_role_routes.vault, "get_role_route", return_value=None
        ):
            status, _, body = self.request(
                "POST",
                "/api/v1/projects/demo/tasks/ao-main.1/notify",
                headers=headers,
                body={
                    "task_id": "ao-main.1",
                    "target_role": "coordinator",
                    "text": "ao-main.1",
                },
            )
        result = json.loads(body)
        self.assertEqual(status, 202)
        self.assertEqual(result["states"], ["comment_written"])
        self.assertTrue(result["comment_written"])
        self.assertFalse(result["route_resolved"])
        self.assertFalse(result["session_available"])
        self.assertEqual(result["adapter_status"], "undelivered")
        self.assertEqual(result["target_session_receipt"], "unverified")

    def test_notify_requires_task_send_shape(self):
        password = "notify shape password"
        self.register_access("notify-shape", password, ["read", "notify"])
        status, _, body = self.request(
            "POST",
            "/api/v1/projects/demo/tasks/ao-main.1/notify",
            headers={"Authorization": "Bearer %s" % password},
            body={"task_id": "ao-main.1", "target_role": "worker", "text": "wake"},
        )
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(body)["error"]["code"], "invalid_request")

    def test_missing_capability_denies_write_and_records_audit(self):
        password = "read-only password"
        self.register_access("read-only", password, ["read"])
        headers = {"Authorization": "Bearer %s" % password}
        status, _, body = self.request(
            "POST",
            "/api/v1/projects/demo/tasks/ao-main.1/comments",
            headers={**headers, "Idempotency-Key": "read-denied"},
            body={"text": "must be denied"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body)["error"]["code"], "insufficient_scope")
        with open(os.environ["AGENTOPS_ROUTE_VAULT"], encoding="utf-8") as handle:
            audit = json.load(handle)["web_audit"]
        self.assertEqual(audit[-1]["reason"], "missing_scope:comment")

    def test_comment_scope_cannot_claim_and_actions_are_filtered(self):
        password = "comment-only password"
        self.register_access("comment-only", password, ["read", "comment"])
        headers = {"Authorization": "Bearer %s" % password}
        status, _, _ = self.request(
            "POST", "/api/v1/projects/demo/tasks/ao-main.1/claim", headers=headers
        )
        self.assertEqual(status, 403)
        status, _, body = self.request(
            "GET", "/api/v1/projects/demo/tasks/ao-main.1", headers=headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            [action["name"] for action in json.loads(body)["actions"]], ["comment"]
        )

    def test_capability_registration_rejects_unknown_scope(self):
        with self.assertRaises(agentops_web_access.AccessError):
            self.register_access("bad", "bad scope password", ["publish"])

    def test_missing_cookie_and_query_credentials_fail_closed(self):
        for headers, path in (
            ({}, "/api/v1/me"),
            ({"Cookie": "work_password=%s" % self.password}, "/api/v1/me"),
            ({}, "/api/v1/me?password=%s" % quote(self.password)),
        ):
            status, response_headers, body = self.request("GET", path, headers=headers)
            self.assertEqual(status, 401)
            self.assertTrue(response_headers["Content-Type"].startswith("application/json"))
            self.assertEqual(json.loads(body)["error"]["code"], "unauthorized")
            self.assertEqual(response_headers["WWW-Authenticate"], "Bearer")

    def test_authenticated_me_projects_and_task_read(self):
        status, _, body = self.request("GET", "/api/v1/me", headers=self.auth_headers())
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["access"]["access_id"], self.access["access_id"])

        status, _, body = self.request(
            "GET", "/api/v1/projects", headers=self.auth_headers()
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["items"][0]["id"], "demo")

        status, headers, body = self.request(
            "GET",
            "/api/v1/projects/demo/tasks/ao-main.1",
            headers=self.auth_headers(),
        )
        text = body.decode()
        result = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(result["task"]["title"], "Shared API contract")
        self.assertEqual(
            result["task"]["links"]["web"],
            "https://tasks.example/p/demo/tasks/ao-main.1",
        )
        self.assertEqual(
            result["task"]["links"]["self"],
            "https://api.example/api/v1/projects/demo/tasks/ao-main.1",
        )
        self.assertEqual(
            result["task"]["comments"][0]["text"], "Existing external note."
        )
        self.assertEqual(result["task"]["comments"][1]["text"], "internal note")
        self.assertIn(headers["ETag"], ('"%s"' % headers["ETag"].strip('"')))
        self.assertNotIn("internal detail", text)
        self.assertNotIn("worker_route_id", text)

    def test_work_search_assigned_filter_and_pagination(self):
        status, _, body = self.request(
            "GET",
            "/api/v1/projects/demo/work?q=contract&status=open",
            headers=self.auth_headers(),
        )
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual([row["id"] for row in result["items"]], ["ao-main.1"])
        self.assertIsNone(result["next_offset"])

        status, _, body = self.request(
            "GET",
            "/api/v1/projects/demo/work?view=assigned",
            headers=self.auth_headers(),
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["items"], [])

    def test_openapi_is_authenticated_and_declares_bearer(self):
        status, _, _ = self.request("GET", "/api/v1/openapi.json")
        self.assertEqual(status, 401)
        status, _, body = self.request(
            "GET", "/api/v1/openapi.json", headers=self.auth_headers()
        )
        self.assertEqual(status, 200)
        document = json.loads(body)
        self.assertEqual(
            document["components"]["securitySchemes"]["bearerAuth"]["scheme"],
            "bearer",
        )
        self.assertEqual(document["security"], [{"bearerAuth": []}])
        self.assertIn(
            "all comments",
            document["paths"]["/api/v1/projects/{project}/tasks/{task_id}"]["get"][
                "description"
            ],
        )

    def test_revoked_and_expired_passwords_are_rejected(self):
        agentops_web_access.revoke(self.password, "test-actor", reason="done")
        status, _, body = self.request(
            "GET", "/api/v1/me", headers=self.auth_headers()
        )
        self.assertEqual(status, 401)
        with open(os.environ["AGENTOPS_ROUTE_VAULT"], encoding="utf-8") as handle:
            audit = json.load(handle)["web_audit"]
        self.assertEqual(audit[-1]["reason"], "token_revoked_or_expired")
        self.assertEqual(json.loads(body)["error"]["code"], "unauthorized")

        password = "expiring password"
        agentops_web_access.register(
            "expiring", ["demo"], "1h", password, "test-actor"
        )
        os.environ["AGENTOPS_NOW"] = "2026-12-10T05:00:00Z"
        status, _, body = self.request(
            "GET",
            "/api/v1/me",
            headers={"Authorization": "Bearer %s" % password},
        )
        self.assertEqual(status, 401)

    def test_unknown_routes_return_json(self):
        status, headers, body = self.request(
            "GET", "/api/v1/missing", headers=self.auth_headers()
        )
        self.assertEqual(status, 404)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertEqual(json.loads(body)["error"]["code"], "not_found")


if __name__ == "__main__":
    unittest.main(verbosity=2)
