"""Offline stand-in for the LLM (LLM_BACKEND=mock). Used by the unit tests and for trying the Telegram flow before a
GPU/model is available. It derives its answers from the prompt text (slide numbers, concept names) so the pipeline,
JSON handling, grounding check etc. are exercised for real. NOT a substitute for a real model in the submission."""
import json
import re

from llm_backend import LLMBackend, LLMError


class MockBackend(LLMBackend):
    def __init__(self, fail_tasks=(), bad_json_tasks=()):
        super().__init__(base_url="mock://", model="mock-model")
        self.fail_tasks, self.bad_json_tasks = set(fail_tasks), set(bad_json_tasks)
        self.calls = []

    def healthcheck(self):
        return True

    def generate(self, messages, temperature=0.3, max_tokens=1024, json_mode=False):
        user = messages[-1]["content"]
        m = re.match(r"TASK: (\w+)", user) or re.search(r"TASK: (\w+)", messages[0]["content"] + user)
        task = m.group(1) if m else "unknown"
        self.calls.append(task)
        if task in self.fail_tasks:
            raise LLMError("mock backend down")
        if task in self.bad_json_tasks:
            return "Sorry, here is my answer without JSON."
        self.stats["calls"] += 1
        return getattr(self, f"_{task}", lambda u: "ok")(user)

    # -- task handlers ---------------------------------------------------------------------
    def _summarize(self, u):
        return "This lecture introduces retrieval-augmented generation and sparse versus dense retrieval (slide 2)."

    _combine_summaries = _summarize

    def _concept_map(self, u):
        outline = re.findall(r"^(\d+): (.+)$", u, flags=re.M)
        concepts = [{"name": t.strip()[:40], "slides": [int(n)], "prerequisites": ["linear algebra"] if i == 0 else []}
                    for i, (n, t) in enumerate(outline[:6])]
        return json.dumps({"deck_title": "Mock lecture", "concepts": concepts})

    def _lesson_plan(self, u):
        dur = int(re.search(r"(\d+)-minute class", u).group(1))
        slides = sorted({int(x) for x in re.findall(r"\[Slide (\d+)\]", u)}) or [1]
        concepts = re.findall(r"^- (.+?) \(slides", u, flags=re.M)[:4] or ["the topic"]
        intro, recap, ex = max(2, dur // 10), max(2, dur // 10), max(5, dur // 5)
        core = dur - intro - recap - ex
        per = max(1, core // len(concepts))
        segs = [{"kind": "intro", "title": "Welcome and motivation", "minutes": intro,
                 "activity": f"Motivate the lecture and state goals. Mention {concepts[0]}.", "slides": slides[:1], "examples": []}]
        used = intro + recap + ex
        for i, c in enumerate(concepts):
            m = per if i < len(concepts) - 1 else core - per * (len(concepts) - 1)
            segs.append({"kind": "lecture" if i % 2 == 0 else "example", "title": f"Teach: {c}", "minutes": max(1, m),
                         "activity": f"Explain {c} using the slide content and ask one check question.", "slides": [slides[i % len(slides)]],
                         "examples": [f"Worked example about {c}."]})
        segs.append({"kind": "exercise", "title": "Hands-on exercise", "minutes": ex, "activity": "Students solve the exercise in pairs.", "slides": slides[:1], "examples": []})
        segs.append({"kind": "recap", "title": "Recap and Q&A", "minutes": recap, "activity": "Summarize key takeaways.", "slides": [], "examples": []})
        return json.dumps({"title": f"Lesson on {concepts[0]}", "objectives": [f"Explain {c}" for c in concepts[:3]] + ["Apply the concepts to a small example"],
                           "segments": segs, "exercises": [{"title": "Practice", "prompt": f"Apply {concepts[0]} to a toy example.", "solution_hint": "Follow the worked example.", "slides": slides[:1]}],
                           "recap": "We covered the main concepts and practised them."})

    def _revise_plan(self, u):
        plan = json.loads(u.split("CURRENT PLAN:\n", 1)[1].split("\n\nSLIDE EXCERPTS", 1)[0])
        return json.dumps(plan)

    def _critic(self, u):
        return json.dumps({"issues": []})

    def _search_queries(self, u):
        return json.dumps({"queries": ["retrieval augmented generation tutorial", "BM25 explained", "dense passage retrieval paper"]})

    def _justify_resources(self, u):
        idx = [int(i) for i in re.findall(r"^(\d+)\. ", u, flags=re.M)]
        return json.dumps({"items": [{"index": i, "why": "Useful background reading for the lecture topic.", "concept": "retrieval"} for i in idx]})

    def _email_draft(self, u):
        return json.dumps({"subject": "Teaching package ready", "body": "Hello,\n\nPlease find attached the teaching plan for the upcoming lecture, including objectives, a timed schedule and exercises.\n\nBest regards,\nTeaching Assistant Bot"})

    def _translate(self, u):
        return u.split("\n\n", 1)[1]
