#!/usr/bin/env python3
"""HTTP acceptance tests for the anonymous read-only listener."""

import http.client
import json
import os
import pathlib
import sys
import tempfile
import textwrap
import threading
import unittest
from http.server import ThreadingHTTPServer


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agentops_web
from agentops_web_http import make_handler
from agentops_web_read import ReadApplication


class WebHttpCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        issues = self.root / "issues.json"
        comments = self.root / "comments.json"
        issues.write_text(
            json.dumps(
                [
                    {
                        "id": "ao-main",
                        "title": "Demo",
                        "status": "open",
                        "metadata": {
                            "kind": "main",
                            "owner": "human",
                            "project": "demo",
                            "web_access": "readonly",
                            "web_slug": "demo",
                            "web_title": "Demo board",
                            "web_summary": "Public work",
                        },
                    },
                    {
                        "id": "ao-main.1",
                        "title": "Internal title",
                        "description": "internal body",
                        "parent": "ao-main",
                        "status": "open",
                        "labels": ["api"],
                        "created_at": "2026-12-10T00:00:00Z",
                        "updated_at": "2026-12-10T01:00:00Z",
                        "metadata": {
                            "kind": "subtask",
                            "parent": "ao-main",
                            "project": "demo",
                            "owner": "agent",
                            "external_visible": True,
                            "external_title": "Shared contract",
                            "external_summary": "Confirm the API shape.",
                            "external_claimable": True,
                        },
                    },
                ]
            ),
            encoding="utf-8",
        )
        comments.write_text(
            json.dumps(
                [
                    {
                        "id": "c1",
                        "author": "web-access:wa_test",
                        "text": "[agent-ops external comment v1]\nReady to test.",
                        "created_at": "2026-12-10T02:00:00Z",
                    },
                    {
                        "id": "c2",
                        "author": "agent",
                        "text": "internal note",
                    },
                ]
            ),
            encoding="utf-8",
        )
        bd = self.root / "bd"
        bd.write_text(
            textwrap.dedent(
                """\
                #!/bin/sh
                set -eu
                while [ "${1:-}" = "--actor" ]; do shift 2; done
                case "${1:-}" in
                  list) cat "$FAKE_ISSUES" ;;
                  comments) cat "$FAKE_COMMENTS" ;;
                  show) exit 2 ;;
                  *) exit 2 ;;
                esac
                """
            ),
            encoding="utf-8",
        )
        bd.chmod(0o755)
        env = os.environ.copy()
        env["FAKE_ISSUES"] = str(issues)
        env["FAKE_COMMENTS"] = str(comments)
        client = agentops_web.BdClient(command=str(bd), env=env)
        application = ReadApplication(client=client, web_base_url="https://tasks.example")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(application))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temp.cleanup()

    def request(self, method, path, body=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_address[1], timeout=5
        )
        connection.request(method, path, body=body)
        response = connection.getresponse()
        data = response.read()
        headers = dict(response.getheaders())
        connection.close()
        return response.status, headers, data

    def test_project_search_and_task_pages_are_public(self):
        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Demo board", body.decode())
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])

        status, _, body = self.request("GET", "/p/demo/search?q=contract&status=open")
        self.assertEqual(status, 200)
        self.assertIn("Shared contract", body.decode())

        status, _, body = self.request("GET", "/p/demo/tasks/ao-main.1")
        text = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("Ready to test.", text)
        self.assertNotIn("internal body", text)
        self.assertNotIn("internal note", text)

    def test_head_and_hidden_resources(self):
        status, headers, body = self.request("HEAD", "/p/demo/tasks/ao-main.1")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertGreater(int(headers["Content-Length"]), 0)

        status, _, body = self.request("GET", "/p/missing")
        self.assertEqual(status, 404)
        self.assertNotIn(b"missing", body.lower())

    def test_write_methods_are_rejected(self):
        status, headers, body = self.request("POST", "/p/demo", body=b"{}")
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "GET, HEAD")
        self.assertIn(b"read-only", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
