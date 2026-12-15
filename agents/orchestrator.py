"""Agent orchestrator: an explicit, debuggable pipeline (finite-state workflow with a revision loop).

    ingest -> summary -> concept map -> RAG-grounded plan -> check/revise loop -> web research -> email draft -> render

Every step is logged through TraceLogger. Failures of optional steps (web search, translation, critic) degrade
gracefully; failures of essential steps (LLM unreachable) raise LLMError for the bot to report.
"""
import datetime
import logging
import re
from urllib.parse import urlparse

from agents import prompts
from config import Config
from llm_backend import LLMError
from tools import email_tool, slides, web_search
from tools.slides import SlideError, BM25Index, chunk_pages, format_pages, parse_slides, support_score

log = logging.getLogger(__name__)

LANGS = {"en": "English", "hy": "Armenian", "ru": "Russian"}
LANG_ALIASES = {"english": "en", "en": "en", "armenian": "hy", "hy": "hy", "հայերեն": "hy", "hayeren": "hy", "arm": "hy",
                "russian": "ru", "ru": "ru", "русский": "ru", "en+hy": "en+hy", "hy+en": "en+hy", "bilingual": "en+hy"}
GOOD_DOMAINS = ("arxiv.org", ".edu", "github.com", "huggingface.co", "aclanthology.org", "wikipedia.org", "readthedocs",
                "docs.", "stanford.edu", "jalammar.github.io", "lilianweng.github.io", "paperswithcode.com", "pytorch.org")


def parse_language(text: str):
    return LANG_ALIASES.get((text or "").strip().lower())


