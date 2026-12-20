#!/usr/bin/env python3
"""HTTP acceptance tests for visible task comments."""

import json
import unittest

from web_fixtures import ApiTestCase


class WebCommentCases(ApiTestCase):
    def test_comment_is_external_and_idempotent(self):
        headers = self.auth_headers(**{"Idempotency-Key": "comment-1"})
        payload = {"text": "Client fixture is ready."}
        status, _, body = self.request(
            "POST",
            "/api/v1/projects/demo/tasks/ao-main.1/comments",
            headers=headers,
            body=payload,
        )
        self.assertEqual(status, 201, body.decode())
        first = json.loads(body)
        self.assertEqual(first["comment"]["text"], "Client fixture is ready.")

        state_before = json.loads(
            self.fake.state_path.read_text(encoding="utf-8")
        )
        comments_before = state_before["comments"]["ao-main.1"]
        self.assertEqual(len(comments_before), 3)
        self.assertEqual(comments_before[-1]["text"], "Client fixture is ready.\n")
        self.assertTrue(comments_before[-1]["author"].startswith("web-access:"))

        status, _, body = self.request(
            "POST",
            "/api/v1/projects/demo/tasks/ao-main.1/comments",
            headers=headers,
            body=payload,
        )
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body), first)
        state_after = json.loads(self.fake.state_path.read_text(encoding="utf-8"))
        self.assertEqual(len(state_after["comments"]["ao-main.1"]), 3)

        status, _, body = self.request(
            "GET",
            "/api/v1/projects/demo/tasks/ao-main.1",
            headers=self.auth_headers(),
        )
        self.assertEqual(status, 200)
        visible = [row["text"] for row in json.loads(body)["task"]["comments"]]
        self.assertIn("Client fixture is ready.", visible)
        self.assertIn("internal note", visible)

    def test_comment_validation_and_all_task_lookup(self):
        endpoint = "/api/v1/projects/demo/tasks/ao-main.1/comments"
        cases = [
            (self.auth_headers(), {"text": "missing key"}, 422),
            (
                self.auth_headers(**{"Idempotency-Key": "blank"}),
                {"text": "  "},
                422,
            ),
            (
                {"Idempotency-Key": "unauthorized"},
                {"text": "not allowed"},
                401,
            ),
            (
                self.auth_headers(**{"Idempotency-Key": "visible-private"}),
                {"text": "visible task"},
                201,
            ),
        ]
        for headers, payload, expected in cases:
            path = endpoint if expected != 201 else endpoint.replace("ao-main.1", "ao-main.2")
            status, _, body = self.request(
                "POST", path, headers=headers, body=payload
            )
            self.assertEqual(status, expected, body.decode())
            if expected == 201:
                self.assertEqual(json.loads(body)["comment"]["text"], "visible task")
            else:
                self.assertIn("error", json.loads(body))


if __name__ == "__main__":
    unittest.main(verbosity=2)
