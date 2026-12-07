#!/usr/bin/env bash
set -euo pipefail

ROOT=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd)

python3 - "$ROOT" <<'PY'
import importlib.util
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("tasks_view", root / "scripts/tasks_view.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

issues = []
for index in range(12):
    issues.append({
        "id": "todo-%02d" % index,
        "external_ref": "",
        "title": "todo %02d" % index,
        "status": "open",
        "updated_at": "2026-12-07T04:%02d:00Z" % index,
        "assignee": "",
        "metadata": {"owner": "human", "worker": "old/worker@host"},
    })
issues.extend([
    {
        "id": "active-1",
        "external_ref": "",
        "title": "active work",
        "status": "in_progress",
        "updated_at": "2026-12-07T03:00:00Z",
        "assignee": "actor",
        "metadata": {
            "kind": "main",
            "owner": "human",
            "coordinator": "gpt-5/codex@server.local",
            "worker": "gpt-5/codex@server.local",
        },
    },
    {
        "id": "blocked-1",
        "external_ref": "",
        "title": "blocked work",
        "status": "blocked",
        "updated_at": "2026-12-07T02:00:00Z",
        "assignee": "actor",
        "metadata": {
            "kind": "subtask",
            "owner": "gpt-5/codex@server.local",
            "parent": "active-1",
            "worker": "deepseek-flash/codex@client-a.local",
        },
    },
    {
        "id": "private-1",
        "external_ref": "",
        "title": "private model work",
        "status": "in_progress",
        "updated_at": "2026-12-07T04:30:00Z",
        "assignee": "private-actor",
        "metadata": {
            "kind": "private",
            "owner": "deepseek-flash/opencode@client-b.local",
            "worker": "deepseek-flash/opencode@client-b.local",
        },
    },
    {
        "id": "private-2",
        "external_ref": "",
        "title": "private model record",
        "status": "open",
        "updated_at": "2026-12-07T04:20:00Z",
        "assignee": "private-actor",
        "metadata": {
            "kind": "private",
            "owner": "deepseek-flash/opencode@client-b.local",
            "worker": "deepseek-flash/opencode@client-b.local",
        },
    },
])
for index in range(7):
    issues.append({
        "id": "closed-%02d" % index,
        "external_ref": "",
        "title": "closed %02d" % index,
        "status": "closed",
        "updated_at": "2026-12-07T01:%02d:00Z" % index,
        "closed_at": "2026-12-07T01:%02d:00Z" % index,
        "assignee": "actor",
        "metadata": {"owner": "human", "worker": "gpt-5/codex@server.local"},
    })

text = module.render(issues)
rows = [line for line in text.splitlines() if line.startswith("| ") and not line.startswith("| ID")]
active_rows = [
    row for row in rows
    if "active work" in row or "blocked work" in row or "private model work" in row
]
todo_rows = [row for row in rows if "| todo " in row]
closed_rows = [row for row in rows if "closed " in row]

assert len(active_rows) == 3, active_rows
assert len(todo_rows) == module.RECENT_TODO, todo_rows
assert len(closed_rows) == module.RECENT_CLOSED, closed_rows
assert "old/worker@host" not in text
assert "gpt-5/codex@server.local" in text
assert "deepseek-flash/codex@client-a.local" in text
assert "deepseek-flash/opencode@client-b.local" in text
assert "| active work | main |" in text
assert "| blocked work | subtask |" in text
assert "| private model work | private |" in text
assert "| private model record | private |" in text
assert module.kind_of({"metadata": {"parent": "ao-parent"}}) == "subtask"
assert module.kind_of({"metadata": {"kind": "task", "parent": "ao-parent"}}) == "task"
assert module.kind_of({"metadata": {"kind": "private"}}) == "private"
assert module.kind_of({"metadata": {}}) == "task"

def section(heading):
    return text.split("## " + heading, 1)[1].split("\n## ", 1)[0]

human_heading = "## human"
assert text.count(human_heading) == 1
human_section = section("human")
assert "active work" in human_section
assert "todo 11" in human_section
assert human_section.index("active work") < human_section.index("todo 11")

coordinator_heading = "## gpt-5/codex@server.local"
assert text.count(coordinator_heading) == 1
coordinator_section = section("gpt-5/codex@server.local")
assert "blocked work" in coordinator_section

private_heading = "## deepseek-flash/opencode@client-b.local"
assert text.count(private_heading) == 1
private_section = section("deepseek-flash/opencode@client-b.local")
assert "private model work" in private_section
assert "private model record" in private_section
assert private_section.index("private model work") < private_section.index(
    "private model record"
)
assert "5 older todo issue(s) omitted" in text
assert "2 closed issue(s) omitted" in text
PY

echo "tasks_view_cases: PASS=1 FAIL=0"
