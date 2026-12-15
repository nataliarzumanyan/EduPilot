"""Tool 4: logging / status. Every agent step is appended to logs/traces/<run_id>.jsonl and mirrored in memory
so `/status` can show progress and `scripts/trace_viewer.py` can render a dashboard."""
import json
import logging
import os
import time
from contextlib import contextmanager

from config import Config


def setup_logging():
    os.makedirs(Config.LOG_DIR, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(os.path.join(Config.LOG_DIR, "bot.log"))])


class TraceLogger:
    def __init__(self, run_id: str, directory=None):
        self.run_id = run_id
        self.dir = os.path.join(directory or Config.LOG_DIR, "traces")
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, f"{run_id}.jsonl")
        self.events = []
        self.current = None

    def event(self, step, status, **data):
        rec = {"ts": round(time.time(), 3), "step": step, "status": status, **data}
        self.events.append(rec)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    @contextmanager
    def step(self, name, **data):
        self.current = name
        t0 = time.time()
        self.event(name, "start", **data)
        try:
            yield
        except Exception as e:
            self.event(name, "error", seconds=round(time.time() - t0, 2), error=f"{type(e).__name__}: {e}")
            raise
        else:
            self.event(name, "ok", seconds=round(time.time() - t0, 2))
        finally:
            self.current = None

    def summary(self):
        done = [e for e in self.events if e["status"] in ("ok", "error")]
        return [f"{e['step']}: {e['status']} ({e.get('seconds', '?')}s)" for e in done]

    def last_error(self):
        errs = [e for e in self.events if e["status"] == "error" or e["status"] == "warn"]
        return errs[-1].get("error") or errs[-1].get("message") if errs else None