class TeachingAgent:
    def __init__(self, llm, search_fn=None, verify_fn=None):
        self.llm = llm
        self.search_fn = search_fn or web_search.search
        self.verify_fn = verify_fn or web_search.verify_url

    # ----------------------------------------------------------------------------- budget helpers
    @property
    def ctx_chars(self):
        return int(Config.LLM_CONTEXT_TOKENS * 3.5 * 0.45)

    def _gen(self, messages, **kw):
        kw.setdefault("max_tokens", Config.LLM_MAX_TOKENS)
        return self.llm.generate(messages, **kw)

    def _json(self, messages, **kw):
        kw.setdefault("max_tokens", Config.LLM_MAX_TOKENS)
        return self.llm.generate_json(messages, **kw)

    # ------------------------------------------------------------------------------- 1. ingestion
    def ingest(self, s, path, name):
        """Parse slides and build the retrieval index. Raises SlideError (user-safe message) on bad files."""
        with s.trace.step("slide_parse", file=name):
            pages = parse_slides(path)            # may raise SlideError
            chunks = chunk_pages(pages)
        s.pages, s.chunks, s.index = pages, chunks, BM25Index(chunks)
        s.deck_name, s.deck_path = name, path
        s.reset_result()
        s.trace.event("slide_parse", "info", pages=len(pages), chunks=len(chunks))

    def summarize(self, s):
        with s.trace.step("summary"):
            text = format_pages(s.pages)
            if len(text) <= self.ctx_chars:
                s.summary = self._gen(prompts.summarize(text), max_tokens=400, temperature=0.2)
                return
            # map-reduce for long decks
            parts, batch, lo = [], [], s.pages[0].number
            for p in s.pages:
                block = f"[Slide {p.number}]\n{p.text}\n\n"
                if sum(len(b) for b in batch) + len(block) > self.ctx_chars and batch:
                    parts.append(self._gen(prompts.summarize("".join(batch), lo, p.number - 1), max_tokens=250, temperature=0.2))
                    batch, lo = [], p.number
                batch.append(block)
            if batch:
                parts.append(self._gen(prompts.summarize("".join(batch), lo, s.pages[-1].number), max_tokens=250, temperature=0.2))
            s.summary = self._gen(prompts.combine_summaries(parts), max_tokens=400, temperature=0.2)

    # ----------------------------------------------------------------------------- 2. concept map
    def concept_map(self, s):
        with s.trace.step("concept_map"):
            valid = {p.number for p in s.pages}
            outline = "\n".join(f"{p.number}: {p.title}" for p in s.pages)[: self.ctx_chars]
            try:
                data = self._json(prompts.concept_map(s.summary, outline))
            except LLMError:
                raise
            except Exception as e:
                s.trace.event("concept_map", "warn", message=f"JSON failed ({e}); using slide titles as concepts")
                data = {"concepts": []}
            concepts = []
            for c in data.get("concepts", []) if isinstance(data, dict) else []:
                if not isinstance(c, dict) or not c.get("name"):
                    continue
                concepts.append({"name": str(c["name"])[:80],
                                 "slides": [int(x) for x in c.get("slides", []) if str(x).isdigit() and int(x) in valid],
                                 "prerequisites": [str(x)[:80] for x in c.get("prerequisites", [])][:5]})
            if not concepts:  # fallback: use the first lines of the slides
                concepts = [{"name": p.title, "slides": [p.number], "prerequisites": []} for p in s.pages if p.title][:8]
                s.warnings.append("Concept extraction fell back to slide titles.")
            s.concepts = concepts[:10]
            s.deck_title = (data.get("deck_title") if isinstance(data, dict) else None) or s.deck_name

    # --------------------------------------------------------------------------------- 3. planning
    def retrieve_context(self, s, extra_query=""):
        """RAG step: BM25-retrieve the most relevant slide chunks for each concept (with slide numbers)."""
        seen, out, used = set(), [], 0
        queries = [c["name"] for c in s.concepts] + ([extra_query] if extra_query else [])
        for q in queries:
            for ch, _ in s.index.search(q, k=2):
                if ch.id in seen:
                    continue
                block = f"[Slide {ch.page}] {ch.text}"
                if used + len(block) > self.ctx_chars:
                    return "\n\n".join(out)
                seen.add(ch.id); out.append(block); used += len(block)
        return "\n\n".join(out)

    def build_plan(self, s):
        p = s.params
        with s.trace.step("plan", duration=p["duration"]):
            ctx = self.retrieve_context(s)
            raw = self._json(prompts.lesson_plan(p["duration"], p["audience"], s.concepts, ctx, s.summary), max_tokens=3000)
            s.plan = self.normalize_plan(raw, p["duration"], {pg.number for pg in s.pages})
        self.revise_loop(s, ctx)

    def revise_loop(self, s, ctx=None, user_feedback=None):
        p = s.params
        valid = {pg.number for pg in s.pages}
        ctx = ctx or self.retrieve_context(s, user_feedback or "")
        s.warnings[:] = [
            w for w in s.warnings
            if not w.startswith("Open quality notes:")
        ]
        with s.trace.step("revision"):
            critic_issues = []
            try:
                c = self._json(prompts.critic(s.plan, p["duration"], p["audience"]), max_tokens=400)
                critic_issues = [str(x) for x in c.get("issues", [])][:3] if isinstance(c, dict) else []
            except LLMError:
                raise
            except Exception as e:
                s.trace.event("revision", "warn", message=f"critic skipped: {e}")
            rounds = 0
            while rounds <= Config.MAX_REVISIONS:
                issues = ([f"User request: {user_feedback}"] if user_feedback and rounds == 0 else []) \
                         + self.check_plan(s.plan, p["duration"], s.pages) + (critic_issues if rounds == 0 else [])
                s.trace.event("revision", "info", round=rounds, issues=issues)
                if not issues or rounds == Config.MAX_REVISIONS:
                    break
                try:
                    raw = self._json(prompts.revise_plan(s.plan, issues, p["duration"], ctx), max_tokens=3000)
                    revised = self.normalize_plan(raw, p["duration"], valid)
                    if not revised["recap"].strip():
                        revised["recap"] = s.plan.get("recap", "")
                    s.plan = revised
                except LLMError:
                    raise
                except Exception as e:
                    s.trace.event("revision", "warn", message=f"revision round failed: {e}")
                    break
                rounds += 1
            self.force_timing(s.plan, p["duration"])
            if not s.plan["recap"].strip():
                s.plan["recap"] = "Review the learning objectives: " + "; ".join(
                    s.plan["objectives"]
                ) + "."
            s.plan["_grounding"] = self.grounding_report(s.plan, s.pages)
            remaining = self.check_plan(s.plan, p["duration"], s.pages)
            if remaining:
                s.warnings.append("Open quality notes: " + "; ".join(remaining))

    # ------------------------------------------------------------------ plan validation helpers
    @staticmethod
    def normalize_plan(raw, duration, valid_slides):
        if not isinstance(raw, dict):
            raise ValueError("plan is not a JSON object")
        ints = lambda xs: sorted({int(x) for x in (xs or []) if str(x).strip().isdigit() and int(x) in valid_slides})
        segs = []
        for sg in raw.get("segments", []) or []:
            if not isinstance(sg, dict):
                continue
            try:
                minutes = max(1, int(float(sg.get("minutes", 1))))
            except (TypeError, ValueError):
                minutes = 1
            ex = sg.get("examples") or []
            segs.append({"kind": str(sg.get("kind", "lecture")).lower()[:12], "title": str(sg.get("title", "Segment"))[:120],
                         "minutes": minutes, "activity": str(sg.get("activity", ""))[:700], "slides": ints(sg.get("slides")),
                         "examples": [str(x) for x in (ex if isinstance(ex, list) else [ex])][:3]})
        exs = []
        for e in raw.get("exercises", []) or []:
            if isinstance(e, dict) and e.get("prompt"):
                exs.append({"title": str(e.get("title", "Exercise"))[:120], "prompt": str(e["prompt"])[:800],
                            "solution_hint": str(e.get("solution_hint", ""))[:500], "slides": ints(e.get("slides"))})
        return {"title": str(raw.get("title", "Lesson plan"))[:150],
                "objectives": [str(o)[:250] for o in (raw.get("objectives") or [])][:6],
                "segments": segs, "exercises": exs, "recap": str(raw.get("recap", ""))[:900]}

    @staticmethod
    def check_plan(plan, duration, pages):
        issues = []
        if len(plan["objectives"]) < 3:
            issues.append("Provide 3-5 measurable learning objectives.")
        if len(plan["segments"]) < 3:
            issues.append("Provide at least 3 timed segments (intro, core teaching, recap).")
        total = sum(sg["minutes"] for sg in plan["segments"])
        if abs(total - duration) > max(2, 0.05 * duration):
            issues.append(f"Segment minutes sum to {total} but the class is {duration} minutes.")
        if not plan["exercises"]:
            issues.append("Include at least one exercise with a prompt and a solution hint.")
        if not any(sg["kind"] == "exercise" for sg in plan["segments"]):
            issues.append("Add a timed hands-on exercise segment.")
        if plan["segments"] and plan["segments"][-1]["kind"] != "recap":
            issues.append("The last segment must be a recap.")
        if not plan["recap"].strip():
            issues.append("Write a short recap.")
        run = 0
        for sg in plan["segments"]:
            run = run + sg["minutes"] if sg["kind"] in ("lecture", "example", "intro") else 0
            if run > 20:
                issues.append("More than 20 minutes of lecturing without interaction; split it with a question or exercise.")
                break
        for sg in plan["segments"]:
            if sg["kind"] in ("lecture", "example") and not sg["slides"]:
                issues.append(f"Segment '{sg['title']}' has no slide references.")
        return issues

    @staticmethod
    def force_timing(plan, duration):
        """Last-resort deterministic fix: scale minutes so they sum to exactly `duration` (largest remainder)."""
        segs = plan["segments"]
        total = sum(sg["minutes"] for sg in segs)
        if not segs or total == duration:
            return
        raw = [sg["minutes"] * duration / total for sg in segs]
        floors = [max(1, int(x)) for x in raw]
        diff = duration - sum(floors)
        order = sorted(range(len(segs)), key=lambda i: raw[i] - int(raw[i]), reverse=True)
        i = 0
        while diff != 0 and order:
            idx = order[i % len(order)]
            if diff > 0:
                floors[idx] += 1; diff -= 1
            elif floors[idx] > 1:
                floors[idx] -= 1; diff += 1
            i += 1
            if i > 10000:
                break
        for sg, m in zip(segs, floors):
            sg["minutes"] = m

    @staticmethod
    def grounding_report(plan, pages):
        """Label each segment/exercise: supported by the cited slides ('slides'), partly, or 'model knowledge'."""
        by_num = {p.number: p.text for p in pages}
        full = "\n".join(by_num.values())

        def label(text, cited):
            ref = "\n".join(by_num.get(n, "") for n in cited) if cited else full
            sc = round(support_score(text, ref), 2)
            return {"score": sc, "label": "slides" if sc >= 0.5 else "partly slides" if sc >= 0.3 else "model knowledge",
                    "cited": bool(cited)}
        seg = [label(f"{s['title']} {s['activity']} {' '.join(s['examples'])}", s["slides"]) for s in plan["segments"]]
        ex = [label(f"{e['title']} {e['prompt']}", e["slides"]) for e in plan["exercises"]]
        obj = [label(o, []) for o in plan["objectives"]]
        allsc = [x["score"] for x in seg + ex + obj] or [0]
        return {"segments": seg, "exercises": ex, "objectives": obj, "mean": round(sum(allsc) / len(allsc), 2)}

    # ----------------------------------------------------------------------------- 4. web research
    def research(self, s, topic=None):
        with s.trace.step("web_research"):
            title = topic or s.plan["title"] if s.plan else (topic or s.deck_title)
            try:
                qs = self._json(prompts.search_queries(title, s.concepts), max_tokens=200).get("queries", [])
                qs = [str(q)[:100] for q in qs if str(q).strip()][:4]
            except LLMError:
                raise
            except Exception:
                qs = []
            if not qs:
                qs = [f"{title} lecture notes", f"{title} tutorial"] + [f"{c['name']} explained" for c in s.concepts[:2]]
            seen, results = set(), []
            for q in qs:
                for r in self.search_fn(q, 5):
                    key = r.url.split("#")[0].split("?")[0].rstrip("/")
                    host = urlparse(key).netloc.lower()
                    if host in (
                        "arxiv.org", "www.arxiv.org",
                        "ar5iv.labs.arxiv.org", "ar5iv.org",
                        "export.arxiv.org"
                    ):
                        match = re.search(
                            r"/(?:abs|html|pdf)/(\d{4}\.\d{4,5})",
                            key
                        )
                        if match:
                            key = "arxiv:" + match.group(1)
                    if key in seen:
                        continue
                    seen.add(key)
                    results.append(r.to_dict() if hasattr(r, "to_dict") else dict(r))
            s.trace.event("web_research", "info", queries=qs, raw_results=len(results))
            if not results:
                s.resources = []
                s.warnings.append("Web search returned no results (offline or blocked); the package has no external links.")
                s.trace.event("web_research", "warn", message="no results")
                return
            results.sort(key=lambda r: -any(g in r["url"].lower() for g in GOOD_DOMAINS))
            results = results[:8]
            if Config.WEB_VERIFY_URLS:
                alive = [r for r in results if self.verify_fn(r["url"])]
                if len(alive) >= 3:
                    results = alive
            try:
                data = self._json(prompts.justify_resources(title, s.concepts, results), max_tokens=700)
                why = {int(i["index"]): i for i in data.get("items", []) if isinstance(i, dict) and str(i.get("index", "")).isdigit()}
            except LLMError:
                raise
            except Exception:
                why = {}
            final = []
            for i, r in enumerate(results):
                w = why.get(i)
                if not w and why:        # LLM skipped it as irrelevant
                    continue
                final.append({"title": r["title"][:120] or urlparse(r["url"]).netloc, "url": r["url"],
                              "why": (w or {}).get("why") or (r["snippet"][:160] or "Related to the lecture topic."),
                              "concept": (w or {}).get("concept", "")})
            if len(final) < 3:
                used = {r["url"] for r in final}
                for r in results:
                    if r["url"] in used:
                        continue
                    if not self.verify_fn(r["url"]):
                        continue
                    final.append({
                        "title": r["title"][:120] or urlparse(r["url"]).netloc,
                        "url": r["url"],
                        "why": r["snippet"][:200] or "Additional search result; review before teaching.",
                        "concept": ""
                    })
                    used.add(r["url"])
                    if len(final) >= 3:
                        break

            s.resources = final[:6]
            if len(s.resources) < 3:
                s.warnings.append(f"Only {len(s.resources)} supporting resource(s) were found.")

    # --------------------------------------------------------------------------- 5. translate / email
    def translate_plan(self, s):
        lang = s.params["language"]
        if lang == "en":
            return
        code = "hy" if lang == "en+hy" else lang
        with s.trace.step("translate", language=code):
            plan = s.plan
            payload = {"title": plan["title"], "objectives": plan["objectives"], "recap": plan["recap"],
                       "segments": [{"title": x["title"], "activity": x["activity"], "examples": x["examples"]} for x in plan["segments"]],
                       "exercises": [{"title": x["title"], "prompt": x["prompt"], "solution_hint": x["solution_hint"]} for x in plan["exercises"]]}
            try:
                t = self._json(prompts.translate(payload, LANGS[code]), max_tokens=3000)
                assert len(t["segments"]) == len(plan["segments"]) and len(t["exercises"]) == len(plan["exercises"])
                assert len(t["objectives"]) == len(plan["objectives"])
            except LLMError:
                raise
            except Exception as e:
                s.warnings.append(f"Translation to {LANGS[code]} failed; the package is in English.")
                s.trace.event("translate", "warn", message=str(e))
                s.params["language"] = "en"
                return
            tp = dict(plan)
            tp.update(title=str(t["title"]), objectives=[str(x) for x in t["objectives"]], recap=str(t["recap"]))
            tp["segments"] = [dict(a, title=str(b.get("title", a["title"])), activity=str(b.get("activity", a["activity"])),
                                   examples=[str(x) for x in b.get("examples", a["examples"])])
                              for a, b in zip(plan["segments"], t["segments"])]
            tp["exercises"] = [dict(a, title=str(b.get("title", a["title"])), prompt=str(b.get("prompt", a["prompt"])),
                                    solution_hint=str(b.get("solution_hint", a["solution_hint"])))
                               for a, b in zip(plan["exercises"], t["exercises"])]
            s.plan_translated = tp

    def draft_email(self, s):
        p = s.params
        lang_code = "hy" if p["language"] == "en+hy" else p["language"]
        title = (s.plan_translated or s.plan)["title"]
        with s.trace.step("email_draft"):
            try:
                d = self._json(prompts.email_draft(title, p["audience"], p["duration"], len(s.resources), LANGS[lang_code]), max_tokens=500)
                subject, body = str(d["subject"]).strip(), str(d["body"]).strip()
                assert subject and len(body) > 40
            except LLMError:
                raise
            except Exception as e:
                s.trace.event("email_draft", "warn", message=f"template email used: {e}")
                subject = f"Teaching package: {title}"
                body = (f"Hello,\n\nPlease find attached a {p['duration']}-minute teaching plan on \"{title}\" for {p['audience']}, "
                        f"including learning objectives, a timed schedule, exercises and {len(s.resources)} supporting resources.\n\n"
                        f"The attachment is a Markdown file.\n\nBest regards,\nTeaching Assistant Bot")
            body = re.sub(r"https?://\S+", "", body)  # the email text never carries model-invented links
            s.email_subject, s.email_body = subject[:150], body

    # ------------------------------------------------------------------------------- 6. rendering
    def render_markdown(self, s):
        out = self._render_plan(s, s.plan, "English")
        if s.plan_translated:
            out += "\n\n---\n\n" + self._render_plan(s, s.plan_translated, LANGS["hy" if s.params["language"] == "en+hy" else s.params["language"]], include_meta=False)
        if s.params["language"] in ("hy", "ru"):   # single-language output: show only the translation
            out = self._render_plan(s, s.plan_translated, LANGS[s.params["language"]])
        res = ["\n## Supporting resources (found via web search)\n"]
        for i, r in enumerate(s.resources, 1):
            res.append(f"{i}. **[W{i}]** [{r['title']}]({r['url']}): {r['why']}")
        if not s.resources:
            res.append("_No external resources could be retrieved (web search unavailable)._")
        g = s.plan["_grounding"]
        notes = ["\n## Grounding & limitations\n",
                 f"- Slide references are shown where available. Automatic lexical grounding score vs. the slides: **{g['mean']:.2f}** (1.0 = every content word appears in the slides).",
                 "- Labels in the timeline: *slides* = mostly supported by the cited slides; *partly slides* = partly supported; *model knowledge* = added by the LLM, verify before teaching.",
                 "- External resources come from a live web search and were not read in full by the model; [W#] markers refer to the list above."]
        for w in s.warnings:
            notes.append(f"- Note: {w}")
        s.report_md = out + "\n" + "\n".join(res) + "\n" + "\n".join(notes) + "\n"

    @staticmethod
    def _render_plan(s, plan, lang_name, include_meta=True):
        g = s.plan["_grounding"]
        L = [f"# {plan['title']}", ""]
        if include_meta:
            L += [f"- **Audience:** {s.params['audience']}", f"- **Duration:** {s.params['duration']} minutes",
                  f"- **Language:** {lang_name}", f"- **Source slides:** {s.deck_name} ({len(s.pages)} extracted slides; original slide numbers preserved)",
                  f"- **Generated:** {datetime.date.today().isoformat()} by a local LLM ({Config.LLM_MODEL})", ""]
        else:
            L += [f"_({lang_name} version)_", ""]
        L += ["## Learning objectives", ""] + [f"{i}. {o}" for i, o in enumerate(plan["objectives"], 1)]
        L += ["", "## Timed plan", "", "| Time | Segment | What to do | Slides | Source |", "|---|---|---|---|---|"]
        t = 0
        for sg, gr in zip(plan["segments"], g["segments"]):
            refs = ", ".join(f"S{n}" for n in sg["slides"]) or "-"
            act = sg["activity"].replace("|", "/").replace("\n", " ")
            L.append(f"| {t}-{t + sg['minutes']} min | **{sg['title']}** ({sg['kind']}) | {act} | {refs} | {gr['label']} |")
            t += sg["minutes"]
        ex_lines = [(sg["title"], e) for sg in plan["segments"] for e in sg["examples"]]
        if ex_lines:
            L += ["", "## Worked examples", ""] + [f"- *{t_}:* {e}" for t_, e in ex_lines]
        L += ["", "## Exercises", ""]
        for i, e in enumerate(plan["exercises"], 1):
            refs = ", ".join(f"S{n}" for n in e["slides"]) or "-"
            L += [f"**Exercise {i}: {e['title']}** (slides {refs})", "", e["prompt"], "", f"*Hint:* {e['solution_hint']}", ""]
        L += ["## Recap", "", plan["recap"]]
        return "\n".join(L)

    def preview_text(self, s, max_len=3500):
        pl = s.plan_translated if (s.plan_translated and s.params["language"] != "en+hy") else s.plan
        lines = [f"PREVIEW: {pl['title']}", f"{s.params['duration']} min | {s.params['audience']} | lang: {s.params['language']}", "",
                 "Objectives:"] + [f"  {i}. {o}" for i, o in enumerate(pl["objectives"], 1)] + ["", "Timeline:"]
        t = 0
        for sg in pl["segments"]:
            lines.append(f"  {t}-{t + sg['minutes']}' {sg['title']} [{', '.join('S%d' % n for n in sg['slides']) or '-'}]")
            t += sg["minutes"]
        lines += ["", f"Exercises: {len(pl['exercises'])} | Resources: {len(s.resources)} | grounding: {s.plan['_grounding']['mean']:.2f}"]
        for i, r in enumerate(s.resources[:5], 1):
            lines.append(f"  [W{i}] {r['title'][:60]} - {r['url']}")
        for w in s.warnings:
            lines.append(f"! {w}")
        lines += ["", "EMAIL", f"To: {s.params['email']}", f"Subject: {s.email_subject}", "", s.email_body,
                  "", "(Full plan attached as plan.md)"]
        return "\n".join(lines)[:max_len]

    # ------------------------------------------------------------------------------ full workflow
    def run_plan(self, s, notify=lambda m: None):
        notify("1/6 Summarizing slides...")
        self.summarize(s)
        notify("2/6 Building concept map...")
        self.concept_map(s)
        notify("3/6 Drafting the teaching plan (retrieving relevant slides)...")
        self.build_plan(s)          # includes the revision loop (step 4)
        notify("4/6 Researching the web for supporting resources...")
        self.research(s)
        if s.params["language"] != "en":
            notify("5/6 Translating...")
            self.translate_plan(s)
        notify("6/6 Drafting the email and preview...")
        self.draft_email(s)
        self.render_markdown(s)

    def run_research_only(self, s, topic=None, notify=lambda m: None):
        if s.pages and not s.concepts:
            notify("Summarizing slides to find the topic...")
            self.summarize(s)
            self.concept_map(s)
        elif not s.pages:
            s.concepts = [{"name": topic, "slides": [], "prerequisites": []}]
            s.deck_title = topic
        notify("Searching the web...")
        self.research(s, topic)

    def send(self, s):
        return email_tool.send_email(s.params["email"], s.email_subject, s.email_body,
                                     {"plan.md": s.report_md})
