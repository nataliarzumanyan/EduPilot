"""Central configuration. Everything comes from environment variables (see .env.example)."""
import os

try:  # optional dependency, .env is convenient but not required
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # pragma: no cover
    pass


def _int(name, default):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


class Config:
    # Telegram
    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
    ALLOWED_CHAT_IDS = {int(x) for x in os.getenv("ALLOWED_CHAT_IDS", "").split(",") if x.strip().lstrip("-").isdigit()}

    # Local LLM (OpenAI-compatible server: vLLM or llama.cpp)
    LLM_BACKEND = os.getenv("LLM_BACKEND", "vllm")  # label only: vllm | llamacpp | mock
    LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:8000/v1")
    LLM_MODEL = os.getenv("LLM_MODEL", "Qwen/Qwen2.5-7B-Instruct-AWQ")
    LLM_API_KEY = os.getenv("LLM_API_KEY", "EMPTY")
    LLM_CONTEXT_TOKENS = _int("LLM_CONTEXT_TOKENS", 8192)
    LLM_TIMEOUT = _int("LLM_TIMEOUT", 300)
    LLM_MAX_TOKENS = _int("LLM_MAX_TOKENS", 1500)

    # Web search
    WEB_SEARCH_PROVIDER = os.getenv("WEB_SEARCH_PROVIDER", "auto")  # auto | ddg | tavily | searxng
    TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
    SEARXNG_URL = os.getenv("SEARXNG_URL", "")
    WEB_VERIFY_URLS = _bool("WEB_VERIFY_URLS", True)

    # Email
    SMTP_HOST = os.getenv("SMTP_HOST", "")
    SMTP_PORT = _int("SMTP_PORT", 587)
    SMTP_USER = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM = os.getenv("SMTP_FROM", "")
    EMAIL_DRY_RUN = _bool("EMAIL_DRY_RUN", False)  # writes .eml to outbox/ instead of sending

    # Limits / paths
    MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 20)
    MAX_SLIDES = _int("MAX_SLIDES", 200)
    MAX_REVISIONS = _int("MAX_REVISIONS", 2)
    DATA_DIR = os.getenv("DATA_DIR", "data")
    LOG_DIR = os.getenv("LOG_DIR", "logs")
