#!/usr/bin/env python3
"""Read declared roles, active tasks and blockers using only the installed ao CLI."""
import argparse
import json
import re
import subprocess
from collections import defaultdict


def read(*args):
    process = subprocess.run(["ao", *args], stdout=subprocess.PIPE, text=True)
    if process.returncode:
        raise SystemExit(process.returncode)
    data = json.loads(process.stdout)
    if not isinstance(data.get("items"), list):
        raise SystemExit("Missing AO items. No overview produced.")
    return data


def label(value):
    value = " ".join(str(value or "").split())
    if re.search(r"(?i)ses_|(?:rt|nt|rr)_\w+|[a-f0-9]{8}-[a-f0-9-]{27,}|password|secret|token|bearer|api.?key|sk-", value):
        return "[redacted]"
    return value[:72]


def overview(role=None):
    roles = {r["role"]: r.get("client") for r in read("role", "list")["items"]}
    tasks = defaultdict(dict)
    for status in ("blocked", "in_progress"):
        offset = 0
        while True:
            result = read("task", "list", "--status", status, "--limit", "100", "--offset", str(offset))
            for task in result["items"]:
                worker = task.get("workerRole") or task.get("assignee") or "unassigned"
                if not role or worker == role:
                    tasks[worker].setdefault(task["id"], dict(
                        task=label(task["id"]), status=status, project=label(task.get("project")),
                        title=label(task.get("title"))))
            following = result.get("next_offset")
            if following is None:
                break
            if following <= offset:
                raise SystemExit("Invalid AO page offset")
            offset = following
    return [dict(role=label(key), declared=key in roles, client=label(roles.get(key)),
                 work=list(tasks[key].values())) for key in sorted(set(roles) | set(tasks))
            if not role or role == key]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role")
    args = parser.parse_args()
    print(json.dumps(overview(args.role), ensure_ascii=False, separators=(",", ":")))
