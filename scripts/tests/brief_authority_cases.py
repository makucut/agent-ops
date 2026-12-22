#!/usr/bin/env python3
"""Offline authority-adapter cases using an injected fake backend."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import agentops_brief as brief  # noqa: E402


def authority_record(task="ao-authority-1", project="agent-ops"):
    return {
        "id": task,
        "project": project,
        "status": "open",
        "title": "Synthetic authority task",
        "updated_at": "2026-12-17T07:00:00Z",
        "revision": "r1",
        "metadata": {
            "project": project,
            "version": "synthetic-v1",
            "authorization": "coordinator read",
        },
    }


def authority_comments(task="ao-authority-1", project="agent-ops"):
    return [
        {
            "author": "worker",
            "text": "ordinary comment with secret-token",
        },
        {
            "author": "worker",
            "text": "\n".join(
                [
                    "handoff result",
                    "task: %s" % task,
                    "actor: synthetic-worker",
                    "status: ok",
                    "sha: " + "2" * 64,
                    "files: artifacts/ao-sample.246/synthetic.txt",
                    "command: python3 -B scripts/tests/brief_authority_cases.py; rc=0",
                ]
            ),
        },
    ]


class BriefAuthorityCases(unittest.TestCase):
    def test_string_metadata(self):
        source = brief.AuthorityBriefSource(brief.BriefPolicy({"agent-ops"}),
            backend=lambda task: {"id": task, "metadata": json.dumps({"project": "agent-ops"})},
            comments_backend=lambda task: [])
        self.assertEqual(source.read_task("ao-test")["project"], "agent-ops")

    def test_rejects_broad_and_unsafe_queries_before_backend(self):
        policy = brief.BriefPolicy({"agent-ops"})

        def forbidden(_task_id):
            raise AssertionError("backend must not be called")

        source = brief.AuthorityBriefSource(policy, backend=forbidden)
        for task_id in ("", "*", "ao-sample.%", "ao-sample.241; rm -rf /", "a" * 129):
            with self.assertRaisesRegex(brief.BriefError, "invalid task id"):
                source.read_task(task_id)
        self.assertEqual(source.metrics["backend_queries"], 0)
        self.assertEqual(source.metrics["authority_input_bytes"], 0)

    def test_project_filter_and_revocation_do_not_leak(self):
        policy = brief.BriefPolicy({"agent-ops"})
        source = brief.AuthorityBriefSource(
            policy,
            backend=lambda _task: authority_record(project="other-project"),
            comments_backend=lambda _task: authority_comments(),
        )
        with self.assertRaisesRegex(brief.BriefError, "outside the authorized project"):
            source.read_task("ao-authority-1")
        policy.revoke()
        with self.assertRaisesRegex(brief.BriefError, "role is not authorized"):
            source.read_task("ao-authority-1")

    def test_exact_task_projects_only_safe_fields(self):
        policy = brief.BriefPolicy({"agent-ops"})
        source = brief.AuthorityBriefSource(
            policy,
            backend=lambda task: authority_record(task),
            comments_backend=lambda task: authority_comments(task),
        )
        output = source.read_task("ao-authority-1")
        self.assertEqual(output["task"], "ao-authority-1")
        self.assertEqual(output["status"], "open")
        self.assertEqual(output["authorization"], "coordinator read")
        self.assertEqual(output["sha"], "2" * 64)
        self.assertEqual(output["rc"], "0")
        self.assertFalse(output["blocked"])
        self.assertLessEqual(brief._json_size(output), brief.MAX_ITEM_BYTES)
        rendered = json.dumps(output, ensure_ascii=False)
        self.assertNotIn("secret-token", rendered)
        self.assertNotIn("ordinary comment", rendered)
        self.assertEqual(source.metrics["authority_reads"], 1)
        self.assertGreater(source.metrics["authority_input_bytes"], 0)
        self.assertEqual(source.metrics["model_input_bytes"], 0)
        self.assertGreater(source.metrics["output_bytes"], 0)

    def test_events_are_limited_and_include_handoff_result(self):
        policy = brief.BriefPolicy({"agent-ops"})
        comments = authority_comments()
        comments.append(
            {
                "author": "worker",
                "text": "handoff result\nstatus: blocked\ncommand: false; rc=1",
            }
        )
        source = brief.AuthorityBriefSource(
            policy,
            backend=lambda _task: authority_record(),
            comments_backend=lambda _task: comments,
        )
        output = source.read_events("ao-authority-1")
        self.assertEqual(len(output["events"]), 3)
        self.assertEqual(output["events"][-1]["kind"], "result")
        self.assertTrue(output["events"][-1]["blocked"])
        self.assertLessEqual(brief._json_size(output), brief.MAX_PAGE_BYTES)
        self.assertGreater(source.metrics["authority_input_bytes"], 0)

    def test_authority_index_hides_closed_by_default_and_bounds_backend(self):
        policy = brief.BriefPolicy({"agent-ops"})
        backend_calls = []
        backend_records = []
        for index in range(120):
            task = authority_record("ao-authority-%03d" % index)
            task["title"] = "Synthetic task %03d" % index
            task["description"] = "secret project detail %03d" % index
            task["status"] = "closed" if index < 30 else "in_progress"
            backend_records.append(task)

        def bounded_backend(include_closed):
            backend_calls.append(include_closed)
            return backend_records[:100]

        source = brief.AuthorityBriefSource(policy, list_backend=bounded_backend)
        first = source.read_index()
        self.assertEqual(backend_calls, [False])
        self.assertEqual(len(first["items"]), 50)
        self.assertEqual(first["cursor"], 50)
        self.assertEqual(first["remaining"], 20)
        self.assertTrue(first["authority_window"]["truncated"])
        self.assertEqual(
            set(first["items"][0]), {"task", "status", "title", "title_truncated"}
        )
        rendered = json.dumps(first, ensure_ascii=False)
        self.assertNotIn("secret project detail", rendered)
        self.assertLessEqual(brief._json_size(first), brief.MAX_PAGE_BYTES)
        self.assertEqual(source.metrics["backend_queries"], 1)
        self.assertGreater(source.metrics["authority_input_bytes"], 0)
        self.assertGreater(source.metrics["output_bytes"], 0)
        self.assertEqual(source.metrics["model_input_bytes"], 0)

    def test_authority_index_recent_mode_includes_closed(self):
        policy = brief.BriefPolicy({"agent-ops"})
        backend_calls = []
        records = [
            authority_record("ao-authority-open"),
            authority_record("ao-authority-closed"),
        ]
        records[1]["status"] = "closed"

        def bounded_backend(include_closed):
            backend_calls.append(include_closed)
            return records

        source = brief.AuthorityBriefSource(policy, list_backend=bounded_backend)
        page = source.read_index(include_closed=True)
        self.assertEqual(backend_calls, [True])
        self.assertEqual(
            [item["task"] for item in page["items"]],
            ["ao-authority-closed", "ao-authority-open"],
        )

    def test_authority_index_filters_unauthorized_and_revokes_before_backend(self):
        policy = brief.BriefPolicy({"agent-ops"})

        def forbidden(_include_closed):
            raise AssertionError("backend must not be called after revocation")

        source = brief.AuthorityBriefSource(policy, list_backend=forbidden)
        policy.revoke()
        with self.assertRaisesRegex(brief.BriefError, "role is not authorized"):
            source.read_index()

    def test_authority_index_command_is_project_filtered_and_row_bounded(self):
        policy = brief.BriefPolicy({"agent-ops"})
        records = [authority_record("ao-authority-open")]
        with tempfile.TemporaryDirectory() as directory:
            payload = os.path.join(directory, "payload.json")
            arguments = os.path.join(directory, "arguments.txt")
            with open(payload, "w", encoding="utf-8") as output:
                json.dump(records, output)
            ao_bin = os.path.join(directory, "ao")
            with open(ao_bin, "w", encoding="utf-8") as output:
                output.write("#!/bin/sh\n")
                output.write("printf '%s\\n' \"$@\" > " + arguments + "\n")
                output.write("cat " + payload + "\n")
            os.chmod(ao_bin, 0o700)
            source = brief.AuthorityBriefSource(policy, ao_bin=ao_bin)
            source.read_index()
            with open(arguments, encoding="utf-8") as output:
                rendered_arguments = output.read().splitlines()
            self.assertIn("--readonly", rendered_arguments)
            self.assertIn("list", rendered_arguments)
            self.assertIn("project=agent-ops", rendered_arguments)
            self.assertIn("updated", rendered_arguments)
            self.assertIn("100", rendered_arguments)
            self.assertNotIn("--all", rendered_arguments)
            source.read_index(include_closed=True)
            with open(arguments, encoding="utf-8") as output:
                rendered_arguments = output.read().splitlines()
            self.assertIn("--all", rendered_arguments)
            self.assertEqual(source.metrics["backend_queries"], 2)

    def test_authority_index_snapshot_drift_and_two_page_window(self):
        policy = brief.BriefPolicy({"agent-ops"})
        backend_records = [
            authority_record("ao-authority-%03d" % index) for index in range(100)
        ]

        def stable_backend(_include_closed):
            return backend_records

        source = brief.AuthorityBriefSource(policy, list_backend=stable_backend)
        first = source.read_index()
        second = source.read_index(
            cursor=first["cursor"], expected_snapshot=first["snapshot"]
        )
        self.assertEqual(len(second["items"]), 50)
        self.assertEqual(second["cursor"], 100)
        self.assertEqual(second["remaining"], 0)
        backend_records[0]["updated_at"] = "2026-12-17T08:00:00Z"
        with self.assertRaisesRegex(brief.BriefError, "index snapshot changed"):
            source.read_index(
                cursor=first["cursor"], expected_snapshot=first["snapshot"]
            )
        with self.assertRaisesRegex(
            brief.BriefError, "index cursor is beyond the authority window"
        ):
            source.read_index(cursor=100, expected_snapshot=second["snapshot"])

    def test_fake_backend_pagination_keeps_existing_limits(self):
        policy = brief.BriefPolicy({"agent-ops"})
        source = brief.AuthorityBriefSource(policy)
        tasks = []
        for index in range(25):
            task = authority_record("ao-authority-%03d" % index)
            task.update(
                authorization="coordinator read",
                sha="0" * 64,
                rc=0,
                blocked=False,
                instruction="synthetic instruction",
                evidence="artifacts/ao-sample.246/synthetic.txt",
                dependencies=[],
            )
            tasks.append(task)
        page = source.read_page(tasks)
        self.assertEqual(len(page["items"]), 10)
        self.assertEqual(page["cursor"], 10)
        self.assertEqual(page["remaining"], 15)
        self.assertLessEqual(brief._json_size(page), brief.MAX_PAGE_BYTES)


if __name__ == "__main__":
    unittest.main()
