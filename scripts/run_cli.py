"""Run the whole pipeline without Telegram (for generating examples/sample_output.md and for debugging).

  python scripts/run_cli.py slides.pdf --duration 90 --audience "MSc NLP students" --language en --email me@uni.edu --out examples/sample_output.md
Use LLM_BACKEND=mock for an offline format demo (not for the submission).
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.orchestrator import TeachingAgent
from agents.state import Session
from config import Config
from llm_backend import get_backend
from tools.logger import TraceLogger


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slides"); ap.add_argument("--duration", type=int, default=90)
    ap.add_argument("--audience", default="university students"); ap.add_argument("--language", default="en")
    ap.add_argument("--email", default="demo@example.com"); ap.add_argument("--out", default="examples/sample_output.md")
    a = ap.parse_args()
    llm = get_backend()
    agent = TeachingAgent(llm)
    s = Session(chat_id=0)
    s.trace = TraceLogger(f"cli-{int(time.time())}")
    s.params = {"duration": a.duration, "audience": a.audience, "language": a.language, "email": a.email}
    t0 = time.time()
    agent.ingest(s, a.slides, os.path.basename(a.slides))
    agent.run_plan(s, notify=print)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    open(a.out, "w", encoding="utf-8").write(s.report_md)
    print(agent.preview_text(s))
    print(f"\nTotal {time.time() - t0:.1f}s | LLM stats {llm.stats} | model={Config.LLM_MODEL} backend={Config.LLM_BACKEND}")
    print("Trace:", s.trace.path, "| report:", a.out)


if __name__ == "__main__":
    main()
