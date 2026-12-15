"""Telegram front-end. Talks to the Telegram Bot API directly over HTTPS (long polling) with `requests`, so there is
no framework dependency and the whole conversation flow can be unit-tested with a fake API object.

Run:  python bot.py
"""
import json
import logging
import os
import re
import shlex
import threading
import time

import requests

from agents import state as st
from agents.orchestrator import LANGS, TeachingAgent, parse_language
from agents.state import Session
from config import Config
from llm_backend import LLMError, get_backend
from tools.email_tool import EmailError, valid_email
from tools.logger import TraceLogger, setup_logging
from tools.slides import SlideError

log = logging.getLogger("bot")

HELP = """Commands
/start - introduction and example
/help - this message
/plan - build a lesson plan from your uploaded slides
        optional inline form: /plan duration=90 audience="MSc NLP students" language=en email=me@uni.edu
/research [topic] - compact list of supporting web resources (uses your slides, or the topic you give)
/status - uploaded file, current step, errors
/edit <instruction> - revise the previewed plan (e.g. /edit add a 5 minute quiz)
/send - email the previewed package (asks no further questions; only works after a preview)
/cancel - discard the current result

Limits: PDF (or PPTX) with selectable text, up to {mb} MB and {n} slides. Scanned images are not supported (no OCR).
Languages: en, hy (Armenian), ru, or en+hy (bilingual). Planning takes about 1-5 minutes on a local model."""

START = """Hi! I am a teaching assistant that turns lecture slides into a ready-to-teach package.

1. Upload your slides (PDF or PPTX)
2. Send /plan and answer 4 short questions: duration, audience, output language, recipient email
3. I read the slides, plan the class, research the web, and show you a preview
4. Nothing is emailed until you press Send (or type /send)

Example: /plan duration=90 audience="undergraduate NLP students" language=en email=you@example.com
Type /help for all commands."""

PROMPTS = {
    "duration": "How long is the class, in minutes? (10-240)",
    "audience": "Who is the audience? (e.g. 'MSc students with ML background')",
    "language": "Output language? en / hy (Armenian) / ru / en+hy (bilingual)",
    "email": "Which email address should receive the package?",
}


class TelegramError(Exception):
    pass


class TelegramAPI:
    def __init__(self, token):
        self.url = f"https://api.telegram.org/bot{token}"
        self.file_url = f"https://api.telegram.org/file/bot{token}"

    def call(self, method, http_timeout=60, **params):
        try:
            r = requests.post(f"{self.url}/{method}", json=params, timeout=http_timeout)
            data = r.json()
        except (requests.RequestException, ValueError) as e:
            raise TelegramError(str(type(e).__name__))
        if not data.get("ok"):
            raise TelegramError(data.get("description", "unknown error"))
        return data["result"]

    def get_updates(self, offset, timeout=30):
        return self.call("getUpdates", http_timeout=timeout + 10, offset=offset, timeout=timeout,
                         allowed_updates=["message", "callback_query"])

    def send_message(self, chat_id, text, reply_markup=None):
        for i in range(0, max(1, len(text)), 4000):
            params = {"chat_id": chat_id, "text": text[i:i + 4000] or "(empty)"}
            if reply_markup and i + 4000 >= len(text):
                params["reply_markup"] = reply_markup
            self.call("sendMessage", **params)

    def send_document(self, chat_id, filename, content: bytes, caption=""):
        r = requests.post(f"{self.url}/sendDocument", data={"chat_id": chat_id, "caption": caption[:900]},
                          files={"document": (filename, content)}, timeout=60)
        if not r.ok:
            raise TelegramError(r.text[:200])

    def answer_callback(self, cb_id):
        try:
            self.call("answerCallbackQuery", callback_query_id=cb_id)
        except TelegramError:
            pass

    def download_file(self, file_id, dest):
        info = self.call("getFile", file_id=file_id)
        r = requests.get(f"{self.file_url}/{info['file_path']}", timeout=120)
        r.raise_for_status()
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(r.content)


def parse_param(name, value):
    """Validate one parameter. Returns (clean_value, error_message)."""
    value = (value or "").strip()
    if name == "duration":
        m = re.search(r"\d+", value)
        if not m or not 10 <= int(m.group()) <= 240:
            return None, "Please give a duration between 10 and 240 minutes (e.g. 90)."
        return int(m.group()), None
    if name == "audience":
        return (value[:200], None) if len(value) >= 3 else (None, "Please describe the audience in a few words.")
    if name == "language":
        code = parse_language(value)
        return (code, None) if code else (None, "Supported languages: en, hy, ru, en+hy.")
    if name == "email":
        return (value, None) if valid_email(value) else (None, "That does not look like a valid email address. Try again.")
    return None, "Unknown parameter."


