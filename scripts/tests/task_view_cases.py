#!/usr/bin/env python3
"""Synthetic tests for grouped task summary and pagination views."""

import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import agentops_task_view as view


class TaskViewCases(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"id": "ao-open-1", "title": "Open 1", "status": "open", "updated_at": "2026-01-02", "metadata": {"project": "demo"}},
            {"id": "ao-open-2", "title": "Open 2", "status": "open", "updated_at": "2026-01-01", "metadata": {"project": "demo"}},
            {"id": "ao-closed", "title": "Closed", "status": "closed", "updated_at": "2026-01-03", "metadata": {"project": "demo"}},
        ]

    def test_list_defaults_open_and_paginates(self):
        with mock.patch.object(view, "run", return_value=self.rows):
            with mock.patch("builtins.print") as output:
                view.main(["list", "--limit", "1", "--offset", "0"])
        result = json.loads(output.call_args.args[0])
        self.assertEqual([item["id"] for item in result["items"]], ["ao-open-1"])
        self.assertEqual(result["next_offset"], 1)
        self.assertEqual(result["total"], 2)

    def test_show_summary_and_detail(self):
        task = {"id": "ao-x", "title": "X", "status": "open", "metadata": {"project": "demo"}, "comments": [{"text": "detail"}]}
        with mock.patch.object(view, "run", return_value=task):
            with mock.patch("builtins.print") as output:
                view.main(["show", "ao-x"])
        self.assertNotIn("comments", json.loads(output.call_args.args[0]))
        with mock.patch.object(view, "run", return_value=task):
            with mock.patch("builtins.print") as output:
                view.main(["show", "ao-x", "--detail"])
        self.assertIn("comments", json.loads(output.call_args.args[0]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
