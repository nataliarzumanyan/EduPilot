"""Per-chat session state (finite-state machine). Kept in memory; one Session per Telegram chat."""
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

# States
IDLE = "IDLE"                    # nothing uploaded yet
READY = "READY"                  # slides parsed, waiting for /plan
COLLECTING = "COLLECTING"        # asking for duration / audience / language / email
WORKING = "WORKING"              # pipeline running in a worker thread
PREVIEW = "PREVIEW"              # package + email drafted, waiting for user confirmation
SENT = "SENT"                    # email sent

PARAM_ORDER = ["duration", "audience", "language", "email"]


@dataclass
class Session:
    chat_id: int
    state: str = IDLE
    deck_name: str = ""
    deck_path: str = ""
    deck_title: str = ""
    pages: list = field(default_factory=list)
    chunks: list = field(default_factory=list)
    index: object = None
    params: dict = field(default_factory=dict)       # duration, audience, language, email
    summary: str = ""
    concepts: list = field(default_factory=list)
    plan: Optional[dict] = None
    plan_translated: Optional[dict] = None
    resources: list = field(default_factory=list)
    email_subject: str = ""
    email_body: str = ""
    report_md: str = ""
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    trace: object = None
    created: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def missing_params(self):
        return [p for p in PARAM_ORDER if not self.params.get(p)]

    def reset_result(self):
        self.summary, self.concepts, self.plan, self.plan_translated = "", [], None, None
        self.resources, self.email_subject, self.email_body, self.report_md = [], "", "", ""
        self.warnings, self.errors = [], []
