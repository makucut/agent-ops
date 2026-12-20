#!/usr/bin/env python3
"""HTTP acceptance tests for external subtask claims."""

import json
import unittest

from web_fixtures import ApiTestCase
import agentops_web_access


class WebClaimCases(ApiTestCase):
    def test_claim_is_atomic_and_idempotent_for_the_same_access(self):
        status, _, body = self.request(
            "POST",
            "/api/v1/projects/demo/tasks/ao-main.1/claim",
            headers=self.auth_headers(),
        )
        self.assertEqual(status, 200, body.decode())
        result = json.loads(body)
        self.assertTrue(result["claimed"])
        actor = "web-access:%s" % self.access["access_id"]
        state = self.fake.state_path.read_text(encoding="utf-8")
        self.assertIn(actor, state)
        self.assertNotIn("worker_route_id", state)
        self.assertNotIn("worker_session", state)

        status, _, body = self.request(
            "POST",
            "/api/v1/projects/demo/tasks/ao-main.1/claim",
            headers=self.auth_headers(),
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["claimed"])
        rows = json.loads(state)["issues"]
        task = next(row for row in rows if row["id"] == "ao-main.1")
        self.assertEqual(task["assignee"], actor)

    def test_second_access_and_ineligible_tasks_fail_closed(self):
        password = "second partner password"
        second = agentops_web_access.register(
            "partner-2",
            ["demo"],
            None,
            password,
            "test-actor",
        )
        first_claim = self.request(
            "POST",
            "/api/v1/projects/demo/tasks/ao-main.1/claim",
            headers=self.auth_headers(),
        )
        self.assertEqual(first_claim[0], 200)
        second_claim = self.request(
            "POST",
            "/api/v1/projects/demo/tasks/ao-main.1/claim",
            headers={"Authorization": "Bearer %s" % password},
        )
        self.assertEqual(second_claim[0], 409)

        for task_id, want in (("ao-main.2", 200), ("ao-main.3", 409), ("ao-main", 409)):
            status, _, body = self.request(
                "POST",
                "/api/v1/projects/demo/tasks/%s/claim" % task_id,
                headers=self.auth_headers(),
            )
            self.assertEqual(status, want, body.decode())
            if want == 200:
                self.assertTrue(json.loads(body)["claimed"])
            else:
                self.assertIn("error", json.loads(body))


if __name__ == "__main__":
    unittest.main(verbosity=2)