SEND_KB = {"inline_keyboard": [[{"text": "Send email", "callback_data": "send"}, {"text": "Cancel", "callback_data": "cancel"}]]}


class Bot:
    def __init__(self, api, agent, run_async=True):
        self.api, self.agent, self.run_async = api, agent, run_async
        self.sessions = {}

    # ------------------------------------------------------------------ plumbing
    def session(self, chat_id) -> Session:
        if chat_id not in self.sessions:
            self.sessions[chat_id] = Session(chat_id=chat_id)
        return self.sessions[chat_id]

    def say(self, chat_id, text, **kw):
        try:
            self.api.send_message(chat_id, text, **kw)
        except TelegramError as e:
            log.error("send_message failed: %s", e)

    def _spawn(self, fn, *a):
        if self.run_async:
            threading.Thread(target=fn, args=a, daemon=True).start()
        else:
            fn(*a)

    def handle_update(self, upd):
        try:
            if "callback_query" in upd:
                return self._callback(upd["callback_query"])
            msg = upd.get("message")
            if not msg:
                return
            chat_id = msg["chat"]["id"]
            if Config.ALLOWED_CHAT_IDS and chat_id not in Config.ALLOWED_CHAT_IDS:
                return self.say(chat_id, "Sorry, this bot is private.")
            if "document" in msg:
                return self._document(chat_id, msg)
            text = (msg.get("text") or "").strip()
            if text.startswith("/"):
                return self._command(chat_id, text)
            if text:
                return self._free_text(chat_id, text)
            self.say(chat_id, "Please send slides as a PDF/PPTX document (not as a photo), or use /help.")
        except Exception:  # never let one bad update kill the polling loop
            log.exception("error while handling update")

    # ---------------------------------------------------------------- uploads
    def _document(self, chat_id, msg):
        s = self.session(chat_id)
        if s.state == st.WORKING:
            return self.say(chat_id, "I am still working on your previous request. Check /status.")
        doc = msg["document"]
        name = os.path.basename(doc.get("file_name") or "slides.pdf")
        ext = os.path.splitext(name)[1].lower()
        if ext not in (".pdf", ".pptx"):
            return self.say(chat_id, "Unsupported file type. Please upload a PDF (or PPTX).")
        if doc.get("file_size", 0) > Config.MAX_UPLOAD_MB * 1024 * 1024:
            return self.say(chat_id, f"File too large (limit {Config.MAX_UPLOAD_MB} MB).")
        safe = re.sub(r"[^\w.\-]", "_", name)
        dest = os.path.join(Config.DATA_DIR, "uploads", str(chat_id), f"{int(time.time())}_{safe}")
        self.say(chat_id, f"Received {name}. Parsing...")
        try:
            self.api.download_file(doc["file_id"], dest)
        except Exception as e:
            log.error("download failed: %s", e)
            return self.say(chat_id, "I could not download that file from Telegram. Please try again.")
        s.trace = TraceLogger(f"{chat_id}-{int(time.time())}")
        try:
            self.agent.ingest(s, dest, name)
        except SlideError as e:
            s.errors.append(str(e))
            s.trace.event("slide_parse", "warn", message=str(e))
            return self.say(chat_id, f"Could not use that file: {e}")
        s.state = st.READY
        first = s.pages[0].title or "(no title)"
        self.say(chat_id, f"Parsed {len(s.pages)} slides (first line: \"{first}\"). Send /plan to build a lesson plan, "
                          f"or /research to look for supporting resources.")

    # --------------------------------------------------------------- commands
    def _command(self, chat_id, text):
        cmd, _, arg = text.partition(" ")
        cmd = cmd.split("@")[0].lower()
        s = self.session(chat_id)
        handlers = {"/start": lambda: self.say(chat_id, START), "/help": lambda: self.say(chat_id, HELP.format(mb=Config.MAX_UPLOAD_MB, n=Config.MAX_SLIDES)),
                    "/plan": lambda: self._plan(chat_id, s, arg), "/research": lambda: self._research(chat_id, s, arg),
                    "/status": lambda: self._status(chat_id, s), "/send": lambda: self._send(chat_id, s),
                    "/edit": lambda: self._edit(chat_id, s, arg), "/cancel": lambda: self._cancel(chat_id, s)}
        if cmd in handlers:
            handlers[cmd]()
        else:
            self.say(chat_id, "Unknown command. Type /help.")

    def _plan(self, chat_id, s, arg):
        if s.state == st.WORKING:
            return self.say(chat_id, "Already working on it. See /status.")
        if not s.pages:
            return self.say(chat_id, "Please upload your lecture slides (PDF) first, then send /plan.")
        s.state = st.COLLECTING
        if arg.strip():
            try:
                tokens = shlex.split(arg)
            except ValueError:
                return self.say(chat_id, "Could not parse the arguments (check your quotes).")
            for t in tokens:
                k, sep, v = t.partition("=")
                key = {"dur": "duration", "lang": "language"}.get(k.lower(), k.lower())
                if sep and key in PROMPTS:
                    val, err = parse_param(key, v)
                    if err:
                        self.say(chat_id, f"{key}: {err}")
                    else:
                        s.params[key] = val
        self._ask_or_run(chat_id, s)

    def _ask_or_run(self, chat_id, s):
        missing = s.missing_params()
        if missing:
            s.state = st.COLLECTING
            return self.say(chat_id, PROMPTS[missing[0]])
        s.state = st.WORKING
        self.say(chat_id, f"Starting: {s.params['duration']} min, {s.params['audience']}, language {s.params['language']}, "
                          f"to {s.params['email']}. This takes a few minutes; I will keep you posted.")
        self._spawn(self._run_plan, chat_id)

    def _free_text(self, chat_id, text):
        s = self.session(chat_id)
        if s.state == st.COLLECTING and s.missing_params():
            key = s.missing_params()[0]
            val, err = parse_param(key, text)
            if err:
                return self.say(chat_id, err)
            s.params[key] = val
            return self._ask_or_run(chat_id, s)
        if s.state == st.PREVIEW:
            return self.say(chat_id, "Use the buttons or /send to email, /edit <instruction> to change the plan, /cancel to discard.")
        self.say(chat_id, "Upload slides (PDF) and send /plan, or type /help.")

    # ---------------------------------------------------------- pipeline thread
    def _notify(self, chat_id):
        return lambda m: self.say(chat_id, m)

    def _run_plan(self, chat_id):
        s = self.session(chat_id)
        with s.lock:
            try:
                self.agent.run_plan(s, self._notify(chat_id))
            except LLMError as e:
                log.error("LLM failure: %s", e)
                s.errors.append(str(e)); s.state = st.READY
                return self.say(chat_id, "The local LLM server is not reachable or failed. Make sure vLLM / llama.cpp is running "
                                         "(see README), then send /plan again. Your slides and answers are kept.")
            except Exception as e:
                log.exception("pipeline failed")
                s.errors.append(f"{type(e).__name__}: {e}"); s.state = st.READY
                return self.say(chat_id, f"Something went wrong ({type(e).__name__}). Details are in /status. Try /plan again.")
            self._show_preview(chat_id, s)

    def _show_preview(self, chat_id, s):
        s.state = st.PREVIEW
        self.say(chat_id, self.agent.preview_text(s))
        try:
            self.api.send_document(chat_id, "plan.md", s.report_md.encode("utf-8"), "Full teaching package (attachment of the email)")
        except TelegramError as e:
            log.error("send_document failed: %s", e)
        self.say(chat_id, "Nothing has been emailed yet. Send it?", reply_markup=SEND_KB)

    def _research(self, chat_id, s, arg):
        if s.state == st.WORKING:
            return self.say(chat_id, "Already working on it. See /status.")
        if not s.pages and not arg.strip():
            return self.say(chat_id, "Upload slides first, or give a topic: /research retrieval augmented generation")
        if s.trace is None:
            s.trace = TraceLogger(f"{chat_id}-{int(time.time())}")
        prev = s.state
        s.state = st.WORKING
        self._spawn(self._run_research, chat_id, arg.strip() or None, prev)

    def _run_research(self, chat_id, topic, prev):
        s = self.session(chat_id)
        with s.lock:
            try:
                self.agent.run_research_only(s, topic, self._notify(chat_id))
            except LLMError:
                s.state = prev
                return self.say(chat_id, "The local LLM server is not reachable. Start it and try again.")
            except Exception as e:
                log.exception("research failed")
                s.state = prev
                return self.say(chat_id, f"Research failed ({type(e).__name__}).")
            s.state = prev if prev in (st.READY, st.PREVIEW, st.IDLE, st.COLLECTING) else st.READY
            if not s.resources:
                return self.say(chat_id, "No web results could be retrieved right now (search may be offline). Try again later.")
            lines = [f"Supporting resources ({len(s.resources)}):"]
            for i, r in enumerate(s.resources, 1):
                lines.append(f"{i}. {r['title']}\n   {r['url']}\n   {r['why']}")
            self.say(chat_id, "\n".join(lines))

    # ------------------------------------------------------------ preview actions
    def _edit(self, chat_id, s, arg):
        if s.state != st.PREVIEW:
            return self.say(chat_id, "There is no plan to edit yet. Run /plan first.")
        if not arg.strip():
            return self.say(chat_id, "Tell me what to change, e.g. /edit add a 5-minute quiz and shorten the intro.")
        s.state = st.WORKING
        self.say(chat_id, "Revising the plan...")
        self._spawn(self._run_edit, chat_id, arg.strip()[:500])

    def _run_edit(self, chat_id, feedback):
        s = self.session(chat_id)
        with s.lock:
            try:
                self.agent.revise_loop(s, user_feedback=feedback)
                s.plan_translated = None
                self.agent.translate_plan(s)
                self.agent.draft_email(s)
                self.agent.render_markdown(s)
            except Exception as e:
                log.exception("edit failed")
                s.state = st.PREVIEW
                return self.say(chat_id, f"Could not apply that change ({type(e).__name__}); the previous plan is unchanged.")
            self._show_preview(chat_id, s)

    def _send(self, chat_id, s):
        if s.state == st.SENT:
            return self.say(chat_id, "This package was already sent. Run /plan again for a new one.")
        if s.state != st.PREVIEW or not s.report_md:
            return self.say(chat_id, "There is nothing approved to send yet. Run /plan and review the preview first.")
        if not valid_email(s.params.get("email", "")):
            s.params.pop("email", None)
            s.state = st.COLLECTING
            return self.say(chat_id, "The recipient address is missing or invalid. " + PROMPTS["email"])
        try:
            s.trace.event("email_send", "start", to=s.params["email"])
            status = self.agent.send(s)
        except EmailError as e:
            s.errors.append(str(e)); s.trace.event("email_send", "error", error=str(e))
            return self.say(chat_id, f"Email not sent: {e}")
        s.state = st.SENT
        s.trace.event("email_send", "ok")
        self.say(chat_id, status)

    def _cancel(self, chat_id, s):
        if s.state == st.WORKING:
            return self.say(chat_id, "A job is running and cannot be cancelled mid-way; it will finish shortly.")
        s.reset_result()
        s.state = st.READY if s.pages else st.IDLE
        self.say(chat_id, "Discarded. Your slides are still loaded; send /plan to start again." if s.pages else "Discarded.")

    def _callback(self, cb):
        self.api.answer_callback(cb["id"])
        chat_id = cb["message"]["chat"]["id"]
        s = self.session(chat_id)
        if cb.get("data") == "send":
            self._send(chat_id, s)
        elif cb.get("data") == "cancel":
            self._cancel(chat_id, s)

    def _status(self, chat_id, s):
        lines = [f"State: {s.state}"]
        lines.append(f"Slides: {s.deck_name} ({len(s.pages)} slides)" if s.pages else "Slides: none uploaded")
        if s.params:
            lines.append("Parameters: " + ", ".join(f"{k}={v}" for k, v in s.params.items()))
        if s.trace:
            if s.trace.current:
                lines.append(f"Running step: {s.trace.current}")
            lines += ["Steps: "] + [f"  {x}" for x in s.trace.summary()[-8:]]
        if s.resources:
            lines.append(f"Resources found: {len(s.resources)}")
        for w in s.warnings:
            lines.append(f"Warning: {w}")
        lines.append("Last errors: " + ("; ".join(s.errors[-3:]) if s.errors else "none"))
        stats = getattr(self.agent.llm, "stats", None)
        if stats and stats["calls"]:
            lines.append(f"LLM: {stats['calls']} calls, {stats['prompt_tokens']}+{stats['completion_tokens']} tokens, {stats['seconds']:.0f}s")
        self.say(chat_id, "\n".join(lines))


def main():
    setup_logging()
    if not Config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in your environment / .env file (see .env.example).")
    llm = get_backend()
    if not llm.healthcheck():
        log.warning("LLM server at %s is not reachable yet; the bot will report errors until it is up.", Config.LLM_BASE_URL)
    bot = Bot(TelegramAPI(Config.TELEGRAM_BOT_TOKEN), TeachingAgent(llm))
    log.info("Bot started (model=%s, backend=%s)", Config.LLM_MODEL, Config.LLM_BACKEND)
    offset, backoff = 0, 1
    while True:
        try:
            for upd in bot.api.get_updates(offset):
                offset = upd["update_id"] + 1
                bot.handle_update(upd)
            backoff = 1
        except TelegramError as e:
            log.warning("polling error: %s (retry in %ss)", e, backoff)
            time.sleep(backoff); backoff = min(backoff * 2, 60)
        except KeyboardInterrupt:
            break


if __name__ == "__main__":
    main()
