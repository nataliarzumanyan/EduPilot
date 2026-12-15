import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from llm_backend import LLMBackend, LLMError, extract_json


def serve(handler_fn):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n))
            code, payload = handler_fn(body)
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps(payload).encode())
        def log_message(self, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def ok(text):
    return 200, {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 5, "completion_tokens": 7}}


class LLMTests(unittest.TestCase):
    def test_generate_and_stats(self):
        srv = serve(lambda b: ok("hello"))
        llm = LLMBackend(base_url=f"http://127.0.0.1:{srv.server_port}/v1", model="m")
        self.assertEqual(llm.generate([{"role": "user", "content": "hi"}]), "hello")
        self.assertEqual(llm.stats["completion_tokens"], 7)
        srv.shutdown()

    def test_json_mode_fallback_when_unsupported(self):
        def h(b):
            return (400, {"error": "no response_format"}) if "response_format" in b else ok('{"a": 1}')
        srv = serve(h)
        llm = LLMBackend(base_url=f"http://127.0.0.1:{srv.server_port}/v1", model="m")
        self.assertEqual(llm.generate_json([{"role": "user", "content": "x"}]), {"a": 1})
        srv.shutdown()

    def test_repair_on_invalid_json(self):
        calls = []
        def h(b):
            calls.append(1)
            return ok("not json") if len(calls) == 1 else ok('```json\n{"ok": true}\n```')
        srv = serve(h)
        llm = LLMBackend(base_url=f"http://127.0.0.1:{srv.server_port}/v1", model="m")
        self.assertEqual(llm.generate_json([{"role": "user", "content": "x"}]), {"ok": True})
        srv.shutdown()

    def test_unreachable_raises_llmerror(self):
        llm = LLMBackend(base_url="http://127.0.0.1:9/v1", model="m", timeout=1, max_retries=0)
        with self.assertRaises(LLMError):
            llm.generate([{"role": "user", "content": "x"}])

    def test_extract_json_variants(self):
        self.assertEqual(extract_json('<think>hmm {"x":0}</think> Sure!\n```json\n{"a": [1, {"b": "}"}]}\n```'), {"a": [1, {"b": "}"}]})
        with self.assertRaises(ValueError):
            extract_json("nothing here")


if __name__ == "__main__":
    unittest.main()
