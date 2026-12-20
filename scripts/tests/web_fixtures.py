#!/usr/bin/env python3
"""Reusable fake authority command for offline web API tests."""

import json
import http.client
import os
import pathlib
import sys
import textwrap
import threading
import tempfile
import unittest
from http.server import ThreadingHTTPServer


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agentops_web
import agentops_web_access
from agentops_web_api import WriteApplication
from agentops_web_http import make_handler


def issue_data():
    return [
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
                "web_title": "Demo project",
                "web_summary": "Public project",
            },
        },
        {
            "id": "ao-main.1",
            "title": "Internal contract title",
            "description": "internal detail",
            "parent": "ao-main",
            "status": "open",
            "labels": ["api"],
            "assignee": None,
            "created_at": "2026-12-10T00:00:00Z",
            "updated_at": "2026-12-10T01:00:00Z",
            "metadata": {
                "kind": "subtask",
                "parent": "ao-main",
                "project": "demo",
                "owner": "agent",
                "external_visible": True,
                "external_title": "Shared API contract",
                "external_summary": "Confirm the public request shape.",
            },
        },
        {
            "id": "ao-main.2",
            "title": "Visible task without an external flag",
            "parent": "ao-main",
            "status": "open",
            "metadata": {
                "kind": "subtask",
                "parent": "ao-main",
                "project": "demo",
                "external_visible": False,
                "external_claimable": True,
            },
        },
        {
            "id": "ao-main.3",
            "title": "Already internal",
            "parent": "ao-main",
            "status": "in_progress",
            "assignee": "internal-actor",
            "metadata": {
                "kind": "subtask",
                "parent": "ao-main",
                "project": "demo",
                "owner": "agent",
                "external_visible": True,
                "external_claimable": True,
            },
        },
    ]


class FakeAuthority:
    def __init__(self, root):
        self.root = pathlib.Path(root)
        self.state_path = self.root / "authority.json"
        self.bd_path = self.root / "bd"
        self.state = {
            "issues": issue_data(),
            "comments": {
                "ao-main.1": [
                    {
                        "id": "c1",
                        "author": "web-access:wa_test",
                        "text": "[agent-ops external comment v1]\nExisting external note.",
                        "created_at": "2026-12-10T02:00:00Z",
                    },
                    {
                        "id": "c2",
                        "author": "agent",
                        "text": "internal note",
                    },
                ]
            },
        }
        self.write_state()
        self.bd_path.write_text(
            "#!%s\n%s"
            % (
                sys.executable,
                textwrap.dedent(
                    """\
                    import fcntl
                    import json
                    import os
                    import sys
                    from datetime import datetime, timezone

                    path = os.environ["FAKE_AUTHORITY_STATE"]
                    lock_path = path + ".lock"

                    def now():
                        return os.environ.get(
                            "AGENTOPS_NOW",
                            datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                        )

                    def load():
                        with open(path, encoding="utf-8") as handle:
                            return json.load(handle)

                    def write(value):
                        temporary = path + ".tmp"
                        with open(temporary, "w", encoding="utf-8") as handle:
                            json.dump(value, handle, indent=2, sort_keys=True)
                            handle.write("\\n")
                        os.replace(temporary, path)

                    def issue(value, issue_id):
                        for row in value["issues"]:
                            if row.get("id") == issue_id:
                                return row
                        raise SystemExit(1)

                    args = sys.argv[1:]
                    actor = ""
                    if args[:1] == ["--actor"]:
                        actor = args[1]
                        args = args[2:]
                    command = args[0] if args else ""
                    with open(lock_path, "a+", encoding="utf-8") as lock:
                        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                        value = load()
                        if command == "list":
                            print(json.dumps(value["issues"]))
                        elif command == "show":
                            print(json.dumps(issue(value, args[1])))
                        elif command == "comments":
                            print(json.dumps(value["comments"].get(args[1], [])))
                        elif command == "comment":
                            issue_id = args[1]
                            issue(value, issue_id)
                            body = sys.stdin.read()
                            rows = value["comments"].setdefault(issue_id, [])
                            rows.append(
                                {
                                    "id": "c%d" % (len(rows) + 1),
                                    "issue_id": issue_id,
                                    "author": actor,
                                    "text": body,
                                    "created_at": now(),
                                }
                            )
                            write(value)
                        elif command == "update":
                            issue_id = args[1]
                            row = issue(value, issue_id)
                            metadata = dict(row.get("metadata") or {})
                            for index, arg in enumerate(args):
                                if arg == "--set-metadata" and index + 1 < len(args):
                                    key, item = args[index + 1].split("=", 1)
                                    metadata[key] = item
                            if "--claim" in args:
                                assignee = row.get("assignee")
                                if assignee and assignee != actor:
                                    raise SystemExit(13)
                                row["assignee"] = actor
                                row["status"] = "in_progress"
                            row["metadata"] = metadata
                            row["updated_at"] = now()
                            write(value)
                        else:
                            raise SystemExit(2)
                        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
                    """
                ),
            ),
            encoding="utf-8",
        )
        self.bd_path.chmod(0o755)

    def write_state(self):
        with open(self.state_path, "w", encoding="utf-8") as handle:
            json.dump(self.state, handle, indent=2, sort_keys=True)
            handle.write("\n")

    def env(self):
        result = os.environ.copy()
        result.update(
            {
                "AGENTOPS_BD_BIN": str(self.bd_path),
                "AGENTOPS_ROUTE_VAULT": str(self.root / "vault.json"),
                "AGENTOPS_ACTOR": "test-actor",
                "AGENTOPS_NOW": "2026-12-10T03:00:00Z",
                "FAKE_AUTHORITY_STATE": str(self.state_path),
            }
        )
        return result


class ApiTestCase(unittest.TestCase):
    password = "shared work password"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.fake = FakeAuthority(self.root)
        self.old_env = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.fake.env())
        self.access = agentops_web_access.register(
            "partner",
            ["demo"],
            None,
            self.password,
            "test-actor",
        )
        application = WriteApplication(
            client=agentops_web.BdClient(),
            public_web_url="https://tasks.example",
            public_api_url="https://api.example",
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(application))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        os.environ.clear()
        os.environ.update(self.old_env)
        self.temp.cleanup()

    def request(self, method, path, headers=None, body=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_address[1], timeout=5
        )
        request_headers = dict(headers or {})
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        data = response.read()
        response_headers = dict(response.getheaders())
        connection.close()
        return response.status, response_headers, data

    def auth_headers(self, **extra):
        headers = {"Authorization": "Bearer %s" % self.password}
        headers.update(extra)
        return headers

    def register_access(self, name, password, capabilities):
        return agentops_web_access.register(
            name, ["demo"], None, password, "test-actor",
            capabilities=capabilities,
        )
