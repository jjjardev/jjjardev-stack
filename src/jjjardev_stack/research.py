"""Research pipeline: discovery, guarded fetching, parsing, reports, claims, audit.

Implements spec sections 2.12, 3.5, and decisions D8, D23, D24, D28-D31, D51, D61,
D66, and D71.

Untrusted content contract: fetched bytes are data only. Page scripts are never
executed, page instructions are never interpreted, and page links are never
followed (only guard-validated redirects inside ``security.guarded_fetch``).

Plugin contracts (looked up through ``plugins.get_plugin``):
- search provider ``name``: callable ``search(query, limit=N)`` (or an object with
  a ``search`` method) returning a list of URL strings or ``{"url", "title"}`` dicts.
- solver adapter ``name``: callable ``solve(url, timeout=SECONDS)`` (or an object
  with a ``solve`` method) returning a ``FetchResult``, a mapping with ``status``/
  ``http_status``, ``body`` or ``html``, ``final_url``/``url``, ``headers``,
  ``media_type``, or raw body string/bytes. Failures raise.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import html as html_lib
import inspect
import io
import json
import os
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, ClassVar
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote_plus, urlsplit
from urllib.request import Request as UrllibRequest
from urllib.request import urlopen

from .audit import append_audit
from .errors import BlockedError, DomainError, UsageError
from .ids import new_id
from .models import now_iso, validate_card_fields
from .plugins import get_plugin
from .security import (
    FetchResult,
    check_url_safety,
    guarded_fetch,
    redact_text,
    validate_http_url,
)
from .vaults import VaultStore

REPORT_SCHEMA_VERSION = 1
CANDIDATE_STATUSES = ("ingested", "cached", "blocked", "failed", "unsupported")
CHALLENGE_STATUSES = frozenset({403, 429, 503})
CHALLENGE_MARKERS = (
    "just a moment",
    "attention required! | cloudflare",
    "checking your browser",
    "enable javascript and cookies to continue",
    "cf-chl",
    "cf_chl",
    "cf-challenge",
    "challenge-platform",
    "__cf_chl",
    "ddos-guard",
    "captcha-delivery",
)
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EPUB_MIME = "application/epub+zip"
BINARY_MEDIA_TYPES = {
    "",
    "application/octet-stream",
    "binary/octet-stream",
    "application/unknown",
    "unknown/unknown",
}
TEXT_MEDIA_TYPES = {
    "application/json",
    "application/xml",
    "application/javascript",
    "application/x-ndjson",
    "application/yaml",
    "application/x-yaml",
}
MEDIA_BY_SUFFIX = {
    ".pdf": "application/pdf",
    ".docx": DOCX_MIME,
    ".epub": EPUB_MIME,
    ".html": "text/html",
    ".htm": "text/html",
    ".xhtml": "application/xhtml+xml",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".json": "application/json",
    ".xml": "application/xml",
    ".csv": "text/csv",
}


# ---------------------------------------------------------------------------
# Small shared helpers


def _network_settings(cfg: Any) -> tuple[float, int, int]:
    timeout = float(cfg.get("network", "timeout_seconds", 30) or 30)
    max_bytes = int(cfg.get("network", "max_body_bytes", 20_000_000) or 20_000_000)
    max_redirects = int(
        cfg.get("network", "max_redirects", 5)
        if cfg.get("network", "max_redirects", 5) is not None
        else 5
    )
    return max(0.1, timeout), max(1, max_bytes), max(0, max_redirects)


def _check_limit(limit: int | None, default: int) -> int:
    if limit is None:
        return default
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise UsageError("limit must be a positive integer")
    return limit


def _redact(value: str | None) -> str | None:
    if value is None:
        return None
    return redact_text(value)


def _clip(text: str, max_words: int, max_chars: int) -> str:
    collapsed = " ".join((text or "").split())
    words = collapsed.split(" ")
    if len(words) > max_words:
        collapsed = " ".join(words[:max_words])
    if len(collapsed) > max_chars:
        collapsed = collapsed[:max_chars].rstrip()
    return collapsed


def _collapse(text: str) -> str:
    """NFC normalization plus whitespace-run collapse used for quote matching (3.5.8)."""
    return " ".join(unicodedata.normalize("NFC", text or "").split())


def _media_from_headers(headers: dict[str, str] | None) -> str | None:
    if not headers:
        return None
    for key, value in headers.items():
        if str(key).lower() == "content-type" and value:
            return str(value).split(";")[0].strip().lower() or None
    return None


# ---------------------------------------------------------------------------
# HTML / text / optional document extraction


class _TextExtractor(HTMLParser):
    SKIP_TAGS: ClassVar[set[str]] = {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "canvas",
        "iframe",
        "object",
        "embed",
    }
    BLOCK_TAGS: ClassVar[set[str]] = {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self._skip_depth = 0
        self._head_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = True
            return
        if tag == "head":
            self._head_depth += 1
            return
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag in self.BLOCK_TAGS and self._skip_depth == 0 and self._head_depth == 0:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
            return
        if tag == "head":
            self._head_depth = max(0, self._head_depth - 1)
            return
        if tag in self.SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if tag in self.BLOCK_TAGS and self._skip_depth == 0 and self._head_depth == 0:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._skip_depth or self._head_depth:
            return
        if data:
            self.text_parts.append(data)


def _decode_bytes(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def _extract_html(data: bytes) -> tuple[str, str]:
    parser = _TextExtractor()
    # Malformed untrusted markup keeps whatever partial text was parsed.
    with contextlib.suppress(Exception):
        parser.feed(_decode_bytes(data))
        parser.close()
    title = " ".join("".join(parser.title_parts).split())
    lines: list[str] = []
    for raw_line in "".join(parser.text_parts).split("\n"):
        clean = " ".join(raw_line.split())
        if clean:
            lines.append(clean)
    return title, "\n".join(lines)


def _normalize_plain_text(data: bytes) -> str:
    text = _decode_bytes(data).replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    return "\n".join(lines).strip()


def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader  # optional documents extra: pypdf (BSD)

    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join(str(page.extract_text() or "") for page in reader.pages)


def _extract_docx(data: bytes) -> str:
    import docx  # optional documents extra: python-docx

    document = docx.Document(io.BytesIO(data))
    lines = [p.text for p in document.paragraphs if p.text and p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def _extract_epub(data: bytes) -> str:
    import ebooklib  # optional documents extra: ebooklib
    from ebooklib import epub

    book = epub.read_epub(io.BytesIO(data))
    parts: list[str] = []
    for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
        content = item.get_content()
        if isinstance(content, str):
            content = content.encode("utf-8")
        _, text = _extract_html(content)
        if text:
            parts.append(text)
    return "\n\n".join(parts)


def _run_optional_parser(
    extractor: str, fn: Callable[[bytes], str], data: bytes
) -> tuple[str, str, str | None, str]:
    try:
        text = fn(data)
    except ImportError:
        return "unsupported", extractor, None, ""
    except Exception:  # noqa: BLE001 - unparsable document is reported unsupported
        return "unsupported", extractor, None, ""
    text = (text or "").strip()
    if text:
        return "extracted", extractor, text, ""
    return "no_text", extractor, "", ""


def _effective_media_type(media_type: str | None, url: str) -> str:
    mt = (media_type or "").split(";")[0].strip().lower()
    if mt in BINARY_MEDIA_TYPES:
        suffix = Path(urlsplit(url).path).suffix.lower()
        if suffix in MEDIA_BY_SUFFIX:
            return MEDIA_BY_SUFFIX[suffix]
    return mt or "application/octet-stream"


def _is_text_media(mt: str) -> bool:
    return (
        mt.startswith("text/") and mt not in {"text/html", "text/xhtml"}
    ) or mt in TEXT_MEDIA_TYPES


def _extract(
    data: bytes, media_type: str, url: str
) -> tuple[str, str | None, str | None, str]:
    """Return (extraction_status, extractor, extracted_text, title)."""
    mt = _effective_media_type(media_type, url)
    if mt in {"text/html", "application/xhtml+xml"}:
        title, text = _extract_html(data)
        if text:
            return "extracted", "stdlib-html", text, title
        return "no_text", "stdlib-html", "", title
    if _is_text_media(mt):
        text = _normalize_plain_text(data)
        if text:
            return "extracted", "text", text, ""
        return "no_text", "text", "", ""
    if mt == "application/pdf":
        return _run_optional_parser("pypdf", _extract_pdf, data)
    if mt == DOCX_MIME:
        return _run_optional_parser("python-docx", _extract_docx, data)
    if mt == EPUB_MIME:
        return _run_optional_parser("ebooklib", _extract_epub, data)
    if mt.startswith("image/"):
        # OCR is an optional extra and is not bundled; report unsupported honestly.
        return "unsupported", None, None, ""
    return "unsupported", None, None, ""


# ---------------------------------------------------------------------------
# Search providers


def _clean_ddg_href(href: str) -> str:
    href = html_lib.unescape(href.strip())
    if href.startswith("//"):
        href = "https:" + href
    parts = urlsplit(href)
    if (parts.hostname or "").endswith("duckduckgo.com") and parts.path.startswith(
        "/l/"
    ):
        qs = parse_qs(parts.query)
        uddg = qs.get("uddg")
        if uddg:
            return uddg[0]
    return href


class _DDGResultParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._href: str | None = None
        self._title_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a" or self._href is not None:
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        classes = attr_map.get("class", "").split()
        href = attr_map.get("href", "").strip()
        if "result__a" in classes and href:
            self._href = href
            self._title_parts = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._title_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            url = _clean_ddg_href(self._href)
            title = " ".join("".join(self._title_parts).split())
            if url and not url.lower().startswith("javascript:"):
                host = (urlsplit(url).hostname or "").lower()
                path = urlsplit(url).path
                if not (host.endswith("duckduckgo.com") and path.startswith("/y.js")):
                    self.results.append({"url": url, "title": title})
            self._href = None
            self._title_parts = []


def _parse_ddg_html(markup: str, limit: int) -> list[dict[str, str]]:
    parser = _DDGResultParser()
    # Malformed search markup yields zero results.
    with contextlib.suppress(Exception):
        parser.feed(markup)
        parser.close()
    return parser.results[:limit]


def _clean_bing_href(href: str) -> str:
    """Decode Bing /ck/a redirect wrappers to the destination URL when possible."""
    href = html_lib.unescape(href.strip())
    if href.startswith("//"):
        href = "https:" + href
    parts = urlsplit(href)
    if (parts.hostname or "").lower().endswith("bing.com") and parts.path.startswith(
        "/ck/a"
    ):
        encoded = (parse_qs(parts.query).get("u") or [""])[0]
        if encoded.startswith("a1"):
            payload = encoded[2:]
            try:
                padded = payload + "=" * (-len(payload) % 4)
                decoded = base64.urlsafe_b64decode(padded).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                return href
            if decoded.startswith(("http://", "https://")):
                return decoded
    return href


def _parse_bing_html(markup: str, limit: int) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    blocks = re.findall(
        r'<li[^>]*class="[^"]*\bb_algo\b[^"]*"[^>]*>(.*?)</li>',
        markup,
        flags=re.DOTALL | re.IGNORECASE,
    )
    for block in blocks:
        match = re.search(
            r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if not match:
            continue
        href = _clean_bing_href(match.group(1))
        title = html_lib.unescape(re.sub(r"<[^>]+>", "", match.group(2)))
        title = " ".join(title.split())
        if href and not href.lower().startswith("javascript:"):
            out.append({"url": href, "title": title})
        if len(out) >= limit:
            break
    return out


def _search_duckduckgo(
    store: VaultStore, query: str, limit: int
) -> list[dict[str, str]]:
    timeout, max_bytes, max_redirects = _network_settings(store.config)
    search_url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
    result = guarded_fetch(
        search_url,
        timeout=timeout,
        max_bytes=max_bytes,
        max_redirects=max_redirects,
        headers={"Accept-Language": "en-US,en;q=0.9"},
    )
    if int(result.status) >= 400:
        raise DomainError(f"DuckDuckGo returned HTTP {result.status}")
    return _parse_ddg_html(_decode_bytes(result.body), limit)


def _search_bing(store: VaultStore, query: str, limit: int) -> list[dict[str, str]]:
    timeout, max_bytes, max_redirects = _network_settings(store.config)
    search_url = (
        "https://www.bing.com/search?q="
        + quote_plus(query)
        + f"&count={max(limit, 10)}"
    )
    result = guarded_fetch(
        search_url,
        timeout=timeout,
        max_bytes=max_bytes,
        max_redirects=max_redirects,
        headers={"Accept-Language": "en-US,en;q=0.9"},
    )
    if int(result.status) >= 400:
        raise DomainError(f"Bing returned HTTP {result.status}")
    return _parse_bing_html(_decode_bytes(result.body), limit)


def _call_plugin_with_option(
    fn: Callable[..., Any], arg: Any, option_name: str, value: Any
) -> Any:
    """Call a plugin with its optional keyword when accepted, else positionally or bare."""
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(arg, **{option_name: value})
    params = signature.parameters
    kinds = {p.kind for p in params.values()}
    if option_name in params or inspect.Parameter.VAR_KEYWORD in kinds:
        return fn(arg, **{option_name: value})
    positional = [
        p
        for p in params.values()
        if p.kind
        in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if len(positional) >= 2 or inspect.Parameter.VAR_POSITIONAL in kinds:
        return fn(arg, value)
    return fn(arg)


def _run_search_provider(store: VaultStore, name: str, query: str, limit: int) -> Any:
    plugin = get_plugin("search", name)
    if plugin is not None:
        fn = (
            plugin.search
            if hasattr(plugin, "search") and callable(plugin.search)
            else None
        )
        if fn is None and callable(plugin):
            fn = plugin
        if fn is None:
            raise DomainError(f"search plugin {name!r} is not callable")
        return _call_plugin_with_option(fn, query, "limit", limit)
    low = name.strip().lower()
    if low == "duckduckgo":
        return _search_duckduckgo(store, query, limit)
    if low == "bing":
        return _search_bing(store, query, limit)
    raise DomainError(f"unknown search provider: {name}")


_SEARCH_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "about",
    "over",
    "under",
    "what",
    "when",
    "where",
    "which",
    "who",
    "how",
    "why",
    "are",
    "was",
    "were",
    "you",
    "your",
    "can",
    "could",
    "should",
    "would",
    "have",
    "has",
    "had",
    "not",
    "but",
    "all",
    "any",
    "its",
    "our",
    "out",
    "too",
    "very",
    "just",
    "get",
    "got",
    "use",
}


def _query_relevance_tokens(query: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (query or "").lower())
    tokens: list[str] = []
    for word in words:
        if len(word) >= 3 and word not in _SEARCH_STOPWORDS and word not in tokens:
            tokens.append(word)
    return tokens


def _result_is_relevant(tokens: list[str], title: str, url: str) -> bool:
    if not tokens:
        return True
    haystack = f"{title} {url}".lower()
    matched = sum(1 for token in tokens if token in haystack)
    return matched >= max(1, (len(tokens) + 1) // 2)


def _normalize_provider_results(
    found: Any,
    name: str,
    limit: int,
    warnings: list[str],
    query: str,
    diagnostics: list[str],
) -> list[dict[str, str]]:
    if found is None:
        return []
    if not isinstance(found, (list, tuple)):
        raise DomainError(f"search provider {name} returned an invalid result")
    query_tokens = _query_relevance_tokens(query)
    skipped = 0
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in found:
        if len(out) >= limit:
            break
        if isinstance(item, str):
            url_text, title = item, ""
        elif isinstance(item, dict):
            url_text = item.get("url") or item.get("link") or ""
            title = item.get("title") or ""
        else:
            continue
        url_text = str(url_text).strip()
        if not url_text:
            continue
        try:
            validated = validate_http_url(url_text)
        except UsageError as exc:
            warnings.append(
                f"search provider {name} returned an invalid URL: {redact_text(str(exc))}"
            )
            continue
        title_clean = " ".join(str(title).split())
        if not _result_is_relevant(query_tokens, title_clean, validated):
            skipped += 1
            continue
        if validated in seen:
            continue
        seen.add(validated)
        out.append({"url": validated, "title": title_clean, "provider": name})
    if skipped:
        warnings.append(
            f"search provider {name} skipped {skipped} irrelevant candidate(s)"
        )
        diagnostics.append(f"{name}: skipped {skipped} irrelevant candidate(s)")
    return out


def _provider_chain(
    store: VaultStore,
    query: str,
    limit: int,
    warnings: list[str],
) -> tuple[list[dict[str, str]], list[str], list[str]]:
    """Try configured search providers in order; a failing or empty provider yields to the next."""
    raw_names = store.config.get("search", "providers", ["duckduckgo", "bing"])
    if raw_names is None:
        raw_names = ["duckduckgo", "bing"]
    if isinstance(raw_names, str):
        raw_names = [raw_names]
    if not isinstance(raw_names, (list, tuple)):
        raise UsageError("search.providers must be a list of provider names")
    attempted: list[str] = []
    diagnostics: list[str] = []
    for raw_name in raw_names:
        name = str(raw_name)
        attempted.append(name)
        try:
            found = _run_search_provider(store, name, query, limit)
            normalized = _normalize_provider_results(
                found, name, limit, warnings, query, diagnostics
            )
        except Exception as exc:  # noqa: BLE001 - failing provider is skipped (D28)
            msg = redact_text(str(exc).strip() or exc.__class__.__name__)
            diagnostics.append(f"{name}: {msg}")
            warnings.append(f"search provider {name} failed: {msg}")
            continue
        if normalized:
            return normalized, attempted, diagnostics
        diagnostics.append(f"{name}: no candidates")
        warnings.append(f"search provider {name}: no candidates")
    if not diagnostics:
        diagnostics.append("no search providers configured")
    return [], attempted, diagnostics


def discover_query(
    store: VaultStore, query: str, *, limit: int = 5
) -> list[dict[str, Any]]:
    """Run the configured search-provider chain without fetching pages; raise DomainError if none."""
    if not isinstance(query, str) or not query.strip():
        raise UsageError("query is required")
    limit_value = _check_limit(limit, 5)
    warnings: list[str] = []
    candidates, _, diagnostics = _provider_chain(
        store, query.strip(), limit_value, warnings
    )
    if not candidates:
        raise DomainError(
            "no candidates discovered from any search provider: "
            + "; ".join(diagnostics)
        )
    return [
        {"url": c["url"], "title": c["title"], "provider": c["provider"]}
        for c in candidates
    ]


# ---------------------------------------------------------------------------
# Candidate resolution


def _load_candidates_file(path: str) -> list[dict[str, str]]:
    file_path = Path(path)
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"cannot read candidates file {path}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as json_exc:
        # Broken JSON should report a JSON error, not a confusing URL-per-line error.
        if text.lstrip().startswith(("{", "[")):
            raise UsageError(
                f"candidates file {path} is not valid JSON: {json_exc}"
            ) from json_exc
        # Plain-text candidates file: one URL per line, blank lines and # comments ignored.
        plain: list[dict[str, str]] = []
        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                url = validate_http_url(line)
            except UsageError as exc:
                raise UsageError(
                    f"candidates file {path} line {lineno} is not a valid URL: {exc}"
                ) from exc
            plain.append({"url": url, "title": "", "provider": "candidates"})
        if not plain:
            raise UsageError(
                f"candidates file {path} is not valid JSON or a URL-per-line list: {json_exc}"
            ) from json_exc
        return plain
    if isinstance(data, dict):
        for key in ("candidates", "urls", "results"):
            if key in data:
                data = data[key]
                break
        else:
            raise UsageError(
                'candidates JSON must be a list of URLs or {"url": ...} objects'
            )
    if not isinstance(data, list):
        raise UsageError(
            'candidates JSON must be a list of URLs or {"url": ...} objects'
        )
    out: list[dict[str, str]] = []
    for idx, item in enumerate(data):
        if isinstance(item, str):
            url = validate_http_url(item)
            title = ""
            provider = "candidates"
        elif isinstance(item, dict):
            raw_url = item.get("url")
            if not isinstance(raw_url, str) or not raw_url.strip():
                raise UsageError(f"candidate {idx} is missing a string url")
            url = validate_http_url(raw_url)
            title = item.get("title") if isinstance(item.get("title"), str) else ""
            raw_provider = item.get("provider")
            provider = (
                raw_provider.strip()
                if isinstance(raw_provider, str) and raw_provider.strip()
                else "candidates"
            )
        else:
            raise UsageError(
                f"candidate {idx} must be a URL string or an object with a url"
            )
        out.append({"url": url, "title": " ".join(title.split()), "provider": provider})
    return out


def _dedupe_candidates(candidates: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for cand in candidates:
        url = cand["url"]
        if url in seen:
            continue
        seen.add(url)
        out.append(cand)
    return out


def _resolve_candidates(
    store: VaultStore,
    query: str,
    urls: list[str] | None,
    candidates_file: str | None,
    limit: int | None,
    warnings: list[str],
) -> tuple[list[dict[str, str]], list[str]]:
    """Precedence (3.5.1): explicit --urls, then --candidates FILE, then search providers."""
    explicit: list[dict[str, str]] = []
    if urls:
        for raw_url in urls:
            explicit.append(
                {"url": validate_http_url(raw_url), "title": "", "provider": "urls"}
            )
    if candidates_file:
        explicit.extend(_load_candidates_file(candidates_file))
    if explicit:
        candidates = _dedupe_candidates(explicit)
        if limit is not None:
            candidates = candidates[: _check_limit(limit, 5)]
        providers: list[str] = []
        for cand in candidates:
            if cand["provider"] not in providers:
                providers.append(cand["provider"])
        return candidates, providers
    if not isinstance(query, str) or not query.strip():
        raise UsageError("query is required when no candidate URL is supplied")
    limit_value = _check_limit(limit, 5)
    candidates, attempted, _ = _provider_chain(
        store, query.strip(), limit_value, warnings
    )
    return candidates, attempted


# ---------------------------------------------------------------------------
# Solver adapters


def _is_challenge(status: int, body: bytes, headers: dict[str, str] | None) -> bool:
    if int(status) in CHALLENGE_STATUSES:
        return True
    if headers:
        for key, value in headers.items():
            if (
                str(key).lower() == "cf-mitigated"
                and str(value).strip().lower() == "challenge"
            ):
                return True
    sample = (body or b"")[:200_000].decode("utf-8", errors="ignore").lower()
    return any(marker in sample for marker in CHALLENGE_MARKERS)


def _challenge_reason(status: int, body: bytes, headers: dict[str, str] | None) -> str:
    if int(status) in CHALLENGE_STATUSES:
        return f"challenge response (HTTP {status})"
    return "challenge page marker detected"


def _flaresolverr_solve(url: str, *, endpoint: str, timeout: float) -> FetchResult:
    payload = {"cmd": "request.get", "url": url, "maxTimeout": int(timeout * 1000)}
    request = UrllibRequest(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            try:
                raw = response.read(20_000_001)
            except TypeError:
                raw = response.read()
            if len(raw) > 20_000_000:
                raise DomainError("FlareSolverr response exceeds max body size")
    except HTTPError as exc:
        raise DomainError(f"FlareSolverr returned HTTP {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise DomainError(f"FlareSolverr request failed: {exc}") from exc
    try:
        doc = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise DomainError("FlareSolverr returned invalid JSON") from exc
    if not isinstance(doc, dict):
        raise DomainError("FlareSolverr returned an invalid response")
    if str(doc.get("status", "")).lower() != "ok":
        message = doc.get("message") or doc.get("status") or "unknown error"
        raise DomainError(f"FlareSolverr error: {message}")
    solution = doc.get("solution")
    if not isinstance(solution, dict):
        raise DomainError("FlareSolverr response is missing a solution")
    body_value = solution.get("response", "")
    body = (
        body_value.encode("utf-8")
        if isinstance(body_value, str)
        else bytes(body_value or b"")
    )
    try:
        status_code = int(solution.get("status") or 200)
    except (TypeError, ValueError):
        status_code = 200
    raw_headers = solution.get("headers") or {}
    headers = (
        {str(k).lower(): str(v) for k, v in raw_headers.items()}
        if isinstance(raw_headers, dict)
        else {}
    )
    media_type = _media_from_headers(headers) or "text/html"
    final_url = solution.get("url") or url
    return FetchResult(url, str(final_url), status_code, headers, body, media_type)


def _coerce_fetch_result(url: str, raw: Any) -> FetchResult | None:
    """Accept a FetchResult or a duck-typed object exposing status/body attributes."""
    if isinstance(raw, FetchResult):
        return raw
    if raw is None or not hasattr(raw, "status") or not hasattr(raw, "body"):
        return None
    try:
        status_code = int(raw.status)
    except (TypeError, ValueError):
        return None
    body_value = raw.body
    if isinstance(body_value, str):
        body = body_value.encode("utf-8")
    elif isinstance(body_value, (bytes, bytearray)):
        body = bytes(body_value)
    else:
        return None
    raw_headers = getattr(raw, "headers", None) or {}
    headers = (
        {str(k).lower(): str(v) for k, v in raw_headers.items()}
        if isinstance(raw_headers, dict)
        else {}
    )
    final_url = getattr(raw, "final_url", None) or url
    media_type = (
        getattr(raw, "media_type", None)
        or _media_from_headers(headers)
        or "application/octet-stream"
    )
    return FetchResult(
        url, str(final_url), status_code, headers, body, str(media_type).lower()
    )


def _coerce_solved(adapter: str, url: str, raw: Any) -> FetchResult:
    if isinstance(raw, FetchResult):
        return raw
    if not isinstance(raw, (dict, str, bytes, bytearray)):
        coerced = _coerce_fetch_result(url, raw)
        if coerced is not None:
            return coerced
    if isinstance(raw, (bytes, bytearray)):
        raw = {"body": bytes(raw)}
    elif isinstance(raw, str):
        raw = {"body": raw}
    if not isinstance(raw, dict):
        raise DomainError(f"solver adapter {adapter!r} returned an unsupported result")
    body_value = raw.get("body", raw.get("html", b""))
    if body_value is None:
        body_value = b""
    body = (
        body_value.encode("utf-8") if isinstance(body_value, str) else bytes(body_value)
    )
    status_value = raw.get("status", raw.get("http_status", 200))
    try:
        status_code = int(status_value if status_value is not None else 200)
    except (TypeError, ValueError):
        status_code = 200
    raw_headers = raw.get("headers") or {}
    headers = (
        {str(k).lower(): str(v) for k, v in raw_headers.items()}
        if isinstance(raw_headers, dict)
        else {}
    )
    media_type = raw.get("media_type") or _media_from_headers(headers) or "text/html"
    final_url = raw.get("final_url") or raw.get("url") or url
    return FetchResult(
        url, str(final_url), status_code, headers, body, str(media_type).lower()
    )


def _solve_challenge(store: VaultStore, url: str) -> FetchResult:
    cfg = store.config
    adapter = str(
        cfg.get("solver", "adapter", "flaresolverr") or "flaresolverr"
    ).strip()
    timeout = float(cfg.get("solver", "timeout_seconds", 60) or 60)
    plugin = get_plugin("solver", adapter)
    if plugin is not None:
        fn = (
            plugin.solve
            if hasattr(plugin, "solve") and callable(plugin.solve)
            else None
        )
        if fn is None and callable(plugin):
            fn = plugin
        if fn is None:
            raise DomainError(f"solver plugin {adapter!r} is not callable")
        return _coerce_solved(
            adapter, url, _call_plugin_with_option(fn, url, "timeout", timeout)
        )
    if adapter == "flaresolverr":
        endpoint = str(
            cfg.get("solver", "url", "http://localhost:8191/v1")
            or "http://localhost:8191/v1"
        )
        return _flaresolverr_solve(url, endpoint=endpoint, timeout=timeout)
    raise DomainError(f"unknown solver adapter: {adapter}")


# ---------------------------------------------------------------------------
# Candidate fetching and capture


def _process_candidate(
    store: VaultStore, cand: dict[str, str], warnings: list[str]
) -> dict[str, Any]:
    cfg = store.config
    raw_url = str(cand.get("url") or "").strip()
    provider = str(cand.get("provider") or "urls")
    entry: dict[str, Any] = {
        "url": raw_url,
        "final_url": None,
        "provider": provider,
        "http_status": None,
        "status": "failed",
        "reason": None,
        "raw_id": None,
        "extraction_status": None,
    }
    try:
        url = validate_http_url(raw_url)
    except UsageError as exc:
        entry["reason"] = _redact(str(exc))
        return entry
    entry["url"] = url
    _timeout, _max_bytes, _max_redirects = _network_settings(cfg)
    safety_reason = check_url_safety(url)
    # A DNS failure here is re-checked by guarded_fetch; only definite blocks short-circuit.
    if safety_reason and not safety_reason.startswith("DNS resolution failed"):
        entry["status"] = "blocked"
        entry["reason"] = _redact(safety_reason)
        return entry
    try:
        fetched = guarded_fetch(
            url,
            timeout=_timeout,
            max_bytes=_max_bytes,
            max_redirects=_max_redirects,
        )
    except BlockedError as exc:
        entry["status"] = "blocked"
        entry["reason"] = _redact(str(exc))
        return entry
    except DomainError as exc:
        entry["status"] = "failed"
        entry["reason"] = _redact(str(exc).strip() or exc.__class__.__name__)
        return entry
    except Exception as exc:  # noqa: BLE001 - one fetch failure must not stop other candidates
        msg = str(exc).strip() or exc.__class__.__name__
        entry["status"] = "failed"
        entry["reason"] = _redact(
            f"{exc.__class__.__name__}: {msg}"
            if not isinstance(exc, UsageError)
            else msg
        )
        return entry
    fetched = _coerce_fetch_result(url, fetched)
    if fetched is None:
        entry["status"] = "failed"
        entry["reason"] = "fetch returned an invalid response"
        return entry
    entry["final_url"] = fetched.final_url or url
    entry["http_status"] = int(fetched.status)
    if _is_challenge(fetched.status, fetched.body, fetched.headers):
        if not bool(cfg.get("solver", "enabled", False)):
            entry["status"] = "blocked"
            entry["reason"] = (
                _challenge_reason(fetched.status, fetched.body, fetched.headers)
                + "; solver disabled"
            )
            return entry
        adapter = str(
            cfg.get("solver", "adapter", "flaresolverr") or "flaresolverr"
        ).strip()
        try:
            solved = _solve_challenge(store, url)
            solved_final = solved.final_url or url
            try:
                validate_http_url(solved_final)
            except UsageError as exc:
                raise DomainError(
                    f"solver returned an invalid final URL: {exc}"
                ) from exc
            final_reason = check_url_safety(solved_final)
            if final_reason and not final_reason.startswith("DNS resolution failed"):
                raise BlockedError(f"solver final URL blocked: {final_reason}")
            if len(solved.body or b"") > _max_bytes:
                raise DomainError("solver response exceeds max body size")
        except Exception as exc:  # noqa: BLE001 - solver failure degrades to blocked (D30)
            msg = _redact(str(exc).strip() or exc.__class__.__name__) or "solver error"
            entry["status"] = "blocked"
            entry["reason"] = _redact(f"solver {adapter} failed: {msg}")
            warnings.append(f"solver {adapter} failed for {url}: {msg}")
            return entry
        entry["final_url"] = solved.final_url or url
        entry["http_status"] = int(solved.status)
        if _is_challenge(solved.status, solved.body, solved.headers):
            entry["status"] = "blocked"
            entry["reason"] = _redact(
                f"solver {adapter} returned a challenge response (HTTP {solved.status})"
            )
            return entry
        if int(solved.status) >= 400:
            entry["status"] = "failed"
            entry["reason"] = _redact(f"solver {adapter} returned HTTP {solved.status}")
            return entry
        fetched = solved
    elif int(fetched.status) >= 400:
        entry["status"] = "failed"
        entry["reason"] = f"HTTP {int(fetched.status)}"
        return entry

    data = bytes(fetched.body or b"")
    final_url = fetched.final_url or url
    media_type = (
        fetched.media_type
        or _media_from_headers(fetched.headers)
        or "application/octet-stream"
    ).lower()
    content_hash = hashlib.blake2b(data, digest_size=32).hexdigest()
    existing = store.conn.execute(
        "SELECT m.id FROM raw.memories m JOIN raw.raw_captures c ON c.memory_id = m.id "
        "WHERE c.source_url = ? AND c.content_hash = ? ORDER BY m.created_at, m.id LIMIT 1",
        (url, content_hash),
    ).fetchone()
    if existing is not None:
        record = store.get_memory("raw", existing["id"])
        entry["status"] = "cached"
        entry["raw_id"] = existing["id"]
        entry["extraction_status"] = (record or {}).get("extraction_status")
        entry["reason"] = None
        return entry

    raw_id = new_id("raw_")
    payload_meta = store.store_raw_payload(raw_id, data)
    extraction_status, extractor, extracted_text, title = _extract(
        data, media_type, final_url
    )
    now = now_iso()
    headline_source = title or (extracted_text or "") or final_url or url
    headline = _clip(headline_source, 12, 96) or _clip(url, 12, 96) or "Raw snapshot"
    abstract = (
        _clip(extracted_text or "", 40, 260)
        or _clip(f"Raw snapshot of {final_url or url}", 40, 260)
        or "Raw snapshot"
    )
    validate_card_fields(headline, abstract, [], None)
    body = extracted_text or ""
    row: dict[str, Any] = {
        "id": raw_id,
        "type": "raw",
        "schema_version": 1,
        "headline": headline,
        "abstract": abstract,
        "body": body,
        "tags": [],
        "project": None,
        "importance": 0.5,
        "confidence": 0.5,
        "verification": "not_applicable",
        "status": "active",
        "created_at": now,
        "updated_at": now,
        "expires_at": None,
        "retrieval_count": 0,
        "last_accessed_at": None,
        "pinned": 0,
    }
    type_row = {
        "source_url": url,
        "final_url": final_url,
        "fetched_at": now,
        "http_status": int(fetched.status),
        "media_type": media_type,
        "content_hash": payload_meta["content_hash"],
        "size_bytes": payload_meta["size_bytes"],
        "extraction_status": extraction_status,
        "extractor": extractor,
        "extracted_text": extracted_text,
        "chunk_manifest": payload_meta["chunk_manifest"],
    }
    store.insert_memory("raw", row, type_row)
    entry["status"] = (
        "unsupported" if extraction_status == "unsupported" else "ingested"
    )
    entry["raw_id"] = raw_id
    entry["extraction_status"] = extraction_status
    entry["reason"] = None
    return entry


# ---------------------------------------------------------------------------
# Report persistence and audit


def _persist_report(cfg: Any, report: dict[str, Any]) -> Path:
    reports_dir = cfg.reports_dir
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"{report['report_id']}.json"
    tmp_path = reports_dir / f".{report['report_id']}.tmp"
    tmp_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(tmp_path, path)
    return path


def _audit_run(store: VaultStore, report: dict[str, Any], actor: str) -> None:
    entries = report["candidates"]
    counts = Counter(entry["status"] for entry in entries)
    raw_ids = [entry["raw_id"] for entry in entries if entry.get("raw_id")]
    sources = [entry["url"] for entry in entries]
    if report["command"] == "research":
        ok = bool(entries)
        if ok:
            error = None
        else:
            detail = (
                "; ".join(report["warnings"])
                if report["warnings"]
                else "no candidates discovered"
            )
            error = f"no candidates discovered: {detail}"
    else:
        ok = bool(raw_ids)
        error = (
            None
            if ok
            else (
                f"no raw snapshots created ({counts.get('blocked', 0)} blocked, {counts.get('failed', 0)} failed)"
            )
        )
    append_audit(
        store.root,
        actor=actor,
        action=report["command"],
        target_ids=raw_ids,
        sources=sources,
        status="ok" if ok else "failed",
        error=_redact(error),
        details={
            "report_id": report["report_id"],
            "query": report["query"],
            "candidate_count": len(entries),
            "counts": dict(sorted(counts.items())),
            "warnings": len(report["warnings"]),
        },
    )


def _run_pipeline(
    store: VaultStore,
    *,
    command: str,
    query: str,
    candidates: list[dict[str, str]],
    providers: list[str],
    warnings: list[str],
    started_at: str,
    actor: str,
) -> dict[str, Any]:
    entries = [_process_candidate(store, cand, warnings) for cand in candidates]
    report: dict[str, Any] = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "report_id": new_id("rep_"),
        "command": command,
        "query": query,
        "started_at": started_at,
        "finished_at": now_iso(),
        "providers": list(providers),
        "candidates": entries,
        "warnings": list(warnings),
    }
    _persist_report(store.config, report)
    _audit_run(store, report, actor)
    return report


def ingest_urls(
    store: VaultStore, urls: list[str], *, actor: str = "agent"
) -> dict[str, Any]:
    """Fetch URLs, persist raw snapshots, persist one report, return the report dict."""
    if not urls:
        raise UsageError("at least one URL is required")
    started = now_iso()
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw_url in urls:
        url = validate_http_url(raw_url)
        if url in seen:
            continue
        seen.add(url)
        candidates.append({"url": url, "title": "", "provider": "urls"})
    return _run_pipeline(
        store,
        command="ingest",
        query="",
        candidates=candidates,
        providers=["urls"] if candidates else [],
        warnings=[],
        started_at=started,
        actor=actor,
    )


def research_query(
    store: VaultStore,
    query: str,
    *,
    urls: list[str] | None = None,
    candidates_file: str | None = None,
    limit: int | None = None,
    actor: str = "agent",
) -> dict[str, Any]:
    """Resolve candidates (urls, candidates file, providers), ingest, persist report, return it.

    A report with zero candidates is still persisted and returned; callers exit 1
    on that report per 3.5.2.
    """
    if limit is not None:
        _check_limit(limit, 5)
    started = now_iso()
    query_text = query if isinstance(query, str) else str(query or "")
    warnings: list[str] = []
    candidates, providers = _resolve_candidates(
        store, query_text, urls, candidates_file, limit, warnings
    )
    if not candidates and not warnings:
        warnings.append("no candidates discovered from any search provider")
    return _run_pipeline(
        store,
        command="research",
        query=query_text,
        candidates=candidates,
        providers=providers,
        warnings=warnings,
        started_at=started,
        actor=actor,
    )


# ---------------------------------------------------------------------------
# Claim verification and audit


def _find_raw(store: VaultStore, raw_id: Any) -> dict[str, Any] | None:
    if not isinstance(raw_id, str) or not raw_id.startswith("raw_"):
        return None
    return store.get_memory("raw", raw_id)


def _check_claim(
    store: VaultStore, raw_id: Any, url: Any, quote: Any
) -> tuple[bool, str | None, int, int]:
    """Return (verified, reason, quote_start, quote_end); offsets are -1 when not found."""
    record = _find_raw(store, raw_id)
    if record is None:
        return False, f"raw snapshot not found: {raw_id}", -1, -1
    source_url = record.get("source_url") or ""
    final_url = record.get("final_url") or ""
    url_text = url.strip() if isinstance(url, str) else ""
    url_ok = bool(url_text) and (url_text == source_url or url_text == final_url)
    text = _collapse(record.get("extracted_text") or "")
    quote_norm = _collapse(quote if isinstance(quote, str) else "")
    start = -1
    end = -1
    quote_found = False
    if quote_norm and text:
        pos = text.find(quote_norm)
        if pos >= 0:
            start = pos
            end = pos + len(quote_norm)
            quote_found = True
    if not url_ok:
        return (
            False,
            f"URL {url_text!r} does not match capture URL {source_url!r} or final URL {final_url!r}",
            start,
            end,
        )
    if not quote_norm:
        return False, "quote is empty", start, end
    if not text:
        status = record.get("extraction_status")
        return (
            False,
            f"raw snapshot has no extracted text (extraction_status={status})",
            start,
            end,
        )
    if not quote_found:
        return False, "quote not found in raw extracted text", start, end
    return True, None, start, end


def verify_claim(
    store: VaultStore, raw_id: str, url: str, quote: str
) -> dict[str, Any]:
    """Check a quote against a raw snapshot without writing; return {"verified": bool, "reason": str|None}."""
    verified, reason, _start, _end = _check_claim(store, raw_id, url, quote)
    return {"verified": verified, "reason": None if verified else reason}


def find_duplicate_claim(
    store: VaultStore, raw_id: str, quote: str
) -> dict[str, Any] | None:
    """Return an existing distilled claim with the same raw ID and normalized quote."""
    if not isinstance(raw_id, str) or not isinstance(quote, str):
        return None
    normalized = _collapse(quote)
    rows = store.conn.execute(
        "SELECT memory_id FROM distilled.distilled_claims WHERE raw_id=? ORDER BY memory_id",
        (raw_id,),
    ).fetchall()
    for row in rows:
        record = store.get_memory("distilled", row["memory_id"])
        if (
            record is not None
            and _collapse(str(record.get("quote") or "")) == normalized
        ):
            return record
    return None


def add_claim(
    store: VaultStore,
    raw_id: str,
    url: str,
    quote: str,
    claim: str,
    *,
    section: str | None = None,
    actor: str = "agent",
) -> dict[str, Any]:
    """Create a distilled claim (verified or unverified) with canonical verification state."""
    if not isinstance(claim, str) or not claim.strip():
        raise UsageError("claim text is required")
    claim_text = claim.strip()
    record = _find_raw(store, raw_id)
    if record is None:
        raise DomainError(f"raw snapshot not found: {raw_id}")
    url_text = url.strip() if isinstance(url, str) else ""
    quote_text = quote if isinstance(quote, str) else ""
    verified, reason, start, end = _check_claim(store, raw_id, url_text, quote_text)
    headline = _clip(claim_text, 12, 96)
    abstract = _clip(claim_text, 40, 260)
    validate_card_fields(headline, abstract, [], None)
    now = now_iso()
    dist_id = new_id("dist_")
    row: dict[str, Any] = {
        "id": dist_id,
        "type": "distilled",
        "schema_version": 1,
        "headline": headline,
        "abstract": abstract,
        "body": claim_text,
        "tags": [],
        "project": None,
        "importance": 0.5,
        "confidence": 0.5,
        "verification": "verified" if verified else "unverified",
        "status": "active",
        "created_at": now,
        "updated_at": now,
        "expires_at": None,
        "retrieval_count": 0,
        "last_accessed_at": None,
        "pinned": 0,
    }
    type_row = {
        "raw_id": raw_id,
        "source_url": url_text,
        "quote": quote_text,
        "quote_start": int(start),
        "quote_end": int(end),
        "audit_error": None if verified else reason,
        "audited_at": now,
    }
    store.insert_memory("distilled", row, type_row)
    append_audit(
        store.root,
        actor=actor,
        action="claim.add",
        target_ids=[dist_id],
        sources=[url_text] if url_text else [],
        status="ok",
        error=None,
        details={
            "verified": verified,
            "reason": reason,
            "raw_id": raw_id,
            "quote_start": int(start),
            "quote_end": int(end),
            "section": section,
        },
    )
    stored = store.get_memory("distilled", dist_id)
    return stored if stored is not None else {**row, **type_row}


def audit_claims(
    store: VaultStore, *, claim_id: str | None = None, actor: str = "agent"
) -> dict[str, Any]:
    """Re-verify all or one distilled claim; update canonical states; return counts and rows.

    Transitions (3.5.9, D61): pass -> verified; fail from verified -> failed;
    fail from any other state -> unverified. Exit-1 signalling is ``ok == False``.
    """
    if claim_id is not None:
        record = (
            store.get_memory("distilled", claim_id)
            if isinstance(claim_id, str) and claim_id.startswith("dist_")
            else None
        )
        if record is None:
            raise DomainError(f"claim not found: {claim_id}")
        claims = [record]
    else:
        claims = store.list_memories("distilled")

    now = now_iso()
    rows: list[dict[str, Any]] = []
    failed_ids: list[str] = []
    passed = 0
    failed = 0
    verified_count = 0
    unverified_count = 0
    failed_state_count = 0
    for record in claims:
        cid = record["id"]
        previous = record.get("verification") or "unverified"
        raw_id = record.get("raw_id") or ""
        source_url = record.get("source_url") or ""
        quote = record.get("quote") or ""
        ok, reason, start, end = _check_claim(store, raw_id, source_url, quote)
        if ok:
            new_state = "verified"
            passed += 1
        else:
            failed += 1
            failed_ids.append(cid)
            new_state = "failed" if previous == "verified" else "unverified"
        if new_state == "verified":
            verified_count += 1
        elif new_state == "failed":
            failed_state_count += 1
        else:
            unverified_count += 1
        type_fields: dict[str, Any] = {
            "audit_error": None if ok else reason,
            "audited_at": now,
        }
        if ok:
            type_fields["quote_start"] = int(start)
            type_fields["quote_end"] = int(end)
        store.update_memory(
            "distilled",
            cid,
            {"verification": new_state, "updated_at": now},
            type_fields,
        )
        rows.append(
            {
                "id": cid,
                "raw_id": raw_id,
                "source_url": source_url,
                "quote": quote,
                "passed": ok,
                "previous_verification": previous,
                "verification": new_state,
                "reason": reason,
                "quote_start": int(start) if ok else record.get("quote_start"),
                "quote_end": int(end) if ok else record.get("quote_end"),
                "audited_at": now,
            }
        )

    error = None
    if failed:
        error = _redact(
            f"{failed} claim(s) failed verification: {', '.join(failed_ids)}"
        )
    append_audit(
        store.root,
        actor=actor,
        action="audit",
        target_ids=[row["id"] for row in rows],
        sources=[row["source_url"] for row in rows if row["source_url"]],
        status="ok" if failed == 0 else "failed",
        error=error,
        details={
            "checked": len(rows),
            "passed": passed,
            "failed": failed,
            "verified": verified_count,
            "unverified": unverified_count,
            "failed_state": failed_state_count,
            "failed_ids": failed_ids,
        },
    )
    return {
        "checked": len(rows),
        "passed": passed,
        "failed": failed,
        "verified": verified_count,
        "unverified": unverified_count,
        "failed_state": failed_state_count,
        "ok": failed == 0,
        "failed_ids": failed_ids,
        "rows": rows,
    }
