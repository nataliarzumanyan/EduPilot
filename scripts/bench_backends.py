"""Bonus: compare two OpenAI-compatible backends (e.g. vLLM on :8000 vs llama.cpp on :8080) on latency/throughput.

  python scripts/bench_backends.py --a http://localhost:8000/v1 --b http://localhost:8080/v1 --model-a NAME --model-b NAME
Prints tokens/s and seconds for the same 3 prompts so you can paste a table into the report.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from llm_backend import LLMBackend

PROMPTS = ["Explain BM25 in 100 words.", "List 5 learning objectives for a lecture on dense passage retrieval.",
           "Write a JSON object with keys title and objectives for a 60 minute class on RAG."]


def bench(url, model):
    llm = LLMBackend(base_url=url, model=model)
    t0 = time.time()
    for p in PROMPTS:
        llm.generate([{"role": "user", "content": p}], temperature=0.2, max_tokens=300)
    dt = time.time() - t0
    return dt, llm.stats["completion_tokens"] / dt if dt else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in "ab":
        ap.add_argument(f"--{k}", required=True); ap.add_argument(f"--model-{k}", required=True)
    a = ap.parse_args()
    print("| backend | total s | completion tok/s |\n|---|---|---|")
    for name, url, m in (("A", a.a, a.model_a), ("B", a.b, a.model_b)):
        dt, tps = bench(url, m)
        print(f"| {name} ({url}) | {dt:.1f} | {tps:.1f} |")
