#!/usr/bin/env python3
"""Print diagnostics for suspected handoff result text before submission."""

from __future__ import annotations

import re
import sys

FENCED_RESULT = re.compile(
    r"```handoff(?P<separator>[ \t-]+)result[ \t]*\n(?P<body>.*?)```",
    re.IGNORECASE | re.DOTALL,
)
SUSPECTED_RESULT = re.compile(
    r"(?im)^[ \t]*(```)?handoff(?P<separator>[ \t-]+)result\b",
)
REQUIRED = ("task", "actor", "status", "files", "cmd", "notes")
SHA = re.compile(r"^[0-9a-f]{7,64}$", re.IGNORECASE)


def fields_from(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip().lower()] = value.strip()
    return fields


def advise(messages: list[str]) -> int:
    """Print format diagnostics without claiming acceptance or success."""
    print("Agent Ops handoff result diagnostic:", file=sys.stderr)
    for message in messages:
        print("- %s" % message, file=sys.stderr)
    print(
        "Use a fenced block:\n"
        "```handoff result\n"
        "task: <issue-id>\n"
        "actor: <visible-worker>\n"
        "status: ok\n"
        "sha: <pure-hash-or-omit>\n"
        "files: <changed-files>\n"
        "cmd: <command> | rc=0\n"
        "notes: <short-result>\n"
        "```",
        file=sys.stderr,
    )
    print(
        "The comment will be submitted unchanged; this diagnostic does not "
        "mark acceptance or success.",
        file=sys.stderr,
    )
    print(
        "Fix the fields and retry, or use ao task comment <task-id> --stdin "
        "--force to bypass this advisory.",
        file=sys.stderr,
    )
    return 0


def check(text: str) -> int:
    suspected = SUSPECTED_RESULT.search(text)
    if suspected is None:
        return 0
    match = FENCED_RESULT.search(text)
    if match is None:
        body = text[suspected.end():]
        fields = fields_from(body)
        messages = ["wrap the result in a fenced handoff result block"]
    else:
        fields = fields_from(match.group("body"))
        messages = []
    if "-" in suspected.group("separator"):
        messages.append("use spaces between handoff and result")
    missing = [field for field in REQUIRED if not fields.get(field, "").strip()]
    if missing:
        messages.append("missing fields: %s" % ", ".join(missing))
    if fields.get("status", "").lower() != "ok":
        messages.append("status must be ok for a completed result")
    if "command" in fields and not fields.get("cmd"):
        messages.append("use cmd, not command")
    if fields.get("cmd") and "rc=" not in fields["cmd"].lower():
        messages.append("cmd must include rc=")
    sha = fields.get("sha")
    if sha and not SHA.fullmatch(sha):
        messages.append("sha must be a pure 7-64 character hash, or omit it")
    if messages:
        return advise(messages)
    return 0


def main() -> int:
    try:
        text = sys.stdin.read()
    except OSError as error:
        print("Agent Ops handoff result check failed: %s" % error, file=sys.stderr)
        return 2
    return check(text)


if __name__ == "__main__":
    sys.exit(main())
