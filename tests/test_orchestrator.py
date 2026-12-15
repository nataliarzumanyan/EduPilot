import json
import os
import unittest

from agents.orchestrator import TeachingAgent
from agents.state import Session
from llm_backend import LLMError
from mock_backend import MockBackend
from tests.base import Base
from tools.logger import TraceLogger
from tools.web_search import WebResult


def fake_search(q, n=5):
    return [WebResult("RAG tutorial", "https://example.edu/rag", "retrieval augmented generation tutorial"),
            WebResult("BM25 explained", "https://example.org/bm25", "bm25 scoring"),
            WebResult("DPR paper", "https://arxiv.org/abs/2004.04906", "dense passage retrieval"),
            WebResult("Dup", "https://example.edu/rag", "dup")]


def make_session(deck, agent, **params):
    s = Session(chat_id=1)
    s.trace = TraceLogger("t1")
    agent.ingest(s, deck, "deck.pdf")
    s.params = {"duration": 60, "audience": "MSc students", "language": "en", "email": "a@b.co", **params}
    return s


class OrchestratorTests(Base):
    def test_full_pipeline_meets_requirements(self):
        agent = TeachingAgent(MockBackend(), search_fn=fake_search)
        s = make_session(self.deck, agent)
        agent.run_plan(s)
        plan = s.plan
        self.assertTrue(plan["title"]); self.assertGreaterEqual(len(plan["objectives"]), 3)
        self.assertEqual(sum(x["minutes"] for x in plan["segments"]), 60)
        self.assertGreaterEqual(len(plan["exercises"]), 1)
        self.assertEqual(plan["segments"][-1]["kind"], "recap")
        self.assertGreaterEqual(len(s.resources), 3)
        self.assertEqual(len({r["url"] for r in s.resources}), len(s.resources))     # deduplicated
        for sg in plan["segments"]:
            for n in sg["slides"]:
                self.assertTrue(1 <= n <= 8)                                           # slide refs are real
        for h in ("# ", "## Learning objectives", "## Timed plan", "## Exercises", "## Supporting resources", "## Grounding"):
            self.assertIn(h, s.report_md)
        self.assertIn("https://arxiv.org/abs/2004.04906", s.report_md)
        self.assertNotIn("http", s.email_body)
        self.assertTrue(s.email_subject)
        steps = {e["step"] for e in s.trace.events}
        self.assertTrue({"slide_parse", "summary", "concept_map", "plan", "revision", "web_research", "email_draft"} <= steps)

    def test_web_search_failure_does_not_crash(self):
        agent = TeachingAgent(MockBackend(), search_fn=lambda q, n=5: [])
        s = make_session(self.deck, agent)
        agent.run_plan(s)
        self.assertEqual(s.resources, [])
        self.assertTrue(any("Web search returned no results" in w for w in s.warnings))
        self.assertIn("No external resources", s.report_md)

    def test_llm_down_raises_llmerror(self):
        agent = TeachingAgent(MockBackend(fail_tasks={"lesson_plan"}), search_fn=fake_search)
        s = make_session(self.deck, agent)
        with self.assertRaises(LLMError):
            agent.run_plan(s)

    def test_bad_json_from_concept_map_falls_back(self):
        agent = TeachingAgent(MockBackend(bad_json_tasks={"concept_map", "email_draft", "search_queries"}), search_fn=fake_search)
        s = make_session(self.deck, agent)
        agent.run_plan(s)
        self.assertTrue(s.concepts)                       # fell back to slide titles
        self.assertIn("Teaching package", s.email_subject)  # template email
        self.assertTrue(s.report_md)

    def test_timing_is_forced_to_exact_duration(self):
        plan = {"segments": [{"minutes": 7}, {"minutes": 13}, {"minutes": 5}, {"minutes": 40}]}
        TeachingAgent.force_timing(plan, 90)
        self.assertEqual(sum(x["minutes"] for x in plan["segments"]), 90)
        plan = {"segments": [{"minutes": 50}, {"minutes": 50}, {"minutes": 1}]}
        TeachingAgent.force_timing(plan, 30)
        self.assertEqual(sum(x["minutes"] for x in plan["segments"]), 30)

    def test_check_plan_flags_problems(self):
        pages = []
        bad = {"objectives": ["one"], "segments": [{"kind": "lecture", "title": "x", "minutes": 50, "slides": [], "activity": "", "examples": []}],
               "exercises": [], "recap": ""}
        issues = TeachingAgent.check_plan(bad, 60, pages)
        joined = " ".join(issues)
        for needle in ("3-5", "sum to", "exercise", "recap", "20 minutes", "slide references"):
            self.assertIn(needle, joined)

    def test_grounding_labels(self):
        agent = TeachingAgent(MockBackend(), search_fn=fake_search)
        s = make_session(self.deck, agent)
        plan = {"objectives": ["Explain quantum chromodynamics lattice gauge theory"],
                "segments": [{"kind": "lecture", "title": "BM25", "minutes": 5, "activity": "Explain inverse document frequency in BM25", "slides": [3], "examples": []}],
                "exercises": []}
        g = TeachingAgent.grounding_report(plan, s.pages)
        self.assertEqual(g["segments"][0]["label"], "slides")
        self.assertEqual(g["objectives"][0]["label"], "model knowledge")

    def test_armenian_translation_path(self):
        agent = TeachingAgent(MockBackend(), search_fn=fake_search)
        s = make_session(self.deck, agent, language="en+hy")
        agent.run_plan(s)
        self.assertIsNotNone(s.plan_translated)
        self.assertIn("Armenian", s.report_md)

    def test_translation_failure_falls_back_to_english(self):
        agent = TeachingAgent(MockBackend(bad_json_tasks={"translate"}), search_fn=fake_search)
        s = make_session(self.deck, agent, language="hy")
        agent.run_plan(s)
        self.assertEqual(s.params["language"], "en")
        self.assertTrue(any("Translation" in w for w in s.warnings))
        self.assertTrue(s.report_md)

    def test_long_deck_uses_map_reduce_summary(self):
        from config import Config
        old = Config.LLM_CONTEXT_TOKENS
        Config.LLM_CONTEXT_TOKENS = 600     # tiny context forces batching
        try:
            llm = MockBackend()
            agent = TeachingAgent(llm, search_fn=fake_search)
            s = make_session(self.deck, agent)
            agent.summarize(s)
            self.assertGreater(llm.calls.count("summarize"), 1)
            self.assertIn("combine_summaries", llm.calls)
        finally:
            Config.LLM_CONTEXT_TOKENS = old


if __name__ == "__main__":
    unittest.main()
