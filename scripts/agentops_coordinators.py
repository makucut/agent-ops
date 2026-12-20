#!/usr/bin/env python3
"""Read-only coordinator directory candidates from existing task records.

The directory is derived from human main tasks. It never selects a coordinator,
changes a route, or exposes protected session identifiers.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from typing import Any, Callable, Iterable

from agentops_brief import (
    MAX_AUTHORITY_INDEX_RECORDS,
    MAX_INDEX_ITEMS,
    MAX_PAGE_BYTES,
    BriefError,
    _json_size,
)

DIRECTORY_TEMPLATE_VERSION = "coordinator-directory-v1"
PARENT_TEMPLATE_VERSION = "coordinator-parent-v1"
MISSING_DUTY = "待补充"
DUTY_KEY = "coordinator_duty"
SCOPE_KEY = "coordinator_scope"
HANDOFF_KEY = "handoff"
MAX_TEXT_CHARS = 240
MAX_QUERY_CHARS = 200
TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class CoordinatorDirectoryPolicy:
    """Apply one role check and an optional project filter."""

    def __init__(
        self,
        allowed_projects: set[str] | None,
        actor_role: str = "coordinator",
        allowed_roles: set[str] | None = None,
    ) -> None:
        self.allowed_projects = (
            None if allowed_projects is None else set(allowed_projects)
        )
        self.allowed_roles = set(allowed_roles or {"coordinator"})
        self.actor_role = actor_role

    def check_role(self) -> None:
        if self.actor_role not in self.allowed_roles:
            raise BriefError("role is not authorized for the coordinator directory")

    def authorize(self, record: dict[str, Any]) -> bool:
        self.check_role()
        if self.allowed_projects is None:
            return True
        metadata = record.get("metadata") or {}
        if not isinstance(metadata, dict):
            metadata = {}
        project = record.get("project") or metadata.get("project")
        return isinstance(project, str) and project in self.allowed_projects


class CoordinatorDirectorySource:
    """Build bounded candidate pages through the existing read-only AO channel."""

    def __init__(
        self,
        policy: CoordinatorDirectoryPolicy,
        ao_bin: str | None = None,
        list_backend: Callable[[bool], list[dict[str, Any]]] | None = None,
        show_backend: Callable[[str], dict[str, Any] | list[dict[str, Any]]] | None = None,
        update_backend: Callable[[list[str]], dict[str, Any]] | None = None,
    ) -> None:
        self.policy = policy
        self.ao_bin = ao_bin or os.environ.get("AGENTOPS_AO_BIN", "ao")
        self.list_backend = list_backend
        self.show_backend = show_backend
        self.update_backend = update_backend
        self.metrics = {
            "authority_reads": 0,
            "backend_queries": 0,
            "authority_input_bytes": 0,
            "output_bytes": 0,
        }

    def read_directory(
        self,
        cursor: int = 0,
        expected_snapshot: str | None = None,
        include_closed: bool = False,
        query: str | None = None,
    ) -> dict[str, Any]:
        """Return one page of coordinator candidates without selecting one."""
        self.policy.check_role()
        if not isinstance(cursor, int) or cursor < 0:
            raise BriefError("invalid directory cursor")
        if cursor >= MAX_AUTHORITY_INDEX_RECORDS:
            raise BriefError("directory cursor is beyond the authority window")
        if query is not None:
            query = _validated_query(query)

        records, input_bytes = self._fetch_records(include_closed)
        candidates: list[dict[str, Any]] = []
        authorization_omitted = 0
        closed_omitted = 0
        for record in records:
            if not isinstance(record, dict):
                raise BriefError("directory returned an invalid record")
            if not self.policy.authorize(record):
                authorization_omitted += 1
                continue
            if not include_closed and str(record.get("status") or "").lower() == "closed":
                closed_omitted += 1
                continue
            candidate = _coordinator_candidate(record)
            if candidate is not None:
                candidates.append(candidate)
        if query is not None:
            candidates = [
                candidate for candidate in candidates if _matches(candidate, query)
            ]
        candidates.sort(key=lambda candidate: candidate["main_task"])
        candidates.sort(
            key=lambda candidate: str(candidate.get("updated_at", "")),
            reverse=True,
        )
        if cursor > len(candidates):
            raise BriefError("directory cursor is beyond the filtered result set")
        snapshot = _snapshot_key(self.policy, candidates, query)

        def response() -> dict[str, Any]:
            return {
                "template_version": DIRECTORY_TEMPLATE_VERSION,
                "query": query,
                "items": candidates[cursor : cursor + MAX_INDEX_ITEMS],
                "cursor": cursor + min(
                    MAX_INDEX_ITEMS, max(0, len(candidates) - cursor)
                ),
                "remaining": max(0, len(candidates) - cursor - MAX_INDEX_ITEMS),
                "authorization_omitted": authorization_omitted,
                "closed_omitted": closed_omitted,
                "snapshot": snapshot,
                "candidate_only": True,
                "notices": [
                    "Candidates are informational; specify the main task ID for any later inheritance."
                ],
                "limits": {
                    "items": MAX_INDEX_ITEMS,
                    "authority_records": MAX_AUTHORITY_INDEX_RECORDS,
                    "page_bytes": MAX_PAGE_BYTES,
                },
                "authority_window": {
                    "records": len(records),
                    "max_records": MAX_AUTHORITY_INDEX_RECORDS,
                    "truncated": len(records) >= MAX_AUTHORITY_INDEX_RECORDS,
                },
            }

        output = response()
        while output["items"] and _json_size(output) > MAX_PAGE_BYTES:
            output["items"].pop()
            output["cursor"] = cursor + len(output["items"])
            output["remaining"] = max(0, len(candidates) - output["cursor"])
        if _json_size(output) > MAX_PAGE_BYTES:
            raise BriefError("directory page exceeds the byte budget")
        if expected_snapshot is not None and expected_snapshot != snapshot:
            raise BriefError("directory snapshot changed; restart pagination")
        self.metrics["authority_reads"] += 1
        self.metrics["authority_input_bytes"] += input_bytes
        self.metrics["output_bytes"] += _json_size(output)
        return output

    def read_parent(self, task_id: str) -> dict[str, Any]:
        """Reverse lookup the human main candidate that owns a task."""
        _validate_task_id(task_id)
        record, child_bytes = self._fetch_record(task_id)
        if not self.policy.authorize(record):
            raise BriefError("task is outside the authorized project")
        metadata = _metadata(record)
        kind = _text(metadata.get("kind")).lower()
        parent_id = _text(metadata.get("parent") or record.get("parent"))
        if kind == "main":
            parent_id = _text(record.get("id") or record.get("task"))
        if not parent_id:
            raise BriefError("task has no parent main task")
        parent, parent_bytes = self._fetch_record(parent_id)
        if not self.policy.authorize(parent):
            raise BriefError("parent task is outside the authorized project")
        candidate = _coordinator_candidate(parent)
        notices = []
        if candidate is None:
            notices.append(
                "Parent has no registered human coordinator; no candidate is returned."
            )
        else:
            notices.append(
                "Candidate is informational; specify the main task ID for any later inheritance."
            )
        output = {
            "template_version": PARENT_TEMPLATE_VERSION,
            "task": _text(record.get("id") or record.get("task")),
            "parent_task": parent_id,
            "candidate": candidate,
            "candidate_only": True,
            "notices": notices,
        }
        self.metrics["authority_reads"] += 2
        self.metrics["authority_input_bytes"] += child_bytes + parent_bytes
        self.metrics["output_bytes"] += _json_size(output)
        return output

    def write_duty(
        self,
        task_id: str,
        duty: str | None = None,
        scope: str | None = None,
        handoff: str | None = None,
        unset_duty: bool = False,
        unset_scope: bool = False,
        unset_handoff: bool = False,
    ) -> dict[str, Any]:
        """Update optional coordinator text through the native metadata command."""
        _validate_task_id(task_id)
        actor = _require_actor()
        record, _ = self._fetch_record(task_id)
        if not self.policy.authorize(record):
            raise BriefError("task is outside the authorized project")
        metadata = _metadata(record)
        if _text(metadata.get("kind")).lower() != "main":
            raise BriefError("task is not a human main task")
        if _text(metadata.get("owner")).lower() != "human":
            raise BriefError("task is not a human main task")
        status = _text(record.get("status") or "unknown")
        if status.lower() == "closed":
            raise BriefError("closed task history cannot be updated")

        values: list[tuple[str, str]] = []
        unset: list[str] = []
        if duty is not None:
            values.append((DUTY_KEY, _validated_text(duty, "duty")))
        if scope is not None:
            values.append((SCOPE_KEY, _validated_text(scope, "scope")))
        if handoff is not None:
            values.append((HANDOFF_KEY, _validated_text(handoff, "handoff")))
        if unset_duty:
            unset.append(DUTY_KEY)
        if unset_scope:
            unset.append(SCOPE_KEY)
        if unset_handoff:
            unset.append(HANDOFF_KEY)
        if not values and not unset:
            raise BriefError("provide at least one duty field to update")

        command = [
            self.ao_bin,
            "update",
            task_id,
            "--actor",
            actor,
            "--if-status",
            status,
        ]
        for key, value in values:
            command.extend(("--set-metadata", "%s=%s" % (key, value)))
        for key in unset:
            command.extend(("--unset-metadata", key))

        if self.update_backend is not None:
            self.update_backend(command)
        else:
            process = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            if process.returncode != 0:
                raise BriefError("coordinator duty update failed")
        self.metrics["backend_queries"] += 1

        updated, _ = self._fetch_record(task_id)
        candidate = _coordinator_candidate(updated)
        return {
            "template_version": DIRECTORY_TEMPLATE_VERSION,
            "updated": True,
            "main_task": task_id,
            "candidate": candidate,
            "candidate_only": True,
            "notices": [
                "Optional fields only; coordinator identity and routes were not changed."
            ],
        }

    def _fetch_records(self, include_closed: bool) -> tuple[list[dict[str, Any]], int]:
        if self.list_backend is not None:
            records = self.list_backend(include_closed)
            if not isinstance(records, list):
                raise BriefError("directory returned invalid JSON")
            if len(records) > MAX_AUTHORITY_INDEX_RECORDS:
                raise BriefError("directory returned too many records")
            self.metrics["backend_queries"] += 1
            return records, _json_size(records)

        command = [
            self.ao_bin,
            "--readonly",
            "list",
            "--json",
            "--brief",
            "--sort",
            "updated",
            "--reverse",
            "--limit",
            str(MAX_AUTHORITY_INDEX_RECORDS),
            "--max-rows",
            str(MAX_AUTHORITY_INDEX_RECORDS),
        ]
        if self.policy.allowed_projects is not None:
            if len(self.policy.allowed_projects) != 1:
                raise BriefError("directory list requires at most one project filter")
            command.extend(
                (
                    "--metadata-field",
                    "project=%s" % next(iter(self.policy.allowed_projects)),
                )
            )
        if include_closed:
            command.append("--all")
        process = subprocess.run(
            command, capture_output=True, text=True, check=False
        )
        if process.returncode != 0:
            raise BriefError("directory read failed")
        try:
            records = json.loads(process.stdout)
        except json.JSONDecodeError:
            raise BriefError("directory returned invalid JSON")
        if not isinstance(records, list):
            raise BriefError("directory returned invalid JSON")
        if len(records) > MAX_AUTHORITY_INDEX_RECORDS:
            raise BriefError("directory returned too many records")
        self.metrics["backend_queries"] += 1
        return records, len(process.stdout.encode("utf-8"))

    def _fetch_record(self, task_id: str) -> tuple[dict[str, Any], int]:
        if self.show_backend is not None:
            record = self.show_backend(task_id)
            if isinstance(record, list):
                if len(record) != 1:
                    raise BriefError("directory show returned an invalid record count")
                record = record[0]
            if not isinstance(record, dict):
                raise BriefError("directory show returned invalid JSON")
            self.metrics["backend_queries"] += 1
            return record, _json_size(record)

        process = subprocess.run(
            [self.ao_bin, "--readonly", "show", task_id, "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        if process.returncode != 0:
            raise BriefError("directory task read failed")
        try:
            record = json.loads(process.stdout)
        except json.JSONDecodeError:
            raise BriefError("directory task read returned invalid JSON")
        if isinstance(record, list):
            if len(record) != 1:
                raise BriefError("directory show returned an invalid record count")
            record = record[0]
        if not isinstance(record, dict):
            raise BriefError("directory task read returned invalid JSON")
        self.metrics["backend_queries"] += 1
        return record, len(process.stdout.encode("utf-8"))


def _metadata(record: dict[str, Any]) -> dict[str, Any]:
    metadata = record.get("metadata") or {}
    return metadata if isinstance(metadata, dict) else {}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _clip(value: Any, limit: int = MAX_TEXT_CHARS) -> str:
    text = _text(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _require_actor() -> str:
    actor = _text(os.environ.get("AGENTOPS_ACTOR"))
    if not actor or re.fullmatch(r"[A-Za-z0-9._@-]+", actor) is None:
        raise BriefError("set AGENTOPS_ACTOR to a unique session ID")
    return actor


def _validated_text(value: str, field: str) -> str:
    value = _text(value)
    if not value:
        raise BriefError("%s must not be empty" % field)
    if len(value) > MAX_TEXT_CHARS:
        raise BriefError("%s is too long" % field)
    return value


def _validated_query(query: str) -> str:
    query = _text(query)
    if not query:
        raise BriefError("directory query must not be empty")
    if len(query) > MAX_QUERY_CHARS:
        raise BriefError("directory query is too long")
    return query


def _coordinator_candidate(record: dict[str, Any]) -> dict[str, Any] | None:
    metadata = _metadata(record)
    if _text(metadata.get("kind")).lower() != "main":
        return None
    if _text(metadata.get("owner")).lower() != "human":
        return None
    coordinator = _text(metadata.get("coordinator"))
    coordinator_actor = _text(metadata.get("coordinator_actor"))
    if not coordinator and not coordinator_actor:
        return None
    duty = _text(metadata.get("coordinator_duty") or metadata.get("duty"))
    if not duty:
        duty = MISSING_DUTY
    handoff = _text(metadata.get("handoff"))
    if not handoff:
        handoff = MISSING_DUTY
    return {
        "main_task": _text(record.get("id") or record.get("task")),
        "project": _text(record.get("project") or metadata.get("project") or "unknown"),
        "status": _text(record.get("status") or "unknown"),
        "updated_at": _text(record.get("updated_at") or "unknown"),
        "coordinator": coordinator or "unknown",
        "coordinator_actor": coordinator_actor or "unknown",
        "duty": _clip(duty),
        "scope": _clip(metadata.get("coordinator_scope")),
        "handoff": _clip(handoff),
        "title": _clip(record.get("title")),
        "registration": "registered" if coordinator and coordinator_actor else "incomplete",
        "candidate_only": True,
    }


def _matches(candidate: dict[str, Any], query: str) -> bool:
    haystack = " ".join(
        str(candidate.get(field, "")) for field in (
            "main_task", "project", "coordinator", "coordinator_actor",
            "duty", "scope", "handoff", "title",
        )
    ).casefold()
    return all(term in haystack for term in query.casefold().split())


def _snapshot_key(
    policy: CoordinatorDirectoryPolicy,
    candidates: Iterable[dict[str, Any]],
    query: str | None,
) -> str:
    material = {
        "role": policy.actor_role,
        "projects": sorted(policy.allowed_projects or []),
        "project_filter": policy.allowed_projects is not None,
        "query": query,
        "candidates": [
            {
                "main_task": str(candidate.get("main_task", "unknown")),
                "status": str(candidate.get("status", "unknown")),
                "updated_at": str(candidate.get("updated_at", "unknown")),
                "coordinator": str(candidate.get("coordinator", "unknown")),
                "coordinator_actor": str(candidate.get("coordinator_actor", "unknown")),
                "duty": str(candidate.get("duty", "unknown")),
                "scope": str(candidate.get("scope", "unknown")),
                "handoff": str(candidate.get("handoff", "unknown")),
            }
            for candidate in candidates
        ],
    }
    canonical = json.dumps(
        material, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_task_id(task_id: str) -> None:
    if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
        raise BriefError("invalid task id")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read bounded coordinator directory candidates"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    directory = subparsers.add_parser("list", help="list coordinator candidates")
    directory.add_argument("--project")
    directory.add_argument("--query")
    directory.add_argument("--cursor", type=int, default=0)
    directory.add_argument("--snapshot")
    directory.add_argument("--include-closed", action="store_true")
    directory.add_argument("--role", default="coordinator")

    find = subparsers.add_parser("find", help="find candidates by duty or name")
    find.add_argument("--project")
    find.add_argument("--query", required=True)
    find.add_argument("--cursor", type=int, default=0)
    find.add_argument("--snapshot")
    find.add_argument("--include-closed", action="store_true")
    find.add_argument("--role", default="coordinator")

    parent = subparsers.add_parser("parent", help="reverse lookup a task parent")
    parent.add_argument("--project")
    parent.add_argument("--task", required=True)
    parent.add_argument("--role", default="coordinator")

    duty = subparsers.add_parser(
        "duty", help="update optional coordinator duty metadata"
    )
    duty.add_argument("task_id")
    duty.add_argument("--duty")
    duty.add_argument("--scope")
    duty.add_argument("--handoff")
    duty.add_argument("--unset-duty", action="store_true")
    duty.add_argument("--unset-scope", action="store_true")
    duty.add_argument("--unset-handoff", action="store_true")

    args = parser.parse_args()
    requested_project = getattr(args, "project", None)
    projects = None if not requested_project else {requested_project}
    policy = CoordinatorDirectoryPolicy(
        projects, actor_role=getattr(args, "role", "coordinator")
    )
    source = CoordinatorDirectorySource(
        policy, ao_bin=os.environ.get("AGENTOPS_AO_BIN", "ao")
    )
    try:
        if args.command in ("list", "find"):
            query = args.query
            if args.command == "find" and not _text(query):
                raise BriefError("directory query must not be empty")
            output = source.read_directory(
                cursor=args.cursor,
                expected_snapshot=args.snapshot,
                include_closed=args.include_closed,
                query=query,
            )
        elif args.command == "duty":
            output = source.write_duty(
                args.task_id,
                duty=args.duty,
                scope=args.scope,
                handoff=args.handoff,
                unset_duty=args.unset_duty,
                unset_scope=args.unset_scope,
                unset_handoff=args.unset_handoff,
            )
        else:
            output = source.read_parent(args.task)
    except BriefError as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(output, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
