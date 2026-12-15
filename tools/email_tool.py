"""Tool 3: email sending (SMTP, credentials from env only). EMAIL_DRY_RUN=1 writes an .eml file instead."""
import os
import re
import smtplib
import ssl
import time
from email.message import EmailMessage

from config import Config

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


class EmailError(Exception):
    pass


def valid_email(addr: str) -> bool:
    return bool(addr) and bool(EMAIL_RE.match(addr.strip())) and "\n" not in addr and "\r" not in addr


def build_message(to, subject, body, attachments=None, sender=None):
    if not valid_email(to):
        raise EmailError(f"Invalid recipient address: {to!r}")
    msg = EmailMessage()
    msg["From"] = sender or Config.SMTP_FROM or Config.SMTP_USER or "teaching-bot@localhost"
    msg["To"] = to.strip()
    msg["Subject"] = re.sub(r"[\r\n]+", " ", subject)[:200]
    msg.set_content(body)
    for name, content in (attachments or {}).items():
        data = content.encode("utf-8") if isinstance(content, str) else content
        msg.add_attachment(data, maintype="text", subtype="markdown", filename=name)
    return msg


def send_email(to, subject, body, attachments=None):
    """Returns a short human-readable status string. Raises EmailError with a user-safe message on failure."""
    msg = build_message(to, subject, body, attachments)
    if Config.EMAIL_DRY_RUN:
        os.makedirs("outbox", exist_ok=True)
        path = os.path.join("outbox", f"{int(time.time())}.eml")
        with open(path, "wb") as f:
            f.write(bytes(msg))
        return f"DRY RUN: saved to {path} (nothing was sent)"
    if not (Config.SMTP_HOST and Config.SMTP_USER and Config.SMTP_PASSWORD):
        raise EmailError("SMTP is not configured on the server (set SMTP_HOST, SMTP_USER, SMTP_PASSWORD).")
    try:
        ctx = ssl.create_default_context()
        if Config.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(Config.SMTP_HOST, Config.SMTP_PORT, context=ctx, timeout=30) as s:
                s.login(Config.SMTP_USER, Config.SMTP_PASSWORD)
                s.send_message(msg)
        else:
            with smtplib.SMTP(Config.SMTP_HOST, Config.SMTP_PORT, timeout=30) as s:
                s.starttls(context=ctx)
                s.login(Config.SMTP_USER, Config.SMTP_PASSWORD)
                s.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise EmailError(f"Email delivery failed ({type(e).__name__}). Check SMTP settings and try /send again.")
    return f"Email sent to {to}"
