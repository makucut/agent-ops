#!/usr/bin/env python3
"""Tests for the two-listener supervisor and route separation."""

import http.client
import json
import os
import pathlib
import socket
import sys
import tempfile
import unittest

from web_fixtures import FakeAuthority
import agentops_web_access
from agentops_web_server import (
    ServerError,
    WebService,
    load_config,
    validate_listeners,
)


def unused_port():
    with socket.socket() as handle:
        handle.bind(("127.0.0.1", 0))
        return handle.getsockname()[1]


class WebServerCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.fake = FakeAuthority(self.root)
        self.old_env = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.fake.env())
        self.password = "supervisor password"
        agentops_web_access.register(
            "partner", ["demo"], None, self.password, "test-actor"
        )

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old_env)
        self.temp.cleanup()

    def request(self, port, method, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request(method, path, headers=headers or {})
        response = connection.getresponse()
        body = response.read()
        headers = dict(response.getheaders())
        connection.close()
        return response.status, headers, body

    def test_listener_validation_fails_closed(self):
        with self.assertRaises(ServerError):
            validate_listeners("127.0.0.1:8787", "127.0.0.1:8787")
        with self.assertRaises(ServerError):
            validate_listeners("missing-port", "127.0.0.1:8788")
        with self.assertRaises(ServerError):
            validate_listeners("127.0.0.1:0", "127.0.0.1:70000")

    def test_config_validation(self):
        config = self.root / "web.json"
        config.write_text(
            json.dumps(
                {
                    "read_listen": "127.0.0.1:8787",
                    "write_listen": "127.0.0.1:8788",
                    "public_web_url": "https://tasks.example",
                    "public_api_url": "https://api.example",
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(load_config(config)["write_listen"], "127.0.0.1:8788")
        config.write_text('{"secret": true}', encoding="utf-8")
        with self.assertRaises(ServerError):
            load_config(config)

    def test_service_keeps_read_and_write_routes_separate(self):
        read_port = unused_port()
        write_port = unused_port()
        while write_port == read_port:
            write_port = unused_port()
        service = WebService(
            ("127.0.0.1", read_port),
            ("127.0.0.1", write_port),
            public_web_url="https://tasks.example",
            public_api_url="https://api.example",
        )
        try:
            service.start()
            status, _, body = self.request(read_port, "GET", "/")
            self.assertEqual(status, 200)
            self.assertIn(b"Demo project", body)
            status, _, body = self.request(read_port, "POST", "/")
            self.assertEqual(status, 405)
            self.assertIn(b"read-only", body)

            status, response_headers, _ = self.request(write_port, "GET", "/")
            self.assertEqual(status, 401)
            self.assertTrue(
                response_headers["Content-Type"].startswith("application/json")
            )
            status, _, body = self.request(
                write_port,
                "GET",
                "/api/v1/me",
                headers={"Authorization": "Bearer %s" % self.password},
            )
            self.assertEqual(status, 200)
            self.assertEqual(
                json.loads(body)["access"]["name"],
                "partner",
            )
        finally:
            service.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
