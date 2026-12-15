"""Bonus: render logs/traces/*.jsonl into a single static HTML dashboard (logs/dashboard.html)."""
import glob
import html
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import Config


def main():
    rows = []
    for path in sorted(glob.glob(os.path.join(Config.LOG_DIR, "traces", "*.jsonl")))[-20:]:
        ev = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
        body = "".join(f"<tr class='{html.escape(e['status'])}'><td>{html.escape(e['step'])}</td><td>{html.escape(e['status'])}</td>"
                       f"<td>{e.get('seconds', '')}</td><td><code>{html.escape(json.dumps({k: v for k, v in e.items() if k not in ('ts', 'step', 'status', 'seconds')}, ensure_ascii=False)[:300])}</code></td></tr>" for e in ev)
        rows.append(f"<h3>{html.escape(os.path.basename(path))}</h3><table><tr><th>step</th><th>status</th><th>sec</th><th>details</th></tr>{body}</table>")
    page = ("<html><head><meta charset='utf-8'><style>body{font-family:sans-serif;margin:2em}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:4px 8px}"
            "tr.error{background:#fdd}tr.warn{background:#ffd}tr.ok{background:#efe}</style></head><body><h1>Agent traces</h1>" + "".join(rows) + "</body></html>")
    out = os.path.join(Config.LOG_DIR, "dashboard.html")
    os.makedirs(Config.LOG_DIR, exist_ok=True)
    open(out, "w", encoding="utf-8").write(page); print("written", out)


if __name__ == "__main__":
    main()
