"""LLM backend abstraction.

Both vLLM (`vllm serve ...`) and llama.cpp (`llama-server ...`) expose an OpenAI-compatible
`/v1/chat/completions` endpoint, so one thin client covers both. The rest of the application only
ever calls `generate(messages, temperature, max_tokens)` (or `generate_json`), which makes the
backend swappable: change LLM_BASE_URL / LLM_MODEL in .env, nothing else.
"""
import json
import logging
import re
import time

import requests

from config import Config

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


def approx_tokens(text: str) -> int:
    return max(1, int(len(text) / 3.5))


def strip_reasoning(text: str) -> str:
    """Remove <think>...</think> blocks emitted by reasoning models (e.g. Qwen3, DeepSeek-R1)."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def extract_json(text: str):
    """Pull the first balanced JSON object/array out of a model reply (handles ``` fences, chatter)."""
    text = strip_reasoning(text)
    text = re.sub(r"```(?:json)?", "", text)
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise ValueError("no JSON found in model output")
    start = min(starts)
    open_c = text[start]
    close_c = "}" if open_c == "{" else "]"
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_c:
            depth += 1
        elif ch == close_c:
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("unbalanced JSON in model output")


class LLMBackend:
    def __init__(self, base_url=None, model=None, api_key=None, timeout=None, max_retries=2):
        self.base_url = (base_url or Config.LLM_BASE_URL).rstrip("/")
        self.model = model or Config.LLM_MODEL
        self.api_key = api_key or Config.LLM_API_KEY
        self.timeout = timeout or Config.LLM_TIMEOUT
        self.max_retries = max_retries
        self.stats = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "seconds": 0.0}

    # -- public API -----------------------------------------------------------------------
    def generate(self, messages, temperature=0.3, max_tokens=1024, json_mode=False) -> str:
        payload = {"model": self.model, "messages": messages, "temperature": temperature,
                   "max_tokens": max_tokens}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        last_err = None
        for attempt in range(self.max_retries + 1):
            t0 = time.time()
            try:
                r = requests.post(f"{self.base_url}/chat/completions", json=payload,
                                  headers={"Authorization": f"Bearer {self.api_key}"},
                                  timeout=self.timeout)
                if r.status_code == 400 and json_mode:  # server without response_format support
                    payload.pop("response_format", None)
                    continue
                r.raise_for_status()
                data = r.json()
                text = data["choices"][0]["message"]["content"] or ""
                usage = data.get("usage", {})
                self.stats["calls"] += 1
                self.stats["prompt_tokens"] += usage.get("prompt_tokens", 0)
                self.stats["completion_tokens"] += usage.get("completion_tokens", 0)
                self.stats["seconds"] += time.time() - t0
                return strip_reasoning(text)
            except (requests.RequestException, KeyError, ValueError) as e:
                last_err = e
                log.warning("LLM call failed (attempt %d): %s", attempt + 1, e)
                time.sleep(min(2 ** attempt, 5))
        raise LLMError(f"LLM backend unreachable or failed: {last_err}")

    def generate_json(self, messages, temperature=0.2, max_tokens=1500):
        """Generate and parse JSON; on a parse failure ask the model once to repair its output."""
        raw = self.generate(messages, temperature, max_tokens, json_mode=True)
        try:
            return extract_json(raw)
        except Exception as e:
            log.warning("JSON parse failed (%s); asking for repair", e)
            repair = messages + [{"role": "assistant", "content": raw[:3000]},
                                 {"role": "user", "content": "That was not valid JSON. Reply again with ONLY the valid JSON object."}]
            return extract_json(self.generate(repair, 0.0, max_tokens, json_mode=True))

    def healthcheck(self) -> bool:
        try:
            r = requests.get(f"{self.base_url}/models", timeout=5)
            return r.ok
        except requests.RequestException:
            return False


def get_backend():
    if Config.LLM_BACKEND == "mock":
        from mock_backend import MockBackend
        return MockBackend()
    return LLMBackend()
