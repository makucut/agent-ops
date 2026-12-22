#!/usr/bin/env python3
"""Authorization-aware, bounded task briefs for coordinator-facing reads.

The ``ao brief`` surface renders bounded task, result, handoff, and conversation
summaries for local and authority-backed reads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from agentops_web import metadata_of
from typing import Any, Iterable

MAX_ITEMS = 10
MAX_INDEX_ITEMS = 50
MAX_AUTHORITY_INDEX_RECORDS = MAX_INDEX_ITEMS * 2
MAX_PAGE_BYTES = 8 * 1024
MAX_ITEM_BYTES = 2 * 1024
MAX_TITLE_CHARS = 160
MAX_SOURCE_CHUNK_BYTES = 7 * 1024
BRIEF_TEMPLATE_VERSION = "coordinator-brief-v1"
RESULT_TEMPLATE_VERSION = "result-brief-v1"
INDEX_TEMPLATE_VERSION = "recent-index-v1"
HANDOFF_TEMPLATE_VERSION = "handoff-summary-v1"
CONVERSATION_TEMPLATE_VERSION = "conversation-summary-v1"
DEFAULT_GEMINI_MODEL = "gemini-flash-lite"


class BriefError(Exception):
    """A short, safe error that never echoes the rejected record."""


class BriefPolicy:
    """A minimal role and project authorization check."""

    def __init__(
        self,
        allowed_projects: set[str],
        allowed_roles: set[str] | None = None,
        actor_role: str = "coordinator",
    ) -> None:
        self.allowed_projects = set(allowed_projects)
        self.allowed_roles = set(allowed_roles or {"coordinator"})
        self.actor_role = actor_role

    def check_role(self) -> None:
        if self.actor_role not in self.allowed_roles:
            raise BriefError("role is not authorized for coordinator briefs")

    def authorize(self, record: dict[str, Any]) -> bool:
        self.check_role()
        project = record.get("project")
        return isinstance(project, str) and project in self.allowed_projects

    def revoke(self) -> None:
        self.allowed_roles.clear()
        self.allowed_projects.clear()


class CoordinatorBriefReader:
    """Render safe task pages after authorization and before model exposure."""

    def __init__(self, policy: BriefPolicy) -> None:
        self.policy = policy
        self.metrics = {
            "reads": 0,
            "input_bytes": 0,
            "output_bytes": 0,
        }

    def read_page(
        self,
        tasks: Iterable[dict[str, Any]],
        cursor: int = 0,
        include_closed: bool = False,
    ) -> dict[str, Any]:
        self.policy.check_role()
        if not isinstance(cursor, int) or cursor < 0:
            raise BriefError("invalid cursor")
        visible: list[dict[str, Any]] = []
        authorization_omitted = 0
        closed_omitted = 0
        for task in tasks:
            if not isinstance(task, dict):
                raise BriefError("invalid task object")
            if not self.policy.authorize(task):
                authorization_omitted += 1
                continue
            if not include_closed and str(task.get("status", "")).lower() == "closed":
                closed_omitted += 1
                continue
            visible.append(task)
        visible.sort(key=lambda task: str(task.get("task", "")))
        if cursor > len(visible):
            raise BriefError("cursor is beyond the filtered result set")
        selected = visible[cursor : cursor + MAX_ITEMS]
        while selected and _page_size(selected) > MAX_PAGE_BYTES:
            selected.pop()
        rendered = [_task_brief(task) for task in selected]
        response = {
            "template_version": BRIEF_TEMPLATE_VERSION,
            "items": rendered,
            "cursor": cursor + len(selected),
            "remaining": max(0, len(visible) - cursor - len(selected)),
            "authorization_omitted": authorization_omitted,
            "closed_omitted": closed_omitted,
            "notices": _page_notices(rendered),
            "limits": {
                "items": MAX_ITEMS,
                "page_bytes": MAX_PAGE_BYTES,
                "item_bytes": MAX_ITEM_BYTES,
            },
        }
        if _json_size(response) > MAX_PAGE_BYTES:
            raise BriefError("page envelope exceeds the byte budget")
        self.metrics["reads"] += 1
        if isinstance(tasks, list):
            self.metrics["input_bytes"] += _json_size(tasks)
        self.metrics["output_bytes"] += _json_size(response)
        return response

    def read_recent_index(
        self,
        tasks: Iterable[dict[str, Any]],
        cursor: int = 0,
        expected_snapshot: str | None = None,
    ) -> dict[str, Any]:
        """Return a lightweight, recent-first index page.

        The snapshot key binds pagination to the authorized view. A concurrent
        update changes the key and requires pagination to restart.
        """
        self.policy.check_role()
        if not isinstance(cursor, int) or cursor < 0:
            raise BriefError("invalid index cursor")
        visible: list[dict[str, Any]] = []
        authorization_omitted = 0
        for task in tasks:
            if not isinstance(task, dict):
                raise BriefError("invalid index object")
            if self.policy.authorize(task):
                visible.append(task)
            else:
                authorization_omitted += 1
        visible.sort(key=lambda task: str(task.get("task", "")))
        visible.sort(
            key=lambda task: str(task.get("updated_at", "")),
            reverse=True,
        )
        if cursor > len(visible):
            raise BriefError("index cursor is beyond the filtered result set")
        snapshot = _index_snapshot_key(self.policy, visible)
        if expected_snapshot is not None and expected_snapshot != snapshot:
            raise BriefError("index snapshot changed; restart pagination")
        selected = visible[cursor : cursor + MAX_INDEX_ITEMS]
        rendered = [_index_brief(task) for task in selected]

        def index_response() -> dict[str, Any]:
            return {
                "template_version": INDEX_TEMPLATE_VERSION,
                "items": rendered,
                "cursor": cursor + len(rendered),
                "remaining": max(0, len(visible) - cursor - len(rendered)),
                "authorization_omitted": authorization_omitted,
                "snapshot": snapshot,
                "limits": {
                    "items": MAX_INDEX_ITEMS,
                    "page_bytes": MAX_PAGE_BYTES,
                    "title_chars": MAX_TITLE_CHARS,
                },
            }

        response = index_response()
        while rendered and _json_size(response) > MAX_PAGE_BYTES:
            rendered.pop()
            selected.pop()
            response = index_response()
        self.metrics["reads"] += 1
        if isinstance(tasks, list):
            self.metrics["input_bytes"] += _json_size(tasks)
        self.metrics["output_bytes"] += _json_size(response)
        return response

    def read_detail(self, task: dict[str, Any]) -> dict[str, Any]:
        self.policy.check_role()
        if not isinstance(task, dict) or not self.policy.authorize(task):
            raise BriefError("task is not authorized")
        response = _task_brief(task)
        self.metrics["reads"] += 1
        self.metrics["input_bytes"] += _json_size(task)
        self.metrics["output_bytes"] += _json_size(response)
        return response

    def read_events(
        self, events: Iterable[dict[str, Any]], cursor: int = 0
    ) -> dict[str, Any]:
        self.policy.check_role()
        if not isinstance(cursor, int) or cursor < 0:
            raise BriefError("invalid cursor")
        visible: list[dict[str, Any]] = []
        for event in events:
            if not isinstance(event, dict) or not self.policy.authorize(event):
                raise BriefError("event is not authorized")
            visible.append(event)
        visible.sort(key=lambda event: event.get("event", ""))
        if cursor > len(visible):
            raise BriefError("cursor is beyond the event set")
        selected = visible[cursor : cursor + MAX_ITEMS]
        while selected and _page_size(selected) > MAX_PAGE_BYTES:
            selected.pop()
        rendered = [_event_brief(event) for event in selected]
        response = {
            "template_version": BRIEF_TEMPLATE_VERSION,
            "events": rendered,
            "cursor": cursor + len(selected),
            "remaining": max(0, len(visible) - cursor - len(selected)),
            "notices": _event_notices(rendered),
            "limits": {
                "items": MAX_ITEMS,
                "page_bytes": MAX_PAGE_BYTES,
                "item_bytes": MAX_ITEM_BYTES,
            },
        }
        if _json_size(response) > MAX_PAGE_BYTES:
            raise BriefError("event page exceeds the byte budget")
        self.metrics["reads"] += 1
        if isinstance(events, list):
            self.metrics["input_bytes"] += _json_size(events)
        self.metrics["output_bytes"] += _json_size(response)
        return response

    def read_error(self, error: BaseException | str) -> dict[str, Any]:
        self.policy.check_role()
        return {
            "error": "bounded_read_failed",
            "advice": "narrow the request and retry with the cursor",
        }


class AuthorityBriefSource:
    """Fetch one exact task through the existing read-only AO channel."""

    TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

    def __init__(
        self,
        policy: BriefPolicy,
        ao_bin: str | None = None,
        backend=None,
        comments_backend=None,
        list_backend=None,
    ) -> None:
        self.policy = policy
        self.reader = CoordinatorBriefReader(policy)
        self.ao_bin = ao_bin or os.environ.get("AGENTOPS_AO_BIN", "ao")
        self.backend = backend
        self.comments_backend = comments_backend
        self.list_backend = list_backend
        self.metrics = {
            "authority_reads": 0,
            "backend_queries": 0,
            "authority_input_bytes": 0,
            "output_bytes": 0,
            "model_input_bytes": 0,
        }

    def read_task(self, task_id: str) -> dict[str, Any]:
        self._validate_task_id(task_id)
        record, input_bytes = self._fetch_show(task_id)
        comments, _ = self._fetch_comments(task_id)
        task = self._authority_task(record, comments)
        if not self.policy.authorize(task):
            raise BriefError("task is outside the authorized project")
        output = self.reader.read_detail(task)
        self.metrics["authority_reads"] += 1
        self.metrics["authority_input_bytes"] += input_bytes
        self.metrics["output_bytes"] += _json_size(output)
        return output

    def read_events(self, task_id: str, cursor: int = 0) -> dict[str, Any]:
        self._validate_task_id(task_id)
        record, input_bytes = self._fetch_show(task_id)
        comments, comment_bytes = self._fetch_comments(task_id)
        task = self._authority_task(record, comments)
        if not self.policy.authorize(task):
            raise BriefError("task is outside the authorized project")
        events = self._authority_events(record, comments)
        output = self.reader.read_events(events, cursor)
        self.metrics["authority_reads"] += 1
        self.metrics["authority_input_bytes"] += input_bytes + comment_bytes
        self.metrics["output_bytes"] += _json_size(output)
        return output

    def read_index(
        self,
        cursor: int = 0,
        expected_snapshot: str | None = None,
        include_closed: bool = False,
    ) -> dict[str, Any]:
        """Return a bounded recent index for the authorized project.

        The authority query is filtered by project and capped at two 50-row
        pages before any local rendering. The default view omits closed tasks;
        ``include_closed`` requests the recent retrospective view.
        """
        self.policy.check_role()
        if not isinstance(cursor, int) or cursor < 0:
            raise BriefError("invalid authority index cursor")
        if cursor >= MAX_AUTHORITY_INDEX_RECORDS:
            raise BriefError("index cursor is beyond the authority window")
        records, input_bytes = self._fetch_index(include_closed)
        tasks = self._authority_index_tasks(records, include_closed)
        output = self.reader.read_recent_index(tasks, cursor, expected_snapshot)
        output["authority_window"] = {
            "records": len(records),
            "max_records": MAX_AUTHORITY_INDEX_RECORDS,
            "truncated": len(records) >= MAX_AUTHORITY_INDEX_RECORDS,
        }
        if _json_size(output) > MAX_PAGE_BYTES:
            raise BriefError("authority index exceeds the byte budget")
        self.metrics["authority_reads"] += 1
        self.metrics["authority_input_bytes"] += input_bytes
        self.metrics["output_bytes"] += _json_size(output)
        return output

    def read_page(self, tasks: list[dict[str, Any]], cursor: int = 0) -> dict[str, Any]:
        return self.reader.read_page(tasks, cursor)

    def _fetch_index(self, include_closed: bool) -> tuple[list[dict[str, Any]], int]:
        if len(self.policy.allowed_projects) != 1:
            raise BriefError("authority index requires one authorized project")
        if self.list_backend is not None:
            records = self.list_backend(include_closed)
            if not isinstance(records, list):
                raise BriefError("authority index returned invalid JSON")
            if len(records) > MAX_AUTHORITY_INDEX_RECORDS:
                raise BriefError("authority index returned too many records")
            self.metrics["backend_queries"] += 1
            return records, _json_size(records)
        command = [
            self.ao_bin,
            "--readonly",
            "list",
            "--json",
            "--brief",
            "--metadata-field",
            "project=%s" % next(iter(self.policy.allowed_projects)),
            "--sort",
            "updated",
            "--reverse",
            "--limit",
            str(MAX_AUTHORITY_INDEX_RECORDS),
            "--max-rows",
            str(MAX_AUTHORITY_INDEX_RECORDS),
        ]
        if include_closed:
            command.append("--all")
        process = subprocess.run(command, capture_output=True, text=True, check=False)
        if process.returncode != 0:
            raise BriefError("authority index read failed")
        try:
            records = json.loads(process.stdout)
        except json.JSONDecodeError:
            raise BriefError("authority index returned invalid JSON")
        if not isinstance(records, list):
            raise BriefError("authority index returned invalid JSON")
        if len(records) > MAX_AUTHORITY_INDEX_RECORDS:
            raise BriefError("authority index returned too many records")
        self.metrics["backend_queries"] += 1
        return records, len(process.stdout.encode("utf-8"))

    def _authority_index_tasks(
        self, records: list[dict[str, Any]], include_closed: bool
    ) -> list[dict[str, Any]]:
        tasks: list[dict[str, Any]] = []
        for record in records:
            if not isinstance(record, dict):
                raise BriefError("authority index returned an invalid record")
            metadata = metadata_of(record)
            if not isinstance(metadata, dict):
                metadata = {}
            status = str(record.get("status") or "unknown")
            if not include_closed and status.lower() == "closed":
                continue
            tasks.append(
                {
                    "task": str(record.get("id") or record.get("task") or "unknown"),
                    "project": str(
                        record.get("project") or metadata.get("project") or "unknown"
                    ),
                    "status": status,
                    "title": str(record.get("title") or ""),
                    "updated_at": str(record.get("updated_at") or ""),
                }
            )
        return tasks

    def _validate_task_id(self, task_id: str) -> None:
        if not isinstance(task_id, str) or not self.TASK_ID.fullmatch(task_id):
            raise BriefError("invalid task id")

    def _fetch_show(self, task_id: str) -> tuple[dict[str, Any], int]:
        if self.backend is not None:
            record = self.backend(task_id)
            return _single_record(record, "show"), _json_size(record)
        process = subprocess.run(
            [self.ao_bin, "--readonly", "show", task_id, "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        if process.returncode != 0:
            raise BriefError("authority task read failed")
        try:
            record = json.loads(process.stdout)
        except json.JSONDecodeError:
            raise BriefError("authority task read returned invalid JSON")
        self.metrics["backend_queries"] += 1
        return _single_record(record, "show"), len(process.stdout.encode("utf-8"))

    def _fetch_comments(self, task_id: str) -> tuple[list[dict[str, Any]], int]:
        if self.comments_backend is not None:
            comments = self.comments_backend(task_id)
            if not isinstance(comments, list):
                raise BriefError("authority comments returned invalid JSON")
            return comments, _json_size(comments)
        process = subprocess.run(
            [self.ao_bin, "--readonly", "comments", task_id, "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        if process.returncode != 0:
            raise BriefError("authority comment read failed")
        try:
            comments = json.loads(process.stdout)
        except json.JSONDecodeError:
            raise BriefError("authority comment read returned invalid JSON")
        if not isinstance(comments, list):
            raise BriefError("authority comments returned invalid JSON")
        self.metrics["backend_queries"] += 1
        return comments, len(process.stdout.encode("utf-8"))

    def _authority_task(
        self, record: dict[str, Any], comments: list[dict[str, Any]]
    ) -> dict[str, Any]:
        metadata = metadata_of(record)
        if not isinstance(metadata, dict):
            metadata = {}
        result = _latest_handoff_result(comments)
        latest = _comment_text(comments[-1]) if comments else ""
        project = record.get("project") or metadata.get("project")
        return {
            "task": str(record.get("id") or record.get("task") or "unknown"),
            "project": str(project or "unknown"),
            "status": str(record.get("status") or "unknown"),
            "revision": str(record.get("revision") or "unknown"),
            "version": str(metadata.get("version") or "authority-v1"),
            "authorization": str(
                metadata.get("authorization") or "existing ao read-only channel"
            ),
            "sha": str(result.get("sha") or "unknown"),
            "rc": result.get("rc", "unknown"),
            "blocked": bool(result.get("blocked", False)),
            "result_ready": bool(result),
            "instruction": _clip(latest, 320),
            "evidence": _clip(str(result.get("files") or "unknown"), 240),
            "dependencies": [],
        }

    def _authority_events(
        self, record: dict[str, Any], comments: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        metadata = metadata_of(record)
        project = record.get("project") or metadata.get("project")
        task_id = str(record.get("id") or record.get("task") or "unknown")
        events = []
        for index, comment in enumerate(comments):
            text = _comment_text(comment)
            events.append(
                {
                    "project": str(project or "unknown"),
                    "task": task_id,
                    "event": index,
                    "kind": "result" if "handoff result" in text else "comment",
                    "actor": str(comment.get("author") or "unknown"),
                    "blocked": "blocked" in text.lower(),
                    "message": text,
                }
            )
        return events


def _single_record(value: Any, operation: str) -> dict[str, Any]:
    if isinstance(value, list):
        if len(value) != 1:
            raise BriefError("authority %s returned an invalid record count" % operation)
        value = value[0]
    if not isinstance(value, dict):
        raise BriefError("authority %s returned invalid JSON" % operation)
    return value


def _comment_text(comment: Any) -> str:
    if not isinstance(comment, dict):
        return ""
    return str(comment.get("text") or comment.get("body") or "")


def _latest_handoff_result(comments: list[dict[str, Any]]) -> dict[str, Any]:
    for comment in reversed(comments):
        text = _comment_text(comment)
        if "handoff result" not in text:
            continue
        fields: dict[str, str] = {}
        for line in text.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            key = key.strip().lower().replace(" ", "_")
            if key in {"task", "actor", "status", "sha", "files", "command", "evidence"}:
                fields[key] = value.strip()
        rc_match = re.search(r"rc=([0-9]+)", text)
        if rc_match:
            fields["rc"] = rc_match.group(1)
        fields["blocked"] = fields.get("status", "").lower() == "blocked"
        return fields
    return {}


class ResultBriefStore:
    """Build and reuse one deterministic brief for each result identity."""

    REQUIRED_FIELDS = (
        "task",
        "project",
        "result_number",
        "authorization",
        "actor",
        "status",
        "sha",
        "rc",
        "evidence",
        "risks",
        "notes",
    )

    def __init__(self, policy: BriefPolicy) -> None:
        self.policy = policy
        self._cache: dict[tuple[str, int, str, str], dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.metrics = {
            "generations": 0,
            "hits": 0,
            "reads": 0,
            "writes": 0,
            "model_calls": 0,
            "input_bytes": 0,
            "output_bytes": 0,
        }

    def put(self, result: dict[str, Any]) -> dict[str, Any]:
        self.policy.check_role()
        if not isinstance(result, dict):
            raise BriefError("invalid result object")
        missing = [
            field
            for field in self.REQUIRED_FIELDS
            if result.get(field) is None
            or (isinstance(result.get(field), str) and not result[field].strip())
        ]
        if missing:
            raise BriefError(
                "result is missing or empty required fields: %s"
                % ", ".join(missing)
            )
        if not isinstance(result.get("result_number"), int) or result["result_number"] < 1:
            raise BriefError("result number must be a positive integer")
        if not self.policy.authorize(result):
            raise BriefError("result is not authorized")
        key = self._key(result)
        digest = _content_digest(result)
        self.metrics["input_bytes"] += _json_size(result)
        with self._lock:
            existing = self._cache.get(key)
            if existing is not None:
                if existing["content_sha256"] != digest:
                    raise BriefError("result number changed; use the next result number")
                self.metrics["reads"] += 1
                self.metrics["hits"] += 1
                brief = existing
            else:
                brief = _result_brief(result, digest)
                self._cache[key] = brief
                self.metrics["generations"] += 1
                self.metrics["writes"] += 1
        self.metrics["output_bytes"] += _json_size(brief)
        return brief

    def get(
        self,
        task: str,
        result_number: int,
        authorization: str,
        source_result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.policy.check_role()
        if source_result is None:
            raise BriefError("cached result is missing and no source was supplied")
        if (
            source_result.get("task") != task
            or source_result.get("result_number") != result_number
            or source_result.get("authorization") != authorization
        ):
            raise BriefError("source result does not match the requested brief")
        return self.put(source_result)

    def _key(self, result: dict[str, Any]) -> tuple[str, int, str, str]:
        return (
            str(result["task"]),
            int(result["result_number"]),
            RESULT_TEMPLATE_VERSION,
            str(result["authorization"]),
        )


class HandoffSummaryStore:
    """Reuse one complete-round summary and expose only uncovered replies."""

    def __init__(self, policy: BriefPolicy) -> None:
        self.policy = policy
        self._summaries: dict[tuple[str, int, str, str], dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.metrics = {
            "rounds": 0,
            "generations": 0,
            "hits": 0,
            "model_calls": 0,
            "input_bytes": 0,
            "output_bytes": 0,
        }

    def read_detail(
        self,
        task: dict[str, Any],
        previous_summary: dict[str, Any],
        events: list[dict[str, Any]],
    ) -> dict[str, Any]:
        self.policy.check_role()
        if not isinstance(task, dict) or not self.policy.authorize(task):
            raise BriefError("handoff detail is not authorized")
        if not isinstance(previous_summary, dict):
            raise BriefError("previous summary is invalid")
        if not isinstance(events, list):
            raise BriefError("events must be a list")
        covered = previous_summary.get("covered_last_event", -1)
        if not isinstance(covered, int):
            raise BriefError("covered event must be an integer")
        all_events = []
        for event in events:
            if not isinstance(event, dict):
                raise BriefError("invalid event object")
            all_events.append(event)
        all_events.sort(key=lambda event: event.get("event", -1))
        uncovered = [
            event for event in all_events
            if isinstance(event.get("event"), int) and event["event"] > covered
        ]
        authorization_missing = sum(
            not self.policy.authorize(event) for event in uncovered
        )
        authorized_uncovered = [
            event for event in uncovered if self.policy.authorize(event)
        ]
        selected = authorized_uncovered[:MAX_ITEMS]
        response = {
            "template_version": HANDOFF_TEMPLATE_VERSION,
            "task": str(task.get("task", "unknown")),
            "status": str(task.get("status", "unknown")),
            "previous_summary": _clip(
                str(previous_summary.get("summary", "")), 480
            ),
            "covered_last_event": covered,
            "events": [_event_brief(event) for event in selected],
            "unread_count": len(uncovered),
            "blocked_count": sum(bool(event.get("blocked")) for event in uncovered),
            "authorization_missing_count": authorization_missing,
            "source_available": bool(uncovered),
            "summary_is_not_authorization": True,
            "summary_is_not_acceptance": True,
        }
        self.metrics["input_bytes"] += _json_size(task) + _json_size(
            previous_summary
        ) + _json_size(events)
        self.metrics["output_bytes"] += _json_size(response)
        return response

    def complete_round(
        self,
        task: dict[str, Any],
        round_number: int,
        previous_summary: dict[str, Any],
        events: list[dict[str, Any]],
        model: Any | None = None,
    ) -> dict[str, Any]:
        self.policy.check_role()
        if not isinstance(task, dict) or not self.policy.authorize(task):
            raise BriefError("handoff summary is not authorized")
        if not isinstance(round_number, int) or round_number < 1:
            raise BriefError("round number must be a positive integer")
        if not isinstance(previous_summary, dict):
            raise BriefError("previous summary is invalid")
        if not isinstance(events, list):
            raise BriefError("events must be a list")
        authorization = str(task.get("authorization", "unknown"))
        key = (str(task["task"]), round_number, HANDOFF_TEMPLATE_VERSION, authorization)
        covered = previous_summary.get("covered_last_event", -1)
        if not isinstance(covered, int):
            raise BriefError("covered event must be an integer")
        authorized_events = []
        for event in events:
            if not isinstance(event, dict) or not self.policy.authorize(event):
                continue
            if isinstance(event.get("event"), int) and event["event"] > covered:
                authorized_events.append(event)
        authorized_events.sort(key=lambda event: event["event"])
        last_event = covered
        if authorized_events:
            last_event = max(event["event"] for event in authorized_events)
        self.metrics["rounds"] += 1
        self.metrics["input_bytes"] += _json_size(task) + _json_size(
            previous_summary
        ) + _json_size(events)
        with self._lock:
            existing = self._summaries.get(key)
            if existing is not None:
                self.metrics["hits"] += 1
                summary = existing
            else:
                fallback = False
                if model is not None and any(
                    len(str(event.get("message", ""))) > MAX_ITEM_BYTES
                    for event in authorized_events
                ):
                    self.metrics["model_calls"] += 1
                    try:
                        model("synthetic new events")
                    except Exception:
                        fallback = True
                summary = {
                    "template_version": HANDOFF_TEMPLATE_VERSION,
                    "task": str(task["task"]),
                    "round": round_number,
                    "authorization": authorization,
                    "status": str(task.get("status", "unknown")),
                    "previous_summary": _clip(
                        str(previous_summary.get("summary", "")), 480
                    ),
                    "covered_last_event": last_event,
                    "unread_count": 0,
                    "summary": _clip(
                        _structured_handoff_text(previous_summary, authorized_events),
                        640,
                    ),
                    "model_fallback": fallback,
                    "summary_is_not_authorization": True,
                    "summary_is_not_acceptance": True,
                }
                self._summaries[key] = summary
                self.metrics["generations"] += 1
        self.metrics["output_bytes"] += _json_size(summary)
        return summary

    def get_round(self, task: str, round_number: int, authorization: str) -> dict[str, Any]:
        self.policy.check_role()
        key = (task, round_number, HANDOFF_TEMPLATE_VERSION, authorization)
        with self._lock:
            summary = self._summaries.get(key)
        if summary is None:
            raise BriefError("handoff summary is missing")
        self.metrics["hits"] += 1
        self.metrics["output_bytes"] += _json_size(summary)
        return summary

    def expand_event(
        self,
        task: dict[str, Any],
        event: dict[str, Any],
        source_cursor: int = 0,
    ) -> dict[str, Any]:
        self.policy.check_role()
        if not isinstance(task, dict) or not self.policy.authorize(task):
            raise BriefError("event source is not authorized")
        if not isinstance(event, dict) or not self.policy.authorize(event):
            raise BriefError("event source is not authorized")
        if event.get("task") != task.get("task"):
            raise BriefError("event does not belong to the requested task")
        if not isinstance(source_cursor, int) or source_cursor < 0:
            raise BriefError("invalid source cursor")
        message = str(event.get("message", ""))
        if source_cursor > len(message):
            raise BriefError("source cursor is beyond the message")
        available = message[source_cursor:]
        take = min(len(available), 4096)
        while take and len(available[:take].encode("utf-8")) > MAX_SOURCE_CHUNK_BYTES:
            take -= 1
        rendered = available[:take]
        next_cursor = source_cursor + take
        remaining_bytes = len(message[next_cursor:].encode("utf-8"))
        response = {
            "template_version": HANDOFF_TEMPLATE_VERSION,
            "task": str(task.get("task", "unknown")),
            "event": event.get("event", "unknown"),
            "source_cursor": next_cursor,
            "remaining_bytes": remaining_bytes,
            "message": rendered,
            "source_complete": next_cursor >= len(message),
        }
        self.metrics["input_bytes"] += _json_size(event)
        self.metrics["output_bytes"] += _json_size(response)
        return response


class GeminiSummaryAdapter:
    """A disabled placeholder for an optional Gemini summary path.

    The repository contains no network client. Enabling this adapter without a
    separately approved implementation intentionally fails closed.
    """

    def __init__(self, model_name: str = DEFAULT_GEMINI_MODEL, enabled: bool = False) -> None:
        self.model_name = model_name
        self.enabled = enabled

    def summarize(self, increments: list[dict[str, Any]]) -> str:
        if not self.enabled:
            raise BriefError("external Gemini summarizer is disabled")
        raise BriefError("external Gemini summarizer is not implemented")


class ConversationSummaryEngine:
    """Maintain one incremental summary per authorized task conversation."""

    URGENT_REASONS = {
        "closed",
        "blocked",
        "unblocked",
        "acceptance_rejected",
        "decision_changed",
        "owner_changed",
    }

    def __init__(
        self,
        policy: BriefPolicy,
        model: Any | None = None,
        model_name: str = DEFAULT_GEMINI_MODEL,
    ) -> None:
        self.policy = policy
        self.model = model
        self.model_name = model_name
        self._states: dict[tuple[str, str], dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.metrics = {
            "generations": 0,
            "cache_hits": 0,
            "deferred_rounds": 0,
            "urgent_updates": 0,
            "model_calls": 0,
            "model_failures": 0,
            "hallucination_flags": 0,
            "missing_facts": 0,
            "input_bytes": 0,
            "output_bytes": 0,
            "external_input_bytes": 0,
            "external_output_bytes": 0,
            "saved_bytes": 0,
        }

    def disable_model(self) -> None:
        """Turn off the optional model path without discarding cached summaries."""
        self.model = None

    def complete_handoff(
        self,
        task: dict[str, Any],
        round_number: int,
        previous_summary: dict[str, Any],
        events: list[dict[str, Any]],
        reason: str = "normal",
    ) -> dict[str, Any]:
        self.policy.check_role()
        if not isinstance(task, dict) or not self.policy.authorize(task):
            raise BriefError("conversation summary is not authorized")
        if not isinstance(round_number, int) or round_number < 1:
            raise BriefError("round number must be a positive integer")
        if not isinstance(previous_summary, dict):
            raise BriefError("previous summary is invalid")
        if not isinstance(events, list):
            raise BriefError("events must be a list")
        authorization = str(task.get("authorization", "unknown"))
        state_key = (str(task.get("task", "unknown")), authorization)
        covered = previous_summary.get("covered_last_event", -1)
        if not isinstance(covered, int):
            raise BriefError("covered event must be an integer")
        authorized_events = self._authorized_events(events, covered)
        event_key = _content_digest(
            {
                "task": state_key[0],
                "round": round_number,
                "authorization": authorization,
                "events": authorized_events,
            }
        )
        self.metrics["input_bytes"] += _json_size(task) + _json_size(
            previous_summary
        ) + _json_size(events)
        with self._lock:
            state = self._states.get(state_key)
            if state is not None and state.get("last_handoff_key") == event_key:
                self.metrics["cache_hits"] += 1
                response = state.get("last_response")
                if response is None:
                    response = state["summary"]
                self.metrics["output_bytes"] += _json_size(response)
                return response
            if state is not None and round_number <= state["last_round"]:
                raise BriefError("round already completed")

            if state is None:
                should_update = True
                pending_events = authorized_events
            else:
                urgent = reason in self.URGENT_REASONS
                risk_changed = bool(task.get("risk_change"))
                large_increment = any(
                    len(str(event.get("message", "")).encode("utf-8")) >= MAX_ITEM_BYTES
                    for event in authorized_events
                )
                if urgent or risk_changed or large_increment:
                    should_update = True
                    pending_events = state["pending_events"] + authorized_events
                    if urgent:
                        self.metrics["urgent_updates"] += 1
                else:
                    state["pending_events"].extend(authorized_events)
                    state["pending_rounds"] += 1
                    if state["pending_rounds"] < 2:
                        state["last_round"] = round_number
                        state["last_handoff_key"] = event_key
                        response = self._deferred_response(state, authorized_events)
                        state["last_response"] = response
                        self.metrics["deferred_rounds"] += 1
                        self.metrics["output_bytes"] += _json_size(response)
                        return response
                    should_update = True
                    pending_events = state["pending_events"]

            narrative, model_fallback, semantic_uncovered = self._narrative(
                previous_summary, pending_events
            )
            summary_version = 1 if state is None else state["summary_version"] + 1
            summary = self._summary(
                task,
                round_number,
                authorization,
                pending_events,
                narrative,
                model_fallback,
                semantic_uncovered,
                summary_version,
            )
            self._states[state_key] = {
                "summary": summary,
                "pending_events": [],
                "pending_rounds": 0,
                "covered_last_event": summary["covered_last_event"],
                "last_round": round_number,
                "last_handoff_key": event_key,
                "last_response": summary,
                "summary_version": summary_version,
            }
            self.metrics["generations"] += 1
            self.metrics["output_bytes"] += _json_size(summary)
            raw_bytes = sum(
                len(str(event.get("message", "")).encode("utf-8"))
                for event in pending_events
            )
            self.metrics["saved_bytes"] += max(
                0, raw_bytes - _json_size(summary)
            )
            return summary

    def get_summary(self, task: str, authorization: str) -> dict[str, Any]:
        self.policy.check_role()
        with self._lock:
            state = self._states.get((task, authorization))
        if state is None:
            raise BriefError("conversation summary is missing")
        self.metrics["cache_hits"] += 1
        self.metrics["output_bytes"] += _json_size(state["summary"])
        return state["summary"]

    def _authorized_events(
        self, events: list[dict[str, Any]], covered: int
    ) -> list[dict[str, Any]]:
        selected = []
        missing_authorization = 0
        for event in events:
            if not isinstance(event, dict):
                raise BriefError("invalid event object")
            if not self.policy.authorize(event):
                missing_authorization += 1
                continue
            number = event.get("event")
            if isinstance(number, int) and number > covered:
                selected.append(event)
        if missing_authorization:
            self.metrics["missing_facts"] += missing_authorization
        selected.sort(key=lambda event: event["event"])
        return selected

    def _deferred_response(
        self, state: dict[str, Any], new_events: list[dict[str, Any]]
    ) -> dict[str, Any]:
        summary = state["summary"]
        latest = new_events[-1]["message"] if new_events else ""
        return {
            **summary,
            "deferred": True,
            "pending_rounds": state["pending_rounds"],
            "uncovered_count": len(state["pending_events"]),
            "latest_progress": _clip(str(latest), 80),
        }

    def _narrative(
        self, previous_summary: dict[str, Any], events: list[dict[str, Any]]
    ) -> tuple[str, bool, bool]:
        if self.model is None:
            return _structured_handoff_text(previous_summary, events), False, False
        sanitized = [
            {
                "event": event.get("event", "unknown"),
                "kind": str(event.get("kind", "event")),
                "actor": str(event.get("actor", "unknown")),
                "message": _clip(str(event.get("message", "")), 240),
            }
            for event in events
        ]
        self.metrics["model_calls"] += 1
        self.metrics["external_input_bytes"] += _json_size(sanitized)
        try:
            if callable(self.model):
                raw = self.model(sanitized)
            else:
                raw = self.model.summarize(sanitized)
            self.metrics["external_output_bytes"] += _json_size(raw)
            narrative = self._safe_narrative(str(raw))
            if not narrative:
                return _structured_handoff_text(previous_summary, events), True, True
            return narrative, False, False
        except Exception:
            self.metrics["model_failures"] += 1
            return _structured_handoff_text(previous_summary, events), True, True

    def _safe_narrative(self, value: str) -> str:
        lowered = value.lower()
        unsafe_markers = ("authorization=", "authorisation=", "sha=", "rc=")
        if any(marker in lowered for marker in unsafe_markers):
            self.metrics["hallucination_flags"] += 1
            return ""
        return _clip(value.strip(), 640)

    def _summary(
        self,
        task: dict[str, Any],
        round_number: int,
        authorization: str,
        events: list[dict[str, Any]],
        narrative: str,
        model_fallback: bool,
        semantic_uncovered: bool,
        summary_version: int,
    ) -> dict[str, Any]:
        last_event = events[-1]["event"] if events else -1
        latest = events[-1].get("message", "") if events else ""
        return {
            "template_version": CONVERSATION_TEMPLATE_VERSION,
            "task": str(task.get("task", "unknown")),
            "round": round_number,
            "authorization": authorization,
            "status": str(task.get("status", "unknown")),
            "owner": str(task.get("actor", task.get("owner", "unknown"))),
            "sha": str(task.get("sha", "unknown")),
            "rc": task.get("rc", "unknown"),
            "blocked": bool(task.get("blocked", False)),
            "covered_last_event": last_event,
            "deferred": False,
            "pending_rounds": 0,
            "uncovered_count": 0,
            "summary_version": summary_version,
            "summary": narrative,
            "latest_progress": _clip(str(latest), 80),
            "open_questions": [
                "blocked task requires attention",
            ] if task.get("blocked") else [],
            "model_fallback": model_fallback,
            "semantic_uncovered": semantic_uncovered,
            "model_name": self.model_name if self.model is not None else None,
            "summary_is_not_authorization": True,
            "summary_is_not_acceptance": True,
        }


def _result_brief(result: dict[str, Any], digest: str) -> dict[str, Any]:
    """Project a stable, short result summary without model calls."""
    return {
        "template_version": RESULT_TEMPLATE_VERSION,
        "task": str(result["task"]),
        "result_number": int(result["result_number"]),
        "authorization": str(result["authorization"]),
        "actor": str(result["actor"])[:160],
        "status": str(result["status"])[:80],
        "sha": str(result["sha"])[:120],
        "rc": result["rc"],
        "evidence": _clip(str(result["evidence"]), 240),
        "risks": _clip(str(result["risks"]), 200),
        "conclusion": _clip(str(result["notes"]), 160),
        "content_sha256": digest,
    }


def _index_brief(task: dict[str, Any]) -> dict[str, Any]:
    title = str(task.get("title", ""))
    return {
        "task": str(task.get("task", "unknown")),
        "status": str(task.get("status", "unknown")),
        "title": _clip(title, MAX_TITLE_CHARS),
        "title_truncated": len(title) > MAX_TITLE_CHARS,
    }


def _index_snapshot_key(policy: BriefPolicy, tasks: list[dict[str, Any]]) -> str:
    material = {
        "role": policy.actor_role,
        "projects": sorted(policy.allowed_projects),
        "tasks": [
            {
                "task": str(task.get("task", "unknown")),
                "status": str(task.get("status", "unknown")),
                "updated_at": str(task.get("updated_at", "unknown")),
            }
            for task in tasks
        ],
    }
    canonical = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _structured_handoff_text(
    previous_summary: dict[str, Any], events: list[dict[str, Any]]
) -> str:
    prior = str(previous_summary.get("summary", "")).strip()
    new_items = []
    for event in events[-MAX_ITEMS:]:
        kind = str(event.get("kind", "event"))
        blocked = " blocked" if event.get("blocked") else ""
        message = _clip(str(event.get("message", "")), 120)
        new_items.append("%s%s: %s" % (kind, blocked, message))
    parts = ["prior: " + prior] if prior else []
    parts.extend(new_items)
    return "; ".join(parts)


def _task_brief(task: dict[str, Any]) -> dict[str, Any]:
    """Project only safe, decision-relevant fields from one task."""
    instruction = str(task.get("instruction", ""))
    evidence = str(task.get("evidence", ""))
    dependencies = task.get("dependencies", [])
    if not isinstance(dependencies, list):
        dependencies = []
    missing = []
    for field in ("task", "project", "status", "authorization", "rc", "blocked"):
        if task.get(field) is None:
            missing.append(field)
    brief = {
        "task": str(task.get("task", "unknown")),
        "project": str(task.get("project", "unknown")),
        "status": str(task.get("status", "unknown")),
        "revision": str(task.get("revision", "unknown")),
        "version": str(task.get("version", "unknown")),
        "authorization": str(task.get("authorization", "unknown")),
        "sha": str(task.get("sha", "unknown")),
        "rc": task.get("rc", "unknown"),
        "blocked": bool(task.get("blocked", False)),
        "result_ready": bool(task.get("result_ready", False)),
        "instruction": _clip(instruction, 320),
        "evidence": _clip(evidence, 240),
        "dependencies": [str(item.get("task", item))[:120] for item in dependencies[:10]],
        "dependency_count": len(dependencies),
        "missing_fields": missing,
        "complete": not missing
        and len(instruction) <= 320
        and len(evidence) <= 240
        and len(dependencies) <= 10,
    }
    while _json_size(brief) > MAX_ITEM_BYTES:
        for field in ("instruction", "evidence"):
            value = brief[field]
            if len(value) > 40:
                brief[field] = _clip(value, max(20, len(value) // 2))
                break
        else:
            brief["dependencies"] = brief["dependencies"][:5]
            brief["dependency_count"] = "5+"
            if _json_size(brief) <= MAX_ITEM_BYTES:
                break
            raise BriefError("task brief exceeds the item budget")
    return brief


def _event_brief(event: dict[str, Any]) -> dict[str, Any]:
    message = str(event.get("message", ""))
    brief = {
        "event": event.get("event", "unknown"),
        "task": str(event.get("task", "unknown")),
        "kind": str(event.get("kind", "unknown")),
        "actor": str(event.get("actor", "unknown")),
        "blocked": bool(event.get("blocked", False)),
        "message": _clip(message, 320),
        "complete": len(message) <= 320,
    }
    while _json_size(brief) > MAX_ITEM_BYTES:
        value = brief["message"]
        if len(value) <= 40:
            raise BriefError("event brief exceeds the item budget")
        brief["message"] = _clip(value, max(20, len(value) // 2))
    return brief


def _page_notices(items: list[dict[str, Any]]) -> list[str]:
    notices: list[str] = []
    if any(item["blocked"] for item in items):
        notices.append("blocked task is present; inspect its detail before execution")
    if any(not item["complete"] for item in items):
        notices.append("incomplete brief is present; fetch the authorized detail")
    return notices


def _event_notices(items: list[dict[str, Any]]) -> list[str]:
    notices: list[str] = []
    if any(item["blocked"] for item in items):
        notices.append("blocked event is present; process events in cursor order")
    if any(not item["complete"] for item in items):
        notices.append("event excerpt is incomplete; fetch the authorized detail")
    return notices


def _clip(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[:limit] + "…[truncated]"


def _json_size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _content_digest(result: dict[str, Any]) -> str:
    canonical = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _page_size(items: list[dict[str, Any]]) -> int:
    return _json_size([_task_brief(item) for item in items])


def _payload_records(payload: dict[str, Any], field: str) -> list[dict[str, Any]]:
    records = payload.get(field)
    if not isinstance(records, list):
        raise BriefError("input must contain a record list")
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Read bounded Agent Ops briefs")
    parser.add_argument(
        "mode",
        choices=(
            "read", "detail", "events", "result", "index", "handoff",
            "handoff-detail", "conversation", "source", "authority",
            "authority-events", "authority-index",
        ),
    )
    parser.add_argument("--project", required=True)
    parser.add_argument("--role", default="coordinator")
    parser.add_argument("--cursor", type=int, default=0)
    parser.add_argument("--snapshot")
    parser.add_argument("--model-name", default=DEFAULT_GEMINI_MODEL)
    parser.add_argument("--input")
    parser.add_argument("--task")
    parser.add_argument("--include-closed", action="store_true")
    parser.add_argument("--metrics", action="store_true")
    args = parser.parse_args()
    try:
        if args.input:
            with open(args.input, encoding="utf-8") as source:
                payload = json.load(source)
        elif args.mode in ("authority", "authority-events", "authority-index"):
            payload = {}
        else:
            payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise BriefError("input must be a JSON object")
        policy = BriefPolicy({args.project}, actor_role=args.role)
        reader = CoordinatorBriefReader(policy)
        metrics = reader.metrics
        if args.mode == "read":
            output = reader.read_page(
                _payload_records(payload, "tasks"),
                args.cursor,
                include_closed=args.include_closed,
            )
        elif args.mode == "detail":
            output = reader.read_detail(_payload_records(payload, "tasks")[0])
        elif args.mode == "events":
            output = reader.read_events(
                _payload_records(payload, "events"), args.cursor
            )
        elif args.mode == "index":
            output = reader.read_recent_index(
                _payload_records(payload, "tasks"), args.cursor, args.snapshot
            )
        elif args.mode == "result":
            result = payload.get("result")
            if not isinstance(result, dict):
                raise BriefError("input must contain one result object")
            store = ResultBriefStore(policy)
            output = store.put(result)
            metrics = store.metrics
        elif args.mode == "handoff-detail":
            task = payload.get("task")
            previous = payload.get("previous_summary")
            events = payload.get("events")
            if not all(isinstance(value, dict) for value in (task, previous)):
                raise BriefError("handoff detail must contain task and previous summary")
            if not isinstance(events, list):
                raise BriefError("handoff detail must contain events")
            store = HandoffSummaryStore(policy)
            output = store.read_detail(task, previous, events)
            metrics = store.metrics
        elif args.mode == "handoff":
            task = payload.get("task")
            previous = payload.get("previous_summary")
            events = payload.get("events")
            round_number = payload.get("round")
            if not all(isinstance(value, dict) for value in (task, previous)):
                raise BriefError("handoff input must contain task and previous summary")
            if not isinstance(events, list) or not isinstance(round_number, int):
                raise BriefError("handoff input must contain events and a round number")
            store = HandoffSummaryStore(policy)
            output = store.complete_round(task, round_number, previous, events)
            metrics = store.metrics
        elif args.mode == "authority":
            if not args.task:
                raise BriefError("authority read requires --task")
            source = AuthorityBriefSource(
                policy, ao_bin=os.environ.get("AGENTOPS_AO_BIN", "ao")
            )
            output = source.read_task(args.task)
            metrics = source.metrics
        elif args.mode == "authority-index":
            source = AuthorityBriefSource(
                policy, ao_bin=os.environ.get("AGENTOPS_AO_BIN", "ao")
            )
            output = source.read_index(
                cursor=args.cursor,
                expected_snapshot=args.snapshot,
                include_closed=args.include_closed,
            )
            metrics = source.metrics
        elif args.mode == "authority-events":
            if not args.task:
                raise BriefError("authority event read requires --task")
            source = AuthorityBriefSource(
                policy, ao_bin=os.environ.get("AGENTOPS_AO_BIN", "ao")
            )
            output = source.read_events(args.task, args.cursor)
            metrics = source.metrics
        elif args.mode == "source":
            task = payload.get("task")
            event = payload.get("event")
            if not all(isinstance(value, dict) for value in (task, event)):
                raise BriefError("source input must contain task and event objects")
            store = HandoffSummaryStore(policy)
            output = store.expand_event(task, event, args.cursor)
            metrics = store.metrics
        else:
            task = payload.get("task")
            previous = payload.get("previous_summary")
            events = payload.get("events")
            round_number = payload.get("round")
            reason = payload.get("reason", "normal")
            if not all(isinstance(value, dict) for value in (task, previous)):
                raise BriefError("conversation input must contain task and previous summary")
            if not isinstance(events, list) or not isinstance(round_number, int):
                raise BriefError("conversation input must contain events and a round number")
            engine = ConversationSummaryEngine(policy, model_name=args.model_name)
            output = engine.complete_handoff(
                task, round_number, previous, events, reason
            )
            metrics = engine.metrics
    except (BriefError, ValueError, json.JSONDecodeError, OSError) as error:
        print(
            json.dumps(
                {"error": "bounded_read_failed", "message": str(error)},
                ensure_ascii=False,
            )
        )
        return 1
    if args.metrics:
        output = {"result": output, "metrics": metrics}
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
