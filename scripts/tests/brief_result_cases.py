#!/usr/bin/env python3
"""Offline result brief cache and authorization cases."""

import json
import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import agentops_brief as brief  # noqa: E402


def synthetic_result(index, *, number=1, actor="worker", authorization="coordinator read"):
    return {
        "task": "ao-synth-%04d" % index,
        "project": "agent-ops",
        "result_number": number,
        "authorization": authorization,
        "actor": actor,
        "status": "ok",
        "sha": "%064d" % index,
        "rc": 0,
        "evidence": "artifacts/ao-sample.234/result-%04d.txt" % index,
        "risks": "synthetic only",
        "notes": "All required facts are present.",
        "token": "secret-token",
    }


class BriefResultCases(unittest.TestCase):
    def test_thousand_results_and_ten_reads_generate_each_once(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.ResultBriefStore(policy)
        results = [synthetic_result(index) for index in range(1000)]
        first_outputs = [store.put(result) for result in results]
        target = results[0]
        repeated = [
            store.get(target["task"], 1, target["authorization"], target)
            for _ in range(10)
        ]
        self.assertEqual(store.metrics["generations"], 1000)
        self.assertEqual(store.metrics["hits"], 10)
        self.assertEqual(store.metrics["model_calls"], 0)
        self.assertGreater(store.metrics["input_bytes"], 0)
        self.assertGreater(store.metrics["output_bytes"], 0)
        self.assertEqual(len({json.dumps(item, sort_keys=True) for item in repeated}), 1)
        self.assertEqual(repeated[0], first_outputs[0])
        one_read_bytes = brief._json_size(repeated[0])
        ten_read_bytes = sum(brief._json_size(item) for item in repeated)
        self.assertEqual(ten_read_bytes, 10 * one_read_bytes)
        self.assertEqual(sum(item["rc"] == 0 for item in first_outputs), 1000)
        self.assertEqual(sum(item["sha"] == "%064d" % 0 for item in first_outputs), 1)
        self.assertNotIn("secret-token", json.dumps(first_outputs, ensure_ascii=False))

    def test_same_result_is_reused_and_changed_content_is_rejected(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.ResultBriefStore(policy)
        result = synthetic_result(1)
        first = store.put(result)
        second = store.put(result)
        self.assertEqual(first, second)
        self.assertEqual(store.metrics["generations"], 1)
        changed = dict(result, actor="replacement-worker")
        with self.assertRaisesRegex(brief.BriefError, "next result number"):
            store.put(changed)
        updated = dict(changed, result_number=2)
        third = store.put(updated)
        self.assertEqual(store.metrics["generations"], 2)
        self.assertNotEqual(third["result_number"], first["result_number"])
        self.assertEqual(third["actor"], "replacement-worker")

    def test_missing_cache_can_be_rebuilt_once(self):
        policy = brief.BriefPolicy({"agent-ops"})
        source = synthetic_result(2)
        store = brief.ResultBriefStore(policy)
        rebuilt = store.get(source["task"], 1, source["authorization"], source)
        self.assertEqual(store.metrics["generations"], 1)
        self.assertEqual(rebuilt["task"], source["task"])
        self.assertEqual(rebuilt["content_sha256"], brief._content_digest(source))
        with self.assertRaisesRegex(brief.BriefError, "no source was supplied"):
            store.get(source["task"], 1, source["authorization"])

    def test_role_and_revocation_cannot_read_cache(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.ResultBriefStore(policy)
        result = synthetic_result(3)
        store.put(result)
        policy.revoke()
        with self.assertRaisesRegex(brief.BriefError, "role is not authorized"):
            store.get(result["task"], 1, result["authorization"], result)

        worker_policy = brief.BriefPolicy(
            {"agent-ops"}, allowed_roles={"coordinator"}, actor_role="worker"
        )
        worker_store = brief.ResultBriefStore(worker_policy)
        with self.assertRaisesRegex(brief.BriefError, "role is not authorized"):
            worker_store.get(result["task"], 1, result["authorization"], result)

    def test_authorization_scope_is_not_cross_reused(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.ResultBriefStore(policy)
        public = synthetic_result(4, authorization="coordinator read")
        restricted = synthetic_result(4, authorization="owner only")
        first = store.put(public)
        second = store.put(restricted)
        self.assertEqual(store.metrics["generations"], 2)
        self.assertNotEqual(first["authorization"], second["authorization"])
        self.assertEqual(
            store.get(public["task"], 1, public["authorization"], public),
            first,
        )
        self.assertEqual(store.metrics["generations"], 2)

    def test_concurrent_puts_generate_one_brief(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.ResultBriefStore(policy)
        result = synthetic_result(5)
        outputs = []
        errors = []

        def publish():
            try:
                outputs.append(store.put(result))
            except Exception as error:
                errors.append(error)

        threads = [threading.Thread(target=publish) for _ in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(outputs), 10)
        self.assertEqual(len({json.dumps(item, sort_keys=True) for item in outputs}), 1)
        self.assertEqual(store.metrics["generations"], 1)
        self.assertEqual(store.metrics["hits"], 9)

    def test_long_notes_are_bounded_and_missing_facts_fail(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.ResultBriefStore(policy)
        result = synthetic_result(6)
        result["notes"] = "n" * 20000
        summary = store.put(result)
        self.assertLessEqual(brief._json_size(summary), brief.MAX_ITEM_BYTES)
        self.assertIn("…[truncated]", summary["conclusion"])
        self.assertNotIn("n" * 1000, json.dumps(summary))
        missing = synthetic_result(7)
        missing["sha"] = None
        with self.assertRaisesRegex(brief.BriefError, "missing or empty required fields"):
            store.put(missing)

    def test_empty_required_text_is_rejected_with_field_names(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.ResultBriefStore(policy)
        result = synthetic_result(8)
        result["evidence"] = "  "
        result["risks"] = ""
        with self.assertRaisesRegex(brief.BriefError, "evidence, risks"):
            store.put(result)


    def test_handoff_detail_shows_prior_summary_and_only_uncovered_events(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.HandoffSummaryStore(policy)
        task = synthetic_result(100)
        task.update(task="ao-conversation-001", title="conversation")
        previous = {
            "summary": "prior round decided the synthetic scope",
            "covered_last_event": 10,
        }
        events = []
        for index in range(1, 21):
            events.append(
                {
                    "project": "agent-ops",
                    "task": task["task"],
                    "event": index,
                    "kind": "reply",
                    "actor": "synthetic",
                    "blocked": index == 15,
                    "message": "event %02d" % index,
                }
            )
        events[17]["project"] = "other-project"
        detail = store.read_detail(task, previous, events)
        self.assertEqual(detail["previous_summary"], "prior round decided the synthetic scope")
        self.assertEqual(detail["covered_last_event"], 10)
        self.assertEqual(detail["unread_count"], 10)
        self.assertEqual(detail["blocked_count"], 1)
        self.assertEqual(detail["authorization_missing_count"], 1)
        self.assertEqual(
            [event["event"] for event in detail["events"]],
            [11, 12, 13, 14, 15, 16, 17, 19, 20],
        )
        self.assertTrue(detail["summary_is_not_authorization"])
        self.assertTrue(detail["summary_is_not_acceptance"])
        self.assertNotIn("event 01", json.dumps(detail))

    def test_handoff_round_is_generated_once_and_fake_model_falls_back(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.HandoffSummaryStore(policy)
        task = synthetic_result(101)
        task.update(task="ao-conversation-002")
        previous = {"summary": "prior state", "covered_last_event": 10}
        events = [
            {
                "project": "agent-ops",
                "task": task["task"],
                "event": 11,
                "kind": "reply",
                "actor": "synthetic",
                "blocked": True,
                "message": "z" * 30000,
            },
            {
                "project": "agent-ops",
                "task": task["task"],
                "event": 12,
                "kind": "reply",
                "actor": "synthetic",
                "message": "new decision",
            },
        ]
        def offline_model(_text):
            raise RuntimeError("offline")
        first = store.complete_round(task, 2, previous, events, model=offline_model)
        repeated = [
            store.get_round(task["task"], 2, task["authorization"])
            for _ in range(10)
        ]
        self.assertEqual(len({json.dumps(item, sort_keys=True) for item in repeated}), 1)
        self.assertEqual(repeated[0], first)
        self.assertEqual(store.metrics["generations"], 1)
        self.assertEqual(store.metrics["model_calls"], 1)
        self.assertTrue(first["model_fallback"])
        self.assertEqual(first["covered_last_event"], 12)
        self.assertIn("prior state", first["summary"])
        self.assertIn("new decision", first["summary"])
        self.assertNotIn("z" * 1000, first["summary"])

    def test_handoff_no_new_events_do_not_resend_old_text(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.HandoffSummaryStore(policy)
        task = synthetic_result(102)
        task.update(task="ao-conversation-003", status="waiting")
        previous = {
            "summary": "complete prior round",
            "covered_last_event": 30,
        }
        old_events = [
            {
                "project": "agent-ops",
                "task": task["task"],
                "event": index,
                "kind": "reply",
                "actor": "synthetic",
                "message": "old body %02d" % index,
            }
            for index in range(1, 31)
        ]
        detail = store.read_detail(task, previous, old_events)
        self.assertEqual(detail["events"], [])
        self.assertEqual(detail["unread_count"], 0)
        self.assertEqual(detail["blocked_count"], 0)
        self.assertEqual(detail["source_available"], False)
        self.assertNotIn("old body", json.dumps(detail))

    def test_handoff_event_source_recovers_after_truncation(self):
        policy = brief.BriefPolicy({"agent-ops"})
        store = brief.HandoffSummaryStore(policy)
        task = synthetic_result(103)
        task.update(task="ao-conversation-004")
        message = "q" * 20000
        event = {
            "project": "agent-ops",
            "task": task["task"],
            "event": 1,
            "kind": "reply",
            "actor": "synthetic",
            "message": message,
        }
        first = store.expand_event(task, event)
        self.assertLessEqual(brief._json_size(first), brief.MAX_PAGE_BYTES)
        self.assertFalse(first["source_complete"])
        chunks = [first]
        cursor = first["source_cursor"]
        while not chunks[-1]["source_complete"]:
            chunk = store.expand_event(task, event, cursor)
            chunks.append(chunk)
            cursor = chunk["source_cursor"]
        recovered = "".join(chunk["message"] for chunk in chunks)
        self.assertEqual(recovered, message)
        self.assertEqual(chunks[-1]["remaining_bytes"], 0)
        chinese_message = "完整中文消息" * 2000
        chinese_event = dict(event, message=chinese_message)
        chinese_chunks = [store.expand_event(task, chinese_event)]
        cursor = chinese_chunks[0]["source_cursor"]
        while not chinese_chunks[-1]["source_complete"]:
            chunk = store.expand_event(task, chinese_event, cursor)
            chinese_chunks.append(chunk)
            cursor = chunk["source_cursor"]
        self.assertEqual(
            "".join(chunk["message"] for chunk in chinese_chunks),
            chinese_message,
        )
        policy.revoke()
        with self.assertRaisesRegex(brief.BriefError, "not authorized"):
            store.expand_event(task, event)


    def test_conversation_first_round_generates_once_and_ten_reads_reuse(self):
        policy = brief.BriefPolicy({"agent-ops"})
        task = synthetic_result(200)
        task.update(task="ao-conversation-200", actor="synthetic-worker")
        event = {
            "project": "agent-ops",
            "task": task["task"],
            "event": 1,
            "kind": "result",
            "actor": "synthetic-worker",
            "message": "x" * 3000,
        }
        class FakeGemini:
            def __init__(self):
                self.calls = []

            def summarize(self, increments):
                self.calls.append(increments)
                return "Synthetic implementation completed with bounded evidence."

        model = FakeGemini()
        engine = brief.ConversationSummaryEngine(policy, model=model)
        first = engine.complete_handoff(task, 1, {"summary": "", "covered_last_event": 0}, [event])
        repeated = engine.complete_handoff(task, 1, {"summary": "", "covered_last_event": 0}, [event])
        reads = [engine.get_summary(task["task"], task["authorization"]) for _ in range(10)]
        self.assertEqual(len({json.dumps(item, sort_keys=True) for item in reads}), 1)
        self.assertEqual(reads[0], first)
        self.assertEqual(repeated, first)
        self.assertEqual(engine.metrics["generations"], 1)
        self.assertEqual(engine.metrics["model_calls"], 1)
        self.assertEqual(engine.metrics["cache_hits"], 11)
        self.assertGreater(engine.metrics["saved_bytes"], 0)
        self.assertEqual(first["task"], task["task"])
        self.assertEqual(first["authorization"], task["authorization"])
        self.assertEqual(first["status"], task["status"])
        self.assertEqual(first["sha"], task["sha"])
        self.assertEqual(first["rc"], task["rc"])
        self.assertNotIn("secret-token", json.dumps(first, ensure_ascii=False))
        self.assertEqual(len(model.calls), 1)

    def test_conversation_second_small_round_defers_until_third(self):
        policy = brief.BriefPolicy({"agent-ops"})
        task = synthetic_result(201)
        task.update(task="ao-conversation-201")
        engine = brief.ConversationSummaryEngine(policy)
        first = engine.complete_handoff(
            task,
            1,
            {"summary": "first round", "covered_last_event": 0},
            [{"project": "agent-ops", "task": task["task"], "event": 1,
              "kind": "result", "actor": "worker", "message": "first result"}],
        )
        second = engine.complete_handoff(
            task,
            2,
            {"summary": "first round", "covered_last_event": 1},
            [{"project": "agent-ops", "task": task["task"], "event": 2,
              "kind": "handoff", "actor": "worker", "message": "small update"}],
        )
        self.assertTrue(second["deferred"])
        self.assertEqual(second["pending_rounds"], 1)
        self.assertEqual(second["uncovered_count"], 1)
        self.assertEqual(second["covered_last_event"], 1)
        repeated_second = engine.complete_handoff(
            task,
            2,
            {"summary": "first round", "covered_last_event": 1},
            [{"project": "agent-ops", "task": task["task"], "event": 2,
              "kind": "handoff", "actor": "worker", "message": "small update"}],
        )
        self.assertEqual(repeated_second, second)
        third = engine.complete_handoff(
            task,
            3,
            {"summary": "first round", "covered_last_event": 1},
            [{"project": "agent-ops", "task": task["task"], "event": 3,
              "kind": "result", "actor": "worker", "message": "third result"}],
        )
        self.assertFalse(third["deferred"])
        self.assertEqual(third["covered_last_event"], 3)
        self.assertEqual(third["summary_version"], 2)
        self.assertEqual(engine.metrics["generations"], 2)
        self.assertEqual(engine.metrics["deferred_rounds"], 1)
        self.assertIn("small update", third["summary"])
        self.assertIn("third result", third["summary"])

    def test_conversation_urgent_round_updates_immediately(self):
        policy = brief.BriefPolicy({"agent-ops"})
        task = synthetic_result(202)
        task.update(task="ao-conversation-202", blocked=True)
        engine = brief.ConversationSummaryEngine(policy)
        engine.complete_handoff(
            task,
            1,
            {"summary": "first round", "covered_last_event": 0},
            [{"project": "agent-ops", "task": task["task"], "event": 1,
              "kind": "result", "actor": "worker", "message": "first result"}],
        )
        urgent = engine.complete_handoff(
            task,
            2,
            {"summary": "first round", "covered_last_event": 1},
            [{"project": "agent-ops", "task": task["task"], "event": 2,
              "kind": "block", "actor": "worker", "message": "blocked by synthetic gate"}],
            reason="blocked",
        )
        self.assertFalse(urgent["deferred"])
        self.assertTrue(urgent["blocked"])
        self.assertIn("blocked task requires attention", urgent["open_questions"])
        self.assertEqual(urgent["summary_version"], 2)
        self.assertEqual(engine.metrics["generations"], 2)
        self.assertEqual(engine.metrics["urgent_updates"], 1)

    def test_gemini_adapter_is_disabled_and_model_failure_falls_back(self):
        adapter = brief.GeminiSummaryAdapter()
        with self.assertRaisesRegex(brief.BriefError, "disabled"):
            adapter.summarize([])

        policy = brief.BriefPolicy({"agent-ops"})
        task = synthetic_result(203)
        task.update(task="ao-conversation-203")
        event = {
            "project": "agent-ops",
            "task": task["task"],
            "event": 1,
            "kind": "result",
            "actor": "worker",
            "message": "new result",
        }
        class OfflineGemini:
            def summarize(self, _increments):
                raise RuntimeError("offline")

        engine = brief.ConversationSummaryEngine(policy, model=OfflineGemini())
        summary = engine.complete_handoff(
            task, 1, {"summary": "prior", "covered_last_event": 0}, [event]
        )
        self.assertTrue(summary["model_fallback"])
        self.assertTrue(summary["semantic_uncovered"])
        self.assertIn("prior", summary["summary"])
        self.assertIn("new result", summary["summary"])
        engine.disable_model()
        second_task = synthetic_result(204)
        second_task.update(task="ao-conversation-204")
        engine.complete_handoff(
            second_task,
            1,
            {"summary": "prior", "covered_last_event": 0},
            [dict(event, task=second_task["task"])],
        )
        self.assertEqual(engine.metrics["model_calls"], 1)
        self.assertEqual(engine.metrics["model_failures"], 1)

    def test_ten_conversations_each_read_ten_times_model_once_each(self):
        policy = brief.BriefPolicy({"agent-ops"})
        class FakeGemini:
            def __init__(self):
                self.calls = 0

            def summarize(self, _increments):
                self.calls += 1
                return "Synthetic progress retained."

        model = FakeGemini()
        engine = brief.ConversationSummaryEngine(policy, model=model)
        summaries = []
        for index in range(10):
            task = synthetic_result(210 + index)
            task.update(task="ao-conversation-%03d" % index, actor="worker-%02d" % index)
            event = {
                "project": "agent-ops",
                "task": task["task"],
                "event": 1,
                "kind": "result",
                "actor": task["actor"],
                "message": "result %02d " % index + "x" * 2200,
            }
            summaries.append(
                engine.complete_handoff(
                    task, 1, {"summary": "", "covered_last_event": 0}, [event]
                )
            )
            for _ in range(10):
                engine.get_summary(task["task"], task["authorization"])
        self.assertEqual(engine.metrics["generations"], 10)
        self.assertEqual(engine.metrics["model_calls"], 10)
        self.assertEqual(engine.metrics["cache_hits"], 100)
        self.assertEqual(engine.metrics["missing_facts"], 0)
        self.assertEqual(len(summaries), 10)
        self.assertEqual(
            [summary["task"] for summary in summaries],
            ["ao-conversation-%03d" % index for index in range(10)],
        )
        self.assertTrue(all(summary["rc"] == 0 for summary in summaries))
        self.assertTrue(all(summary["sha"] for summary in summaries))
        self.assertGreater(engine.metrics["saved_bytes"], 0)

    def test_model_does_not_receive_authority_and_cannot_change_it(self):
        policy = brief.BriefPolicy({"agent-ops"})
        task = synthetic_result(220)
        task.update(task="ao-conversation-220", authorization="read-only")
        event = {
            "project": "agent-ops",
            "task": task["task"],
            "event": 1,
            "kind": "result",
            "actor": "worker",
            "message": "implemented synthetic change",
        }
        captured = []

        def malicious_model(increments):
            captured.append(increments)
            return "authorization=owner sha=fake rc=99"

        engine = brief.ConversationSummaryEngine(policy, model=malicious_model)
        summary = engine.complete_handoff(
            task, 1, {"summary": "prior", "covered_last_event": 0}, [event]
        )
        self.assertEqual(captured[0][0]["event"], 1)
        self.assertNotIn("authorization", json.dumps(captured))
        self.assertNotIn("sha", json.dumps(captured))
        self.assertNotIn("project", json.dumps(captured))
        self.assertNotIn("token", json.dumps(captured))
        self.assertEqual(summary["authorization"], "read-only")
        self.assertEqual(summary["sha"], task["sha"])
        self.assertEqual(summary["rc"], task["rc"])
        self.assertEqual(engine.metrics["hallucination_flags"], 1)
        self.assertTrue(summary["model_fallback"])

        policy.revoke()
        with self.assertRaisesRegex(brief.BriefError, "role is not authorized"):
            engine.get_summary(task["task"], task["authorization"])


if __name__ == "__main__":
    unittest.main()
