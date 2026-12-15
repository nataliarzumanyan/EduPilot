import glob
import os
import unittest

from agents import state as st
from agents.orchestrator import TeachingAgent
from bot import Bot
from config import Config
from mock_backend import MockBackend
from tests.base import Base
from tests.fakes import FakeAPI
from tools.web_search import WebResult

CHAT = 42


def search(q, n=5):
    return [WebResult(f"Result {i}", f"https://example.edu/r{i}", "snippet about retrieval") for i in range(4)]


def msg(text=None, doc=None):
    m = {"chat": {"id": CHAT}}
    if text is not None:
        m["text"] = text
    if doc:
        m["document"] = doc
    return {"update_id": 1, "message": m}


class BotFlowTests(Base):
    def setUp(self):
        super().setUp()
        self.api = FakeAPI()
        self.api.files["good"] = self.deck
        bad = os.path.join(self.tmp, "bad.pdf"); open(bad, "w").write("not a pdf")
        self.api.files["bad"] = bad
        self.llm = MockBackend()
        self.bot = Bot(self.api, TeachingAgent(self.llm, search_fn=search), run_async=False)

    def upload(self, fid="good", name="lecture.pdf", size=1000):
        self.bot.handle_update(msg(doc={"file_id": fid, "file_name": name, "file_size": size}))

    def say(self, t):
        self.bot.handle_update(msg(t))

    def test_start_and_help(self):
        self.say("/start"); self.assertIn("Upload your slides", self.api.last())
        self.say("/help"); self.assertIn("/research", self.api.last())
        self.say("/nonsense"); self.assertIn("Unknown command", self.api.last())

    def test_plan_without_upload(self):
        self.say("/plan"); self.assertIn("upload", self.api.last().lower())
        self.say("/send"); self.assertIn("nothing approved", self.api.last().lower())
        self.say("/status"); self.assertIn("none uploaded", self.api.last())

    def test_bad_and_unsupported_files(self):
        self.upload("bad", "x.pdf"); self.assertIn("Could not use that file", self.api.last())
        self.assertEqual(self.bot.session(CHAT).state, st.IDLE)
        self.upload("good", "notes.docx"); self.assertIn("Unsupported file type", self.api.last())
        self.upload("good", "huge.pdf", size=500 * 1024 * 1024); self.assertIn("too large", self.api.last())
        self.upload("missing", "gone.pdf"); self.assertIn("could not download", self.api.last().lower())

    def test_happy_path_interactive_and_send(self):
        self.upload(); self.assertIn("Parsed 8 slides", self.api.last())
        self.say("/plan"); self.assertIn("How long", self.api.last())
        self.say("abc"); self.assertIn("between 10 and 240", self.api.last())
        self.say("90"); self.assertIn("audience", self.api.last().lower())
        self.say("MSc NLP students"); self.assertIn("language", self.api.last().lower())
        self.say("klingon"); self.assertIn("Supported languages", self.api.last())
        self.say("en"); self.assertIn("email", self.api.last().lower())
        self.say("not-an-email"); self.assertIn("valid email", self.api.last())
        self.say("teacher@uni.edu")
        s = self.bot.session(CHAT)
        self.assertEqual(s.state, st.PREVIEW)
        self.assertIn("PREVIEW:", self.api.all()); self.assertIn("EMAIL", self.api.all())
        self.assertEqual(self.api.documents[-1][0], "plan.md")
        self.assertEqual(glob.glob("outbox/*.eml"), [])                 # nothing sent before confirmation
        self.say("/status"); self.assertIn("web_research: ok", self.api.last())
        self.say("/send"); self.assertIn("DRY RUN", self.api.last())
        self.assertEqual(len(glob.glob("outbox/*.eml")), 1)
        self.say("/send"); self.assertIn("already sent", self.api.last())      # no double send

    def test_inline_args_and_edit_and_callback(self):
        self.upload()
        self.say('/plan duration=45 audience="BSc students" lang=hy email=t@uni.edu')
        s = self.bot.session(CHAT)
        self.assertEqual(s.state, st.PREVIEW)
        self.assertEqual(s.params["language"], "hy")
        before = self.llm.calls.count("revise_plan")
        self.say("/edit add a short quiz")
        self.assertIn("PREVIEW:", self.api.last(3))
        self.assertGreater(self.llm.calls.count("revise_plan"), before)
        self.bot.handle_update({"update_id": 2, "callback_query": {"id": "1", "data": "send", "message": {"chat": {"id": CHAT}}}})
        self.assertEqual(s.state, st.SENT)

    def test_missing_email_blocks_send_and_asks(self):
        self.upload()
        self.say('/plan duration=60 audience="students" language=en')
        self.assertIn("email", self.api.last().lower())
        self.assertEqual(self.bot.session(CHAT).state, st.COLLECTING)
        self.say("/send"); self.assertIn("nothing approved", self.api.last().lower())
        self.assertEqual(glob.glob("outbox/*.eml"), [])

    def test_llm_down_is_reported_not_crashed(self):
        self.bot.agent.llm = MockBackend(fail_tasks={"summarize"})
        self.upload()
        self.say('/plan duration=60 audience="students" language=en email=a@b.co')
        self.assertIn("LLM server is not reachable", self.api.last())
        s = self.bot.session(CHAT)
        self.assertEqual(s.state, st.READY)
        self.say("/status"); self.assertIn("Last errors:", self.api.last())

    def test_web_search_failure_in_flow(self):
        self.bot.agent.search_fn = lambda q, n=5: []
        self.upload()
        self.say('/plan duration=60 audience="students" language=en email=a@b.co')
        self.assertEqual(self.bot.session(CHAT).state, st.PREVIEW)
        self.assertIn("no external links", self.api.all())

    def test_research_command(self):
        self.say("/research"); self.assertIn("Upload slides first", self.api.last())
        self.say("/research retrieval augmented generation"); self.assertIn("Supporting resources", self.api.last())
        self.assertGreaterEqual(self.api.last().count("https://"), 3)
        self.upload(); self.say("/research"); self.assertIn("Supporting resources", self.api.last())

    def test_cancel_and_allowlist(self):
        self.upload(); self.say("/cancel"); self.assertIn("Discarded", self.api.last())
        Config.ALLOWED_CHAT_IDS = {1}
        self.say("/start"); self.assertIn("private", self.api.last())

    def test_photo_message_gets_hint(self):
        self.bot.handle_update({"update_id": 1, "message": {"chat": {"id": CHAT}, "photo": [{}]}})
        self.assertIn("PDF", self.api.last())


if __name__ == "__main__":
    unittest.main()
