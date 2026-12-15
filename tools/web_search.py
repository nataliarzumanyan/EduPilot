"""Tool 2: web search with graceful failure. `search()` never raises: it returns [] on any problem.

Providers: Tavily (API key), SearXNG (self-hosted URL) or DuckDuckGo HTML (no key). `auto` tries them in that order.
URLs only ever come from real search results; the LLM is never allowed to invent a link.
"""
import logging
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlparse

import requests

from config import Config

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (compatible; AgenticTeachingBot/1.0; +educational-use)"}
BLOCKED = {"pinterest.com", "quora.com", "facebook.com", "instagram.com", "tiktok.com"}


@dataclass
class WebResult:
    title: str
    url: str
    snippet: str
    source: str = ""

    def to_dict(self):
        return self.__dict__.copy()


def _valid(url):
    p = urlparse(url)
    host = (p.netloc or "").lower().removeprefix("www.")
    return p.scheme in ("http", "https") and bool(host) and host not in BLOCKED


def _tavily(q, n):
    r = requests.post("https://api.tavily.com/search", timeout=20,
                      json={"api_key": Config.TAVILY_API_KEY, "query": q, "max_results": n})
    r.raise_for_status()
    return [WebResult(x.get("title", ""), x.get("url", ""), x.get("content", "")[:400], "tavily")
            for x in r.json().get("results", [])]


def _searxng(q, n):
    r = requests.get(Config.SEARXNG_URL.rstrip("/") + "/search", params={"q": q, "format": "json"}, timeout=20, headers=UA)
    r.raise_for_status()
    return [WebResult(x.get("title", ""), x.get("url", ""), x.get("content", "")[:400], "searxng")
            for x in r.json().get("results", [])[:n]]


def _ddg(q, n):
    from bs4 import BeautifulSoup
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": q}, headers=UA, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    out = []
    for res in soup.select("div.result"):
        a = res.select_one("a.result__a")
        if not a:
            continue
        href = a.get("href", "")
        if "uddg=" in href:  # DDG wraps outgoing links
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [""])[0])
        sn = res.select_one(".result__snippet")
        out.append(WebResult(a.get_text(" ", strip=True), href, sn.get_text(" ", strip=True) if sn else "", "duckduckgo"))
        if len(out) >= n:
            break
    return out


def search(query: str, max_results: int = 5):
    providers = []
    prov = Config.WEB_SEARCH_PROVIDER
    if prov in ("auto", "tavily") and Config.TAVILY_API_KEY:
        providers.append(_tavily)
    if prov in ("auto", "searxng") and Config.SEARXNG_URL:
        providers.append(_searxng)
    if prov in ("auto", "ddg"):
        providers.append(_ddg)
    for fn in providers:
        try:
            results = [r for r in fn(query, max_results) if _valid(r.url)]
            if results:
                return results
        except Exception as e:  # network down, rate limit, parser change...
            log.warning("web search provider %s failed: %s", fn.__name__, e)
    return []


def verify_url(url: str, timeout: float = 6.0) -> bool:
    """True if the URL answers (HEAD, falling back to GET). Used to avoid dead links in the final report."""
    try:
        r = requests.head(url, allow_redirects=True, timeout=timeout, headers=UA)
        if r.status_code in (403, 405, 429) or r.status_code >= 500:
            r = requests.get(url, stream=True, timeout=timeout, headers=UA)
        return r.status_code < 400 or r.status_code in (403, 429)  # 403/429 = alive but bot-blocked
    except requests.RequestException:
        return False
