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


class HumanBoardCases(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"id": f"ao-{i}", "title": f"任务 {i}", "status": status,
             "metadata": {"project": "Agent Ops" if i % 2 else "agent-ops"}}
            for i, status in enumerate(["open", "in_progress", "blocked", "deferred", "closed"] * 14)
        ]
        self.rows += [{"id": "ao-other", "title": "未归类任务", "labels": ["agent-ops"]},
                      {"id": "ao-cn", "title": "校对", "description": "正文简述", "status": "closed",
                       "metadata": {"project": "文档", "ownerRole": "pm", "worker": "editor",
                                    "owner": "fallback", "web_slug": "docs"}}]
        self.app = ReadApplication(self)

    def list_issues(self):
        return self.rows

    def comments(self, task):
        return [{"text": "讨论 <script> token=hidden ses_abcdef123456 api_key: secret123"}]

    def page(self, url):
        response = self.app.handle("GET", url, {}, b"")
        self.assertEqual(response.status, 200)
        return response.body.decode()

    def test_counts_and_filters(self):
        home = self.page("/")
        self.assertIn("全部工作 · 未关 57", home)
        self.assertEqual(home.count('class="task"'), 30)
        project = self.page("/p/agent-ops?status=closed")
        self.assertIn("Agent Ops · 未关 56", project)
        for label in ("待办", "进行中", "阻塞", "暂缓", "已关闭"):
            self.assertIn(label + " 14", project)
        self.assertEqual(project.count('class="task"'), 14)
        self.assertEqual(self.page("/p/Agent%20Ops?status=all&page=3").count('class="task"'), 10)
        self.assertIn("清除筛选", project)
        self.assertIn("未指定", self.page("/p/~"))
        self.assertIn("未归类任务", self.page("/p/~"))

    def test_history_does_not_consume_active_pages(self):
        self.rows[:0] = [dict(id=f"old-{i}", status="closed") for i in range(900)]
        self.assertIn("匹配 57 项", self.page("/"))
        self.assertEqual(self.page("/?page=2").count('class="task"'), 27)
        self.assertIn("匹配 915 项", self.page("/?status=closed"))
        self.assertIn("匹配 972 项", self.page("/?status=all"))
        self.assertIn("匹配 901 项", self.page("/p/~?status=all"))

    def test_prerequisites_and_manual_block(self):
        self.rows = [
            dict(id="ao-target", title="交付", status="blocked", metadata={"project": "team", "blocked_reason": "等待授权"},
                 dependencies=[{"type": "blocks", "depends_on_id": "ao-a"},
                               {"dependency_type": "blocks", "id": "ao-b"},
                               {"type": "blocks", "depends_on_id": "ao-missing"},
                               {"type": "blocks", "depends_on_id": "ao-done"},
                               {"type": "parent-child", "depends_on_id": "ao-parent"}]),
            dict(id="ao-a", title="前置 <A>", status="open", metadata={"project": "Agent Ops"}),
            dict(id="ao-b", title="确认范围", status="in_progress"),
            dict(id="ao-done", title="已完成", status="closed")]
        for url in ("/p/team", "/p/team/tasks/ao-target"):
            html = self.page(url)
            self.assertIn('href="/p/agent-ops/tasks/ao-a">等待 #ao-a 前置 &lt;A&gt;', html)
            self.assertIn('href="/p/~/tasks/ao-b">等待 #ao-b 确认范围', html)
            self.assertIn("等待 #ao-missing 待核", html)
            self.assertNotIn("等待 #ao-parent", html)
            self.assertNotIn("等待 #ao-done", html)
            self.assertIn("阻塞原因：等待授权", html)
        self.rows[1]["status"] = "closed"
        self.assertNotIn("等待 #ao-a", self.page("/p/team"))
        self.rows[0]["dependencies"] = []
        self.assertIn("阻塞原因：等待授权", self.page("/p/team"))
        self.rows[0]["metadata"].pop("blocked_reason")
        self.rows[0]["notes"] = "reason: no result/release after yesterday; idle 86400s"
        self.assertIn("原因待补", self.page("/p/team"))
        self.assertNotIn("idle 86400s", self.page("/p/team"))
        self.assertEqual(self.rows[0]["status"], "blocked")
        self.rows[0]["comment_count"] = 2
        self.comments = lambda key: [{"text": "blocked_reason: 等待人工确认"},
                                     {"author": "agentops-bd-maintenance", "text": "blocked_reason: idle 86400s"}]
        for url in ("/p/team", "/p/team/tasks/ao-target"):
            self.assertIn("阻塞原因：等待人工确认", self.page(url))

    def test_roadmap_and_dependencies(self):
        self.rows[0].update(priority=0, issue_type="epic")
        self.rows[0]["metadata"]["roadmap"] = "now"
        self.rows[1]["parent"] = "ao-0"
        self.rows[2].update(parent="ao-0", dependencies=[{"type": "blocks", "depends_on_id": "ao-1"}])
        self.rows[2]["metadata"]["roadmap"] = "Later"
        self.rows[4]["dependencies"] = [{"type": "parent-child", "depends_on_id": "ao-0"}]
        self.rows.append(self.rows[1])
        now = self.page("/?roadmap=Now")
        self.assertIn("匹配 2 项", now)
        self.assertIn("子任务完成 1/3", now)
        self.assertIn("P0", now)
        self.assertIn("等待 #ao-1 任务 1", self.page("/?roadmap=Later"))
        self.assertIn("匹配 1 项", self.page("/?priority=P0"))
        self.assertIn("匹配 56 项", self.page("/p/agent-ops"))
        self.assertIn("匹配 14 项", self.page("/?status=deferred"))
        self.assertNotIn("校对", self.page("/p/docs"))
        self.assertIn("校对", self.page("/p/docs?status=closed"))
        self.assertIn("匹配 57 项", self.page("/?page=2"))
        self.rows.clear()
        self.assertIn("匹配 0 项", self.page("/"))

    def test_card_fields_and_global_totals(self):
        self.rows[0].update(created_at="2026-12-01T00:00:00Z", updated_at="2026-12-01T10:00:00+08:00")
        self.rows[0]["metadata"].update(brief="优先摘要", workerRole="qa", worker="hidden-agent")
        page = self.page("/?q=优先摘要")
        for part in ("已关闭 15", "未知 1", "优先摘要", "执行 · qa", "08:00 +08:00", "10:00 +08:00"):
            self.assertIn(part, page)
        self.assertNotIn("hidden-agent", page)
        self.assertEqual(page.count('class="task"'), 1)
        self.assertIn("已关闭 1", self.page("/p/docs"))

    def test_detail_and_redaction(self):
        page = self.page("/p/docs/tasks/ao-cn")
        for value in ("正文简述", "pm", "editor", "讨论", "&lt;script&gt;"):
            self.assertIn(value, page)
        for value in ("fallback", "hidden", "ses_abcdef", "secret123"):
            self.assertNotIn(value, page)
        self.assertIn("校对", self.page("/p/%E6%96%87%E6%A1%A3?status=all"))
        self.assertEqual(self.app.handle("POST", "/", {}, b"").status, 405)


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
        self.assertIn("internal note", text)
        self.assertNotIn("internal body", text)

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
