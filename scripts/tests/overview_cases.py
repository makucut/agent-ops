"""Read-only dispatch skill checks."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[2] / "skills/agent-dispatch/scripts/overview.py"
spec = importlib.util.spec_from_file_location("overview", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Cases(unittest.TestCase):
    def test_roles_and_pages(self):
        replies = [{"items": [{"role": "qa", "client": "codex"}, {"role": "pm"}]},
                   {"items": [{"id": "a", "workerRole": "qa", "title": "token=example"}], "next_offset": 1},
                   {"items": [{"id": "b"}]},
                   {"items": [{"id": "c", "workerRole": "qa"}]}]
        with patch.object(module, "read", side_effect=replies) as read:
            report = module.overview()
        self.assertEqual([len(r["work"]) for r in report], [0, 2, 1])
        self.assertNotIn("example", str(report))
        self.assertTrue(all(c.args[:2] in (("role", "list"), ("task", "list")) for c in read.call_args_list))


if __name__ == "__main__":
    unittest.main()
