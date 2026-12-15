import os
import shutil
import tempfile
import unittest

from config import Config
from scripts.make_sample_deck import make

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="atb_")
        self._saved = {k: getattr(Config, k) for k in ("DATA_DIR", "LOG_DIR", "EMAIL_DRY_RUN", "WEB_VERIFY_URLS", "ALLOWED_CHAT_IDS", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD")}
        Config.DATA_DIR = os.path.join(self.tmp, "data")
        Config.LOG_DIR = os.path.join(self.tmp, "logs")
        Config.EMAIL_DRY_RUN = True
        Config.WEB_VERIFY_URLS = False
        Config.ALLOWED_CHAT_IDS = set()
        self.cwd = os.getcwd()
        os.chdir(self.tmp)          # so outbox/ lands in the temp dir
        self.deck = os.path.join(self.tmp, "deck.pdf")
        make(self.deck)

    def tearDown(self):
        os.chdir(self.cwd)
        for k, v in self._saved.items():
            setattr(Config, k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)
