"""Exercise the packaged CLI boundary against synthetic data and transport."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class StatsCases(unittest.TestCase):
    def test_stats(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / ".beads").mkdir()
            storage = base / "storage"
            storage.write_text('#!/bin/sh\ncat "$HOME/issues"\n')
            storage.chmod(0o755)
            env = dict(HOME=directory, PATH=directory + ":" + os.environ["PATH"],
                       AGENTOPS_BD_BIN=str(storage), AGENTOPS_CONFIG=str(base / "config"),
                       AGENTOPS_ROLE="authority", AGENTOPS_AUTHORITY_ROOT=directory,
                       PYTHONDONTWRITEBYTECODE="1")

            def ao(*args):
                return subprocess.check_output([ROOT / "bin/ao.js", *args], env=env, cwd=base)

            data = base / "issues"
            data.write_text("[]")
            self.assertEqual(json.loads(ao("stats", "--brief", "--json"))["total"], 0)
            rows = [dict(id=f"ao-{i}", status="closed" if i >= 100 else
                         ["open", "in_progress", "blocked", "deferred"][i % 4],
                         priority=i % 5, description="never ship " * 20,
                         metadata={"project": "Agent Ops", "worker": f"worker-{i % 20}"})
                    for i in range(1000)]
            rows[0]["dependencies"] = [{"type": "blocks", "depends_on_id": "ao-2"}]
            rows[4]["metadata"] = {}
            rows[8].update(dependency_count=1, dependencies=[{"type": "blocks", "depends_on_id": "ao-101"}])
            rows[12].update(dependency_count=1, dependencies=[{"type": "parent-child", "depends_on_id": "ao-1"}])
            data.write_text(json.dumps(rows + [rows[0]], indent=2))
            raw = ao("--readonly", "list", "--all", "--json", "--limit", "0")
            legacy = ao("stats", "--json")
            self.assertIn("routes", json.loads(legacy))
            short = ao("stats", "--brief", "--json")
            self.assertEqual(len(short.splitlines()), 1)
            self.assertNotIn(b"worker-", short)
            result = json.loads(short)
            self.assertEqual([result[k] for k in ("total", "unclosed", "closed", "ready")], [1000, 100, 900, 24])
            self.assertEqual(result["priority"]["P0"], 20)
            self.assertEqual(json.loads(ao("stats", "--brief", "--project", "~", "--json"))["total"], 1)
            print("bytes/lines", [(len(x), len(x.splitlines())) for x in (raw, legacy, short)], short.decode())
            ssh = base / "ssh"
            ssh.write_text('#!/bin/sh\nfor arg do :; done\necho "$arg" >> "$HOME/transport"\nexport AGENTOPS_ROLE=authority\nexec sh -c "$arg"\n')
            ssh.chmod(0o755)
            env.update(AGENTOPS_ROLE="client", AGENTOPS_SSH_REPO=str(ROOT), AGENTOPS_SSH_HOST="fixture")
            self.assertEqual(json.loads(ao("stats", "--json", "--brief", "--project", "Agent Ops"))["total"], 999)
            calls = (base / "transport").read_text().splitlines()
            self.assertEqual(len(calls), 1)
            self.assertIn("--brief", calls[0])


if __name__ == "__main__":
    unittest.main()
