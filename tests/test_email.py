import glob
import unittest

from config import Config
from tests.base import Base
from tools.email_tool import EmailError, build_message, send_email, valid_email


class EmailTests(Base):
    def test_validation(self):
        self.assertTrue(valid_email("a.b@uni.edu"))
        for bad in ("", "no-at-sign", "a@b", "a@b.c\nBcc: evil@x.com", "two@@x.com"):
            self.assertFalse(valid_email(bad), bad)

    def test_dry_run_writes_eml_with_attachment(self):
        msg = send_email("x@y.org", "Subj\r\nBcc: evil@x.com", "Body", {"plan.md": "# Plan"})
        self.assertIn("DRY RUN", msg)
        raw = open(glob.glob("outbox/*.eml")[0]).read()
        self.assertIn("plan.md", raw)
        self.assertNotIn("\nBcc:", raw)          # header injection neutralised

    def test_invalid_recipient_raises(self):
        with self.assertRaises(EmailError):
            send_email("nope", "s", "b")

    def test_unconfigured_smtp_gives_clear_error(self):
        Config.EMAIL_DRY_RUN = False; Config.SMTP_HOST = ""; Config.SMTP_USER = ""; Config.SMTP_PASSWORD = ""
        with self.assertRaises(EmailError) as cm:
            send_email("x@y.org", "s", "b")
        self.assertIn("SMTP is not configured", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
