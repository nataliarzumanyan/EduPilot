"""Tool 1: slide parsing, chunking and BM25 retrieval (the "RAG" part).

Retrieval is deliberately lexical (BM25, as in the lecture's sparse-retrieval section): slides are short,
keyword-dense documents, so BM25 is strong, needs no GPU/embedding model, and is fully debuggable.
Every chunk keeps its slide number so the LLM output can cite `[S3]`-style references.
"""
import math
import os
import re
from collections import Counter
from dataclasses import dataclass, field

from config import Config

STOPWORDS = set("""a an and are as at be by for from has have in is it its of on or that the this to was were will with
we you your our can not but if then so than into more most also these those which what when how why who i they them their""".split())


class SlideError(Exception):
    """Raised for any unusable upload (message is safe to show to the user)."""


@dataclass
class Page:
    number: int
    text: str

    @property
    def title(self):
        first = next((l.strip() for l in self.text.splitlines() if l.strip()), "")
        return first[:80]


@dataclass
class Chunk:
    id: str
    page: int
    text: str


def tokenize(text: str):
    return [t for t in re.findall(r"\w+", text.lower()) if t not in STOPWORDS and len(t) > 1]


# ------------------------------------------------------------------------------------------ parsing
def parse_slides(path: str):
    if not os.path.isfile(path):
        raise SlideError("File not found.")
    size = os.path.getsize(path)
    if size == 0:
        raise SlideError("The file is empty.")
    if size > Config.MAX_UPLOAD_MB * 1024 * 1024:
        raise SlideError(f"File is larger than {Config.MAX_UPLOAD_MB} MB.")
    with open(path, "rb") as f:
        magic = f.read(8)
    ext = os.path.splitext(path)[1].lower()
    if magic.startswith(b"%PDF"):
        pages = _parse_pdf(path)
    elif magic.startswith(b"PK") and ext == ".pptx":
        pages = _parse_pptx(path)
    else:
        raise SlideError("Unsupported or corrupted file. Please upload a PDF (or .pptx) with selectable text.")
    pages = _drop_repeated_footers(pages)
    pages = _dedupe_builds(pages)
    if len(pages) > Config.MAX_SLIDES:
        raise SlideError(f"Too many slides ({len(pages)}; limit {Config.MAX_SLIDES}). Upload a shorter deck.")
    if sum(len(p.text) for p in pages) < 40:
        raise SlideError("No extractable text found (scanned images?). Please upload slides with selectable text.")
    return pages


def _parse_pdf(path):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                raise SlideError("The PDF is password-protected.")
        pages = []
        for i, pg in enumerate(reader.pages, start=1):
            try:
                text = pg.extract_text() or ""
            except Exception:  # a single broken page must not kill the whole deck
                text = ""
            pages.append(Page(i, _clean(text)))
        return pages
    except SlideError:
        raise
    except (PyPdfError, Exception) as e:
        raise SlideError(f"Could not read the PDF ({type(e).__name__}).")


def _parse_pptx(path):
    try:
        from pptx import Presentation
        prs = Presentation(path)
    except Exception as e:
        raise SlideError(f"Could not read the PPTX ({type(e).__name__}).")
    pages = []
    for i, slide in enumerate(prs.slides, start=1):
        parts = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    parts.append(" | ".join(c.text for c in row.cells))
        if slide.has_notes_slide:
            parts.append(slide.notes_slide.notes_text_frame.text)
        pages.append(Page(i, _clean("\n".join(parts))))
    return pages


def _clean(text):
    text = text.replace("\x00", "").replace("\u00ad", "")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _drop_repeated_footers(pages):
    """Beamer/PowerPoint footers ('Author | Title | Date | 3 / 25') repeat on most slides: remove them."""
    if len(pages) < 5:
        return pages
    norm = lambda l: re.sub(r"\d+", "#", l.strip().lower())
    counts = Counter()
    for p in pages:
        counts.update({norm(l) for l in p.text.splitlines() if l.strip()})
    common = {l for l, c in counts.items() if c >= 0.4 * len(pages) and len(l) > 3}
    for p in pages:
        p.text = "\n".join(l for l in p.text.splitlines() if norm(l) not in common).strip()
    return pages


def _dedupe_builds(pages):
    """Animated slides ('builds') export as several near-identical pages where each one extends the previous.
    Keep only the final build of each sequence (original slide numbers are preserved)."""
    keep = []
    for i, p in enumerate(pages):
        nxt = pages[i + 1].text if i + 1 < len(pages) else None
        if nxt is not None and p.text and nxt.startswith(p.text):
            continue
        keep.append(p)
    return keep or pages


# ----------------------------------------------------------------------------------------- chunking
def chunk_pages(pages, max_chars=700):
    """One chunk per slide; very long slides are split on line boundaries. Slide number is preserved."""
    chunks = []
    for p in pages:
        if not p.text:
            continue
        if len(p.text) <= max_chars:
            chunks.append(Chunk(f"S{p.number}.0", p.number, p.text))
            continue
        buf, k = "", 0
        for line in p.text.splitlines():
            if len(buf) + len(line) > max_chars and buf:
                chunks.append(Chunk(f"S{p.number}.{k}", p.number, buf.strip()))
                buf, k = "", k + 1
            buf += line + "\n"
        if buf.strip():
            chunks.append(Chunk(f"S{p.number}.{k}", p.number, buf.strip()))
    return chunks


# ------------------------------------------------------------------------------------------ BM25
@dataclass
class BM25Index:
    chunks: list
    k1: float = 1.5
    b: float = 0.75
    _tf: list = field(default_factory=list, repr=False)
    _df: Counter = field(default_factory=Counter, repr=False)
    _avgdl: float = 0.0

    def __post_init__(self):
        self._tf = [Counter(tokenize(c.text)) for c in self.chunks]
        for tf in self._tf:
            self._df.update(tf.keys())
        total = sum(sum(tf.values()) for tf in self._tf)
        self._avgdl = total / max(1, len(self._tf))

    def search(self, query: str, k: int = 5):
        q = tokenize(query)
        n = len(self.chunks)
        scores = []
        for i, tf in enumerate(self._tf):
            dl = sum(tf.values()) or 1
            s = 0.0
            for term in q:
                if term not in tf:
                    continue
                idf = math.log(1 + (n - self._df[term] + 0.5) / (self._df[term] + 0.5))
                f = tf[term]
                s += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self._avgdl))
            if s > 0:
                scores.append((s, i))
        scores.sort(reverse=True)
        return [(self.chunks[i], s) for s, i in scores[:k]]


def format_pages(pages, max_chars=None):
    """Render pages as '[Slide n] text' blocks for prompts."""
    out = []
    for p in pages:
        out.append(f"[Slide {p.number}]\n{p.text}")
    text = "\n\n".join(out)
    return text[:max_chars] if max_chars else text


def support_score(claim: str, slide_text: str) -> float:
    """Fraction of a claim's content words found in the (cited) slide text: cheap lexical grounding signal."""
    ct = set(tokenize(claim))
    if not ct:
        return 1.0
    st = set(tokenize(slide_text))
    # light stemming: match on 5-char prefixes so 'retrieval'/'retrieve'/'retrieving' count as matches
    stp = {w[:5] for w in st}
    hits = sum(1 for w in ct if w in st or w[:5] in stp)
    return hits / len(ct)
