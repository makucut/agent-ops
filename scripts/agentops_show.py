#!/usr/bin/env python3
"""Run bd show and redact raw session route fields from normal output."""

import json
import os
import re
import subprocess
import sys


SESSION_KEYS = {
    "coordinator_session",
    "worker_session",
    "reviewer_session",
    "session",
    "session_id",
}


def sanitize(value):
    if isinstance(value, dict):
        return {
            key: sanitize(child)
            for key, child in value.items()
            if key not in SESSION_KEYS
        }
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    return value


def sanitize_text(output):
    lines = []
    for line in output.splitlines(True):
        match = re.match(r"^(\s*)([A-Za-z0-9_]+)\s*:\s*(.*)$", line)
        if match and match.group(2) in SESSION_KEYS:
            lines.append("%s%s: [redacted]\n" % (match.group(1), match.group(2)))
            continue
        lines.append(line)
    return "".join(lines)


def main():
    bd = os.environ.get("AGENTOPS_BD_BIN", "bd")
    args = sys.argv[1:]
    if "--readonly" not in args:
        args = ["--readonly", *args]
    process = subprocess.run(
        [bd, *args],
        capture_output=True,
        text=True,
        check=False,
    )
    output = process.stdout
    if os.environ.get("AGENTOPS_REDACT_SESSIONS") == "0":
        sys.stdout.write(output)
        sys.stderr.write(process.stderr)
        return process.returncode
    try:
        value = json.loads(output)
    except ValueError:
        sys.stdout.write(sanitize_text(output))
    else:
        sys.stdout.write(json.dumps(sanitize(value), ensure_ascii=False))
        if output.endswith("\n"):
            sys.stdout.write("\n")
    sys.stderr.write(process.stderr)
    return process.returncode


if __name__ == "__main__":
    sys.exit(main())
