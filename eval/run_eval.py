"""Evaluation harness: runs the required test cases and writes eval/results.md.

  python eval/run_eval.py --slides path/to/real_lecture.pdf          # uses your real LLM + web search
  LLM_BACKEND=mock python eval/run_eval.py --slides examples/sample_slides.pdf --offline   # smoke test
Cases: T1 functional, T2 grounding, T3 bad file, T4 missing/invalid email, T5 failed web search, T6 latency.
"""
import argparse
import glob
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.orchestrator import TeachingAgent
from agents.state import Session
from config import Config
from llm_backend import get_backend
from tools import email_tool
from tools.logger import TraceLogger
from tools.slides import SlideError
from tools.web_search import WebResult


def fresh(agent, path, **p):
    s = Session(chat_id=0); s.trace = TraceLogger(f"eval-{int(time.time() * 1000)}")
    s.params = {"duration": 60, "audience": "MSc students", "language": "en", "email": "eval@example.com", **p}
    agent.ingest(s, path, os.path.basename(path))
    return s


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--slides", required=True); ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    a.slides = os.path.abspath(a.slides)
    Config.EMAIL_DRY_RUN = True
    llm = get_backend()
    search_fn = (lambda q, n=5: [WebResult(f"Offline result {i}", f"https://example.org/{i}", "stub") for i in range(4)]) if a.offline else None
    agent = TeachingAgent(llm, search_fn=search_fn)
    rows, detail = [], []
    tmp = tempfile.mkdtemp(); os.chdir(tmp)

    # T1 functional + T6 latency
    t0 = time.time(); s = fresh(agent, a.slides)
    agent.run_plan(s); total = time.time() - t0
    ok = (sum(x["minutes"] for x in s.plan["segments"]) == 60 and len(s.plan["exercises"]) >= 1 and len(s.plan["objectives"]) >= 3
          and len(s.resources) >= 3 and bool(s.report_md))
    status = email_tool.send_email(s.params["email"], s.email_subject, s.email_body, {"plan.md": s.report_md})
    rows.append(("T1 Functional: upload->plan->research->preview->email", "PASS" if ok and "DRY RUN" in status else "FAIL",
                 f"{len(s.plan['segments'])} segments, {len(s.plan['exercises'])} exercise(s), {len(s.resources)} resources"))
    steps = {}
    for e in s.trace.events:
        if e["status"] == "ok":
            steps[e["step"]] = e.get("seconds")
    rows.append(("T6 Latency", "INFO", f"total {total:.0f}s; " + ", ".join(f"{k} {v}s" for k, v in steps.items()) +
                 f"; LLM calls {llm.stats['calls']}, tokens {llm.stats['prompt_tokens']}+{llm.stats['completion_tokens']}"))

    # T2 grounding
    g = s.plan["_grounding"]; labels = [x["label"] for x in g["segments"]]
    valid = {p.number for p in s.pages}
    refs_ok = all(n in valid for sg in s.plan["segments"] for n in sg["slides"])
    rows.append(("T2 Grounding: slide refs valid + lexical grounding", "PASS" if refs_ok and g["mean"] >= 0.3 else "REVIEW",
                 f"mean grounding {g['mean']}; segment labels {dict((l, labels.count(l)) for l in set(labels))}; all slide refs exist: {refs_ok}"))
    detail.append("### Manually verify (for the report)\nPick 3 claims from the sample output and mark each as slide-based [S#] or web-based [W#] "
                  "by opening the slide / link. Record them here.\n")

    # T3 bad file
    bad = os.path.join(tmp, "bad.pdf"); open(bad, "w").write("not a pdf")
    try:
        fresh(agent, bad); rows.append(("T3 Failure: corrupted file", "FAIL", "no error raised"))
    except SlideError as e:
        rows.append(("T3 Failure: corrupted file", "PASS", f"clean error: '{e}'"))

    # T4 missing/invalid email
    try:
        email_tool.send_email("not-an-email", "s", "b"); rows.append(("T4 Failure: invalid email", "FAIL", "sent"))
    except email_tool.EmailError as e:
        rows.append(("T4 Failure: invalid email", "PASS", f"blocked: '{e}'"))

    # T5 failed web search
    agent2 = TeachingAgent(llm, search_fn=lambda q, n=5: [])
    s2 = fresh(agent2, a.slides); agent2.run_plan(s2)
    rows.append(("T5 Failure: web search returns nothing", "PASS" if s2.report_md and not s2.resources and any("Web search" in w for w in s2.warnings) else "FAIL",
                 "report still produced; warning: " + next((w for w in s2.warnings if "Web search" in w), "none")))

    out = ["# Evaluation results", "", f"Backend: `{Config.LLM_BACKEND}`, model `{Config.LLM_MODEL}`, context {Config.LLM_CONTEXT_TOKENS} tokens.", "",
           "| Test | Result | Notes |", "|---|---|---|"] + [f"| {n} | {r} | {d} |" for n, r, d in rows] + [""] + detail
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval", "results.md")
    open(path, "w", encoding="utf-8").write("\n".join(out))
    print("\n".join(out)); print("written", path)


if __name__ == "__main__":
    main()
