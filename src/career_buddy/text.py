"""Small text helpers shared by every module. Job and news text is untrusted data."""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

_BLOCK_TAGS = re.compile(r"(?i)<\s*(?:/?(?:p|div|ul|ol|h[1-6]|tr|table|section)|br|li)\b[^>]*>")
_ANY_TAG = re.compile(r"<[^>]+>")
_SCRIPT = re.compile(r"(?is)<(script|style)\b.*?</\1\s*>")
_SPACES = re.compile(r"[ \t\u00a0\u200b]+")
_BLANK_LINES = re.compile(r"\s*\n\s*(?:\n\s*)*")


def html_to_text(raw: str | None) -> str:
    """Turn HTML (possibly entity-escaped, as Greenhouse sends it) into plain text lines.

    List items start with "- " so later rules can tell bullets from headings.
    """
    if not raw:
        return ""
    text = raw
    if "&lt;" in text and "<" not in text.replace("&lt;", ""):
        text = html.unescape(text)
    text = _SCRIPT.sub(" ", text)
    text = re.sub(r"(?i)<\s*li\b[^>]*>", "\n- ", text)
    text = _BLOCK_TAGS.sub("\n", text)
    text = _ANY_TAG.sub("", text)
    text = html.unescape(text)
    text = _SPACES.sub(" ", text)
    return _BLANK_LINES.sub("\n", text).strip()


def fold(text: str | None) -> str:
    """Lower-case, strip accents and collapse whitespace."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.lower().split())


def normalise_title(title: str | None) -> str:
    """Title reduced to comparable words, used for duplicates and reposts."""
    text = re.sub(r"[^a-z0-9+#]+", " ", fold(title))
    return " ".join(text.split())


def short_hash(*parts: str | None, length: int = 16) -> str:
    joined = "\x1f".join(part or "" for part in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:length]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")


def safe_url(url: str | None) -> str | None:
    """Return the URL only if it is plain http(s); blocks `javascript:` and similar."""
    if not url:
        return None
    url = url.strip()
    return url if re.match(r"(?i)^https?://[^\s<>\"']+$", url) else None


_TRACKING = re.compile(r"(?i)^(utm_.*|oga|gh_src|lever-source.*|lever-origin|ref|src|source)$")


def clean_url(url: str) -> str:
    """Drop tracking parameters so the same posting always has the same address."""
    parts = urlsplit(url.strip())
    query = "&".join(p for p in parts.query.split("&") if p and not _TRACKING.match(p.split("=")[0]))
    # Some career pages put the job number after "#"; a plain anchor such as "#apply" is noise.
    fragment = parts.fragment if any(ch.isdigit() for ch in parts.fragment) else ""
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, fragment))


def md_escape(text: str | None) -> str:
    """Escape untrusted text for Markdown tables, links and inline HTML."""
    if not text:
        return ""
    flat = " ".join(text.split())
    flat = flat.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", flat)


def md_link(label: str | None, url: str | None) -> str:
    """Markdown link built from untrusted parts."""
    good = safe_url(url)
    if not good:
        return md_escape(label)
    return f"[{md_escape(label)}]({good.replace('(', '%28').replace(')', '%29')})"
