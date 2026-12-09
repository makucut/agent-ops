#!/usr/bin/env python3
"""HTTP acceptance tests for authenticated JSON reads."""

import json
import os
import sys
import unittest
from urllib.parse import quote

from web_fixtures import ApiTestCase
import agentops_web_access


class WebApiCases(ApiTestCase):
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
