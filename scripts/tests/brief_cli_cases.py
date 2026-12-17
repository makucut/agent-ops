#!/usr/bin/env python3
"""End-to-end cases for the local bounded brief CLI."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
AO = ROOT / "scripts" / "agentops_bd.sh"


def run_brief(payload: dict[str, Any], *arguments: str) -> dict[str, Any]:
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", suffix=".json", delete=False
    ) as source:
        json.dump(payload, source, ensure_ascii=False)
        source_path = source.name
    try:
        process = subprocess.run(
            [
                str(AO),
                "brief",
                *arguments,
                "--input",
                source_path,
                "--metrics",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    finally:
        os.unlink(source_path)
    return json.loads(process.stdout)


def task_record(task: str, status: str, project: str = "agent-ops") -> dict[str, Any]:
    return {
        "task": task,
        "project": project,
        "status": status,
        "title": "Synthetic %s" % task,
        "updated_at": "2026-12-17T05:00:00Z",
        "authorization": "coordinator read",
        "sha": "0" * 64,
        "rc": 0,
        "blocked": False,
        "instruction": "synthetic instruction",
        "evidence": "artifacts/ao-sample.242/synthetic.txt",
        "dependencies": [],
    }


class BriefCliCases(unittest.TestCase):
    def test_default_list_and_recent_index_end_to_end(self):
        payload = {
            "tasks": [
                task_record("ao-open-1", "open"),
                task_record("ao-closed-1", "closed"),
                task_record("ao-unauthorized-1", "open", project="other-project"),
            ]
        }
        default_list = run_brief(payload, "read", "--project", "agent-ops")
        self.assertEqual(
            [item["task"] for item in default_list["result"]["items"]],
            ["ao-open-1"],
        )
        self.assertEqual(default_list["result"]["closed_omitted"], 1)
        self.assertEqual(default_list["result"]["authorization_omitted"], 1)
        self.assertGreater(default_list["metrics"]["input_bytes"], 0)
        self.assertGreater(default_list["metrics"]["output_bytes"], 0)
        rendered = json.dumps(default_list)
        self.assertNotIn("other-project", rendered)
        self.assertNotIn("ao-unauthorized-1", rendered)

        recent = run_brief(payload, "index", "--project", "agent-ops")
        self.assertEqual(
            [item["task"] for item in recent["result"]["items"]],
            ["ao-closed-1", "ao-open-1"],
        )
        self.assertEqual(recent["result"]["authorization_omitted"], 1)
        self.assertLessEqual(
            recent["metrics"]["output_bytes"], 8 * 1024
        )

    def test_conversation_summary_uses_no_model(self):
        task = {
            "task": "ao-conversation-cli",
            "project": "agent-ops",
            "authorization": "coordinator read",
            "status": "open",
            "actor": "synthetic-worker",
            "sha": "1" * 64,
            "rc": 0,
            "blocked": False,
        }
        payload = {
            "task": task,
            "round": 1,
            "previous_summary": {"summary": "prior round", "covered_last_event": 0},
            "events": [
                {
                    "project": "agent-ops",
                    "task": task["task"],
                    "event": 1,
                    "kind": "result",
                    "actor": task["actor"],
                    "message": "synthetic result retained",
                }
            ],
            "reason": "normal",
        }
        output = run_brief(payload, "conversation", "--project", "agent-ops")
        self.assertEqual(output["result"]["task"], task["task"])
        self.assertEqual(output["result"]["sha"], task["sha"])
        self.assertEqual(output["result"]["rc"], task["rc"])
        self.assertFalse(output["result"]["deferred"])
        self.assertEqual(output["metrics"]["model_calls"], 0)
        self.assertEqual(output["metrics"]["external_input_bytes"], 0)
        self.assertGreater(output["metrics"]["input_bytes"], 0)
        self.assertGreater(output["metrics"]["output_bytes"], 0)

    def test_handoff_detail_reports_unread_and_permission_counts(self):
        task = {
            "task": "ao-handoff-cli",
            "project": "agent-ops",
            "authorization": "coordinator read",
            "status": "open",
            "actor": "synthetic-worker",
            "sha": "2" * 64,
            "rc": 0,
            "blocked": False,
        }
        payload = {
            "task": task,
            "previous_summary": {"summary": "prior", "covered_last_event": 0},
            "events": [
                {
                    "project": "agent-ops",
                    "task": task["task"],
                    "event": 1,
                    "kind": "comment",
                    "actor": "worker",
                    "blocked": True,
                    "message": "synthetic gate blocked",
                },
                {
                    "project": "other-project",
                    "task": task["task"],
                    "event": 2,
                    "kind": "comment",
                    "actor": "worker",
                    "message": "private synthetic event",
                },
            ],
        }
        output = run_brief(payload, "handoff-detail", "--project", "agent-ops")
        self.assertEqual(output["result"]["unread_count"], 2)
        self.assertEqual(output["result"]["blocked_count"], 1)
        self.assertEqual(output["result"]["authorization_missing_count"], 1)
        self.assertEqual(
            [event["event"] for event in output["result"]["events"]], [1]
        )
        self.assertNotIn("private synthetic event", json.dumps(output))

    def test_source_expansion_recovers_long_text(self):
        task = {
            "task": "ao-source-cli",
            "project": "agent-ops",
            "authorization": "coordinator read",
            "status": "open",
        }
        message = "q" * 10000
        payload = {
            "task": task,
            "event": {
                "project": "agent-ops",
                "task": task["task"],
                "event": 1,
                "kind": "evidence",
                "actor": "worker",
                "message": message,
            },
        }
        chunks = []
        cursor = 0
        while True:
            output = run_brief(
                payload,
                "source",
                "--project",
                "agent-ops",
                "--cursor",
                str(cursor),
            )
            chunk = output["result"]
            chunks.append(chunk)
            cursor = chunk["source_cursor"]
            if chunk["source_complete"]:
                break
            self.assertLessEqual(output["metrics"]["output_bytes"], 8 * 1024)
        self.assertEqual("".join(chunk["message"] for chunk in chunks), message)
        self.assertEqual(chunks[-1]["remaining_bytes"], 0)
        self.assertGreater(len(chunks), 1)


if __name__ == "__main__":
    unittest.main()
