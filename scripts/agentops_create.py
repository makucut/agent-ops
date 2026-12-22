#!/usr/bin/env python3
"""Add optional ownerRole and workerRole metadata to a Beads create command."""

import argparse
import json
import os
import subprocess
import sys


ROOT = os.environ.get("AGENTOPS_DATA_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BD = os.environ.get("AGENTOPS_BD_BIN", "bd")


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--owner-role")
    parser.add_argument("--worker-role")
    parser.add_argument("--project")
    known, passthrough = parser.parse_known_args(raw)
    if bool(known.owner_role) != bool(known.worker_role):
        print("ao create: --owner-role and --worker-role must be supplied together", file=sys.stderr)
        return 2
    command = [BD, *passthrough]
    if known.owner_role:
        if "--metadata" in passthrough or any(item.startswith("--metadata=") for item in passthrough):
            print("ao create: --metadata cannot be combined with role metadata", file=sys.stderr)
            return 2
        metadata = json.dumps(
            {
                "ownerRole": known.owner_role.lower(),
                "workerRole": known.worker_role.lower(),
                "private": known.owner_role.lower() == known.worker_role.lower(),
                **({"project": known.project} if known.project else {}),
            },
            separators=(",", ":"),
        )
        command.extend(("--metadata", metadata))
    elif known.project:
        metadata = json.dumps({"project": known.project}, separators=(",", ":"))
        command.extend(("--metadata", metadata))
    actor = os.environ.get("AGENTOPS_ACTOR", "")
    if actor:
        command.extend(("--actor", actor))
    process = subprocess.run(command, cwd=ROOT, check=False)
    return process.returncode


if __name__ == "__main__":
    raise SystemExit(main())
