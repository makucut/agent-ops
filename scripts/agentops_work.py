"""Read-only work summaries shared by the board and authority CLI."""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict

from agentops_web import BdClient, WebDataError, issue_parent, metadata_of, text

PHASES = ("Now", "Next", "Later")
STATES = ("open", "in_progress", "blocked", "deferred", "closed")


def project_key(value):
    name = text(value)
    return "agent-ops" if name.lower() in ("agent ops", "agent-ops") else name


def work_rows(issues):
    rows = {text(r.get("id")): r for r in issues if text(r.get("id"))}
    parents, children, blocks = {}, defaultdict(set), defaultdict(set)
    for key, row in rows.items():
        parent = issue_parent(row)
        for dep in row.get("dependencies") or []:
            if not isinstance(dep, dict):
                continue
            target = text(dep.get("depends_on_id") or dep.get("id"))
            kind = dep.get("type") or dep.get("dependency_type")
            if kind == "parent-child":
                parent = parent or target
            elif kind == "blocks" and target and rows.get(target, dep).get("status") != "closed":
                blocks[key].add(target)
        if parent and parent != key:
            parents[key] = parent
            children[parent].add(key)

    for key, row in rows.items():
        meta = metadata_of(row)
        current, seen, phase = key, set(), ""
        while current in rows and current not in seen:
            seen.add(current)
            phase = text(metadata_of(rows[current]).get("roadmap")).title()
            if phase in PHASES:
                break
            current = parents.get(current)
        status = text(row.get("status")) or "unknown"
        status = {"hooked": "in_progress", "pinned": "open"}.get(status, status)
        priority = str(row.get("priority", "")).strip().upper().removeprefix("P")
        sub = children[key]
        done = sum(rows[k].get("status") == "closed" for k in sub)
        yield row, dict(project=project_key(meta.get("project")), status=status,
                        priority="P" + priority if priority in ("0", "1", "2", "3", "4") else "unset",
                        roadmap=phase if phase in PHASES else "unset",
                        progress=f"{done}/{len(sub)}" if sub else "",
                        blockers=", ".join(sorted(blocks[key])))


def summary(issues, project=None):
    states, priorities = Counter(dict.fromkeys(STATES, 0)), Counter(dict.fromkeys(
        ["P0", "P1", "P2", "P3", "P4", "unset"], 0))
    ready = 0
    for row, item in work_rows(issues):
        if project is not None and item["project"] != project_key(project):
            continue
        status = item["status"]
        states[status if status in STATES else "unknown"] += 1
        if status != "closed":
            priorities[item["priority"]] += 1
        # A count alone cannot distinguish a parent link from an unresolved blocker.
        count = text(row.get("dependency_count"))
        incomplete = count.isdigit() and int(count) > len(row.get("dependencies") or [])
        if status == "open" and not item["blockers"] and not item["progress"] and not incomplete:
            ready += 1
    return dict(total=sum(states.values()), unclosed=sum(priorities.values()), **states,
                priority=dict(priorities), ready=ready)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="ao stats --brief", description="Count tasks; ready means open leaves without blockers.")
    parser.add_argument("--brief", action="store_true")
    parser.add_argument("--project", help="metadata.project; use ~ for unclassified")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        client = BdClient(cwd=os.getcwd())
        result = summary(client.list_issues(), "" if args.project == "~" else args.project)
    except WebDataError:
        sys.exit("stats: authority read failed")
    if args.json:
        print(json.dumps(result, separators=(",", ":")))
    else:
        priority = result.pop("priority")
        print(" ".join(f"{k}={v}" for k, v in result.items()),
              "| unclosed:", " ".join(f"{k}={v}" for k, v in priority.items()))
