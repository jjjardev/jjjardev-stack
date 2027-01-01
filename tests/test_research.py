"""Focused tests for research, reports, claim verification, and claim audit.

All network access is stubbed: ``research.guarded_fetch``, ``research.check_url_safety``,
search providers, and ``research.urlopen`` are monkeypatched per test.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from urllib.error import URLError

import pytest

from jjjardev_stack import research
from jjjardev_stack.audit import read_audit
from jjjardev_stack.config import load_config
from jjjardev_stack.errors import BlockedError, DomainError, UsageError
from jjjardev_stack.security import FetchResult
from jjjardev_stack.vaults import VaultStore

URL_A = "https://93.184.216.34/a"
URL_B = "https://93.184.216.34/b"
URL_C = "https://93.184.216.34/c"
HTML_PAGE = (
    b"<html><head><title>Example Title</title>"
    b"<style>body{color:red}</style>"
    b"<script>alert('xss')</script></head>"
    b"<body><p>Hello <b>world</b> &amp; friends.</p><p>Second paragraph.</p></body></html>"
)
REPORT_KEYS = {
    "schema_version",
    "report_id",
    "command",
    "query",
    "started_at",
    "finished_at",
    "providers",
    "candidates",
    "warnings",
}
CANDIDATE_KEYS = {
    "url",
    "final_url",
    "provider",
    "http_status",
    "status",
    "reason",
    "raw_id",
    "extraction_status",
}
STATUS_VALUES = {"ingested", "cached", "blocked", "failed", "unsupported"}


@pytest.fixture
def store(tmp_path: Path):
    cfg = load_config(tmp_path)
    vault = VaultStore(cfg)
    yield vault
    vault.close()


@pytest.fixture
def safe_urls(monkeypatch: pytest.MonkeyPatch):
    """Avoid DNS resolution in tests that exercise non-blocked URLs."""
    monkeypatch.setattr(research, "check_url_safety", lambda url: None)


def make_result(
    url: str,
    body: bytes | str = HTML_PAGE,
    *,
    status: int = 200,
    media_type: str = "text/html",
    final_url: str | None = None,
    headers: dict[str, str] | None = None,
) -> FetchResult:
    data = body if isinstance(body, bytes) else body.encode("utf-8")
    return FetchResult(
        url, final_url or url, status, dict(headers or {}), data, media_type
    )


def install_fetch(
    monkeypatch: pytest.MonkeyPatch, mapping: dict[str, Any]
) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_fetch(url: str, **kwargs: Any) -> FetchResult:
        calls.append((url, kwargs))
        value = mapping.get(url, mapping.get("*"))
        if isinstance(value, BaseException):
            raise value
        if callable(value):
            value = value(url, **kwargs)
        if isinstance(value, BaseException):
            raise value
        return value

    monkeypatch.setattr(research, "guarded_fetch", fake_fetch)
    return calls


def assert_report_schema(report: dict[str, Any], command: str) -> None:
    assert set(report) == REPORT_KEYS
    assert report["schema_version"] == 1
    assert report["report_id"].startswith("rep_")
    assert len(report["report_id"]) == 30
    assert report["command"] == command
    assert isinstance(report["query"], str)
    assert report["started_at"].endswith("Z")
    assert report["finished_at"].endswith("Z")
    assert isinstance(report["providers"], list)
    assert isinstance(report["warnings"], list)
    for entry in report["candidates"]:
        assert set(entry) == CANDIDATE_KEYS
        assert entry["status"] in STATUS_VALUES


def persisted_report(store: VaultStore, report: dict[str, Any]) -> dict[str, Any]:
    path = store.config.reports_dir / f"{report['report_id']}.json"
    assert path.exists()
    return json.loads(path.read_text(encoding="utf-8"))


def ingest_text(
    store: VaultStore,
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    text: str,
    *,
    media_type: str = "text/plain",
    final_url: str | None = None,
) -> str:
    install_fetch(
        monkeypatch,
        {
            url: make_result(
                url, text.encode("utf-8"), media_type=media_type, final_url=final_url
            )
        },
    )
    report = research.ingest_urls(store, [url])
    raw_id = report["candidates"][0]["raw_id"]
    assert raw_id is not None
    return raw_id


def _raise_assertion(message: str):
    def fn(*args: Any, **kwargs: Any):
        raise AssertionError(message)

    return fn


# ---------------------------------------------------------------------------
# Ingest, reports, raw snapshots


def test_ingest_urls_creates_raw_snapshot_report_and_audit(
    store, safe_urls, monkeypatch
):
    url = "https://93.184.216.34/page"
    calls = install_fetch(monkeypatch, {url: make_result(url)})

    report = research.ingest_urls(store, [url])

    assert_report_schema(report, "ingest")
    assert report["providers"] == ["urls"]
    assert len(report["candidates"]) == 1
    entry = report["candidates"][0]
    assert entry["url"] == url
    assert entry["final_url"] == url
    assert entry["provider"] == "urls"
    assert entry["http_status"] == 200
    assert entry["status"] == "ingested"
    assert entry["reason"] is None
    assert entry["extraction_status"] == "extracted"
    assert entry["raw_id"].startswith("raw_")
    assert len(calls) == 1
    _called_url, kwargs = calls[0]
    assert kwargs["timeout"] == 30.0
    assert kwargs["max_bytes"] == 20_000_000
    assert kwargs["max_redirects"] == 5
    assert persisted_report(store, report) == report

    raw = store.get_memory("raw", entry["raw_id"])
    assert raw is not None
    assert raw["type"] == "raw"
    assert raw["importance"] == 0.5
    assert raw["confidence"] == 0.5
    assert raw["verification"] == "not_applicable"
    assert raw["status"] == "active"
    assert raw["tags"] == []
    assert raw["project"] is None
    assert raw["source_url"] == url
    assert raw["final_url"] == url
    assert raw["http_status"] == 200
    assert raw["media_type"] == "text/html"
    assert raw["extraction_status"] == "extracted"
    assert raw["extractor"] == "stdlib-html"
    assert "Hello world & friends." in raw["extracted_text"]
    assert "Second paragraph." in raw["extracted_text"]
    assert "alert" not in raw["extracted_text"]
    assert "color:red" not in raw["extracted_text"]
    assert raw["headline"] == "Example Title"
    assert len(raw["content_hash"]) == 64
    assert raw["size_bytes"] == len(HTML_PAGE)
    assert store.load_raw_payload(entry["raw_id"]) == HTML_PAGE
    manifest = json.loads(raw["chunk_manifest"])
    assert manifest and manifest[0]["size"] > 0

    records = read_audit(store.root)
    assert len(records) == 1
    assert records[0]["action"] == "ingest"
    assert records[0]["status"] == "ok"
    assert records[0]["target_ids"] == [entry["raw_id"]]
    assert records[0]["sources"] == [url]
    assert records[0]["details"]["report_id"] == report["report_id"]


def test_ingest_same_url_and_content_is_cached(store, safe_urls, monkeypatch):
    url = "https://93.184.216.34/cache"
    install_fetch(monkeypatch, {url: make_result(url)})

    first = research.ingest_urls(store, [url])
    second = research.ingest_urls(store, [url])

    assert first["candidates"][0]["status"] == "ingested"
    second_entry = second["candidates"][0]
    assert second_entry["status"] == "cached"
    assert second_entry["raw_id"] == first["candidates"][0]["raw_id"]
    assert second_entry["extraction_status"] == "extracted"
    assert second_entry["reason"] is None
    assert len(store.list_memories("raw")) == 1
    assert first["report_id"] != second["report_id"]
    assert persisted_report(store, second) == second
    assert len(read_audit(store.root)) == 2


def test_ingest_rejects_non_http_scheme_without_state(store, monkeypatch):
    calls: list[Any] = []
    monkeypatch.setattr(research, "guarded_fetch", lambda *a, **k: calls.append((a, k)))

    with pytest.raises(UsageError):
        research.ingest_urls(store, ["file:///tmp/a.txt"])

    assert calls == []
    assert store.list_memories("raw") == []
    assert read_audit(store.root) == []
    reports_dir = store.config.reports_dir
    assert not reports_dir.exists() or list(reports_dir.iterdir()) == []


def test_ingest_private_address_blocked_without_fetch(store, monkeypatch):
    calls: list[Any] = []
    monkeypatch.setattr(research, "guarded_fetch", lambda *a, **k: calls.append((a, k)))

    report = research.ingest_urls(store, ["http://127.0.0.1/"])

    entry = report["candidates"][0]
    assert entry["status"] == "blocked"
    assert "blocked" in entry["reason"]
    assert entry["raw_id"] is None
    assert entry["http_status"] is None
    assert entry["final_url"] is None
    assert calls == []
    assert store.list_memories("raw") == []
    assert persisted_report(store, report) == report
    records = read_audit(store.root)
    assert len(records) == 1
    assert records[0]["status"] == "failed"
    assert records[0]["target_ids"] == []


def test_blocked_redirect_and_remaining_candidate_continues(
    store, safe_urls, monkeypatch
):
    url_blocked = "https://93.184.216.34/redir"
    url_ok = "https://93.184.216.34/ok"

    def fetch(url: str, **kwargs: Any) -> FetchResult:
        if url == url_blocked:
            raise BlockedError("blocked address: 10.0.0.1")
        return make_result(url)

    monkeypatch.setattr(research, "guarded_fetch", fetch)
    report = research.ingest_urls(store, [url_blocked, url_ok])

    first, second = report["candidates"]
    assert first["status"] == "blocked"
    assert "10.0.0.1" in first["reason"]
    assert second["status"] == "ingested"
    assert len(store.list_memories("raw")) == 1
    assert len(report["candidates"]) == 2


def test_failed_fetch_and_http_error_are_recorded(store, safe_urls, monkeypatch):
    install_fetch(
        monkeypatch,
        {
            URL_A: DomainError("fetch failed: connection refused"),
            URL_B: make_result(
                URL_B, b"not found", status=404, media_type="text/plain"
            ),
            URL_C: make_result(URL_C),
        },
    )

    report = research.ingest_urls(store, [URL_A, URL_B, URL_C])

    statuses = [c["status"] for c in report["candidates"]]
    assert statuses == ["failed", "failed", "ingested"]
    assert "connection refused" in report["candidates"][0]["reason"]
    assert report["candidates"][1]["http_status"] == 404
    assert report["candidates"][1]["raw_id"] is None
    assert report["candidates"][1]["final_url"] == URL_B
    assert len(store.list_memories("raw")) == 1
    assert len(read_audit(store.root)) == 1


# ---------------------------------------------------------------------------
# Extraction statuses


def test_extraction_statuses_unsupported_no_text_plain_text(
    store, safe_urls, monkeypatch
):
    url_pdf = "https://93.184.216.34/doc.pdf"
    url_empty = "https://93.184.216.34/empty"
    url_txt = "https://93.184.216.34/note.txt"
    url_img = "https://93.184.216.34/pic.png"
    monkeypatch.setitem(sys.modules, "fitz", None)
    monkeypatch.setitem(sys.modules, "pymupdf", None)
    pdf_bytes = b"%PDF-1.4 fake"
    install_fetch(
        monkeypatch,
        {
            url_pdf: make_result(url_pdf, pdf_bytes, media_type="application/pdf"),
            url_empty: make_result(
                url_empty,
                b"<html><head><title>Only Title</title><script>x()</script></head><body></body></html>",
                media_type="text/html",
            ),
            url_txt: make_result(
                url_txt, b"Line one\nLine two", media_type="text/plain"
            ),
            url_img: make_result(url_img, b"\x89PNG", media_type="image/png"),
        },
    )

    report = research.ingest_urls(store, [url_pdf, url_empty, url_txt, url_img])

    entries = report["candidates"]
    assert [e["status"] for e in entries] == [
        "unsupported",
        "ingested",
        "ingested",
        "unsupported",
    ]
    assert [e["extraction_status"] for e in entries] == [
        "unsupported",
        "no_text",
        "extracted",
        "unsupported",
    ]
    pdf_raw = store.get_memory("raw", entries[0]["raw_id"])
    assert pdf_raw["extraction_status"] == "unsupported"
    assert pdf_raw["extractor"] == "pypdf"
    assert pdf_raw["extracted_text"] is None
    assert store.load_raw_payload(entries[0]["raw_id"]) == pdf_bytes
    empty_raw = store.get_memory("raw", entries[1]["raw_id"])
    assert empty_raw["headline"] == "Only Title"
    assert empty_raw["extracted_text"] == ""
    txt_raw = store.get_memory("raw", entries[2]["raw_id"])
    assert txt_raw["extracted_text"] == "Line one\nLine two"
    assert txt_raw["extractor"] == "text"
    assert txt_raw["headline"] == "Line one Line two"
    img_raw = store.get_memory("raw", entries[3]["raw_id"])
    assert img_raw["extractor"] is None
    assert read_audit(store.root)[-1]["status"] == "ok"


# ---------------------------------------------------------------------------
# Research candidates and providers


def test_research_prefers_urls_then_candidates_file_before_providers(
    store, safe_urls, monkeypatch, tmp_path
):
    cand_file = tmp_path / "candidates.json"
    cand_file.write_text(
        json.dumps([URL_B, {"url": URL_C, "title": "C"}]), encoding="utf-8"
    )
    install_fetch(
        monkeypatch,
        {
            URL_A: make_result(URL_A),
            URL_B: make_result(URL_B),
            URL_C: make_result(URL_C),
        },
    )
    monkeypatch.setattr(
        research, "_run_search_provider", _raise_assertion("providers must not run")
    )

    report = research.research_query(
        store, "topic", urls=[URL_A], candidates_file=str(cand_file), limit=5
    )

    assert_report_schema(report, "research")
    assert [c["url"] for c in report["candidates"]] == [URL_A, URL_B, URL_C]
    assert [c["provider"] for c in report["candidates"]] == [
        "urls",
        "candidates",
        "candidates",
    ]
    assert report["providers"] == ["urls", "candidates"]
    assert all(c["status"] == "ingested" for c in report["candidates"])
    assert persisted_report(store, report) == report


def test_candidates_file_used_before_providers(store, safe_urls, monkeypatch, tmp_path):
    cand_file = tmp_path / "c.json"
    cand_file.write_text(
        json.dumps({"candidates": [{"url": URL_A, "provider": "harness"}]}),
        encoding="utf-8",
    )
    install_fetch(monkeypatch, {URL_A: make_result(URL_A)})
    monkeypatch.setattr(
        research, "_run_search_provider", _raise_assertion("providers must not run")
    )

    report = research.research_query(store, "topic", candidates_file=str(cand_file))

    assert [c["url"] for c in report["candidates"]] == [URL_A]
    assert report["candidates"][0]["provider"] == "harness"
    assert report["providers"] == ["harness"]


def test_research_limit_caps_explicit_candidates(
    store, safe_urls, monkeypatch, tmp_path
):
    cand_file = tmp_path / "three.json"
    cand_file.write_text(json.dumps([URL_A, URL_B, URL_C]), encoding="utf-8")
    install_fetch(
        monkeypatch,
        {
            URL_A: make_result(URL_A),
            URL_B: make_result(URL_B),
            URL_C: make_result(URL_C),
        },
    )

    report = research.research_query(
        store, "q", candidates_file=str(cand_file), limit=2
    )

    assert [c["url"] for c in report["candidates"]] == [URL_A, URL_B]


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps({"wrong": []}),
        json.dumps([123]),
        json.dumps([{"title": "missing url"}]),
        json.dumps(["file:///etc/passwd"]),
    ],
)
def test_candidates_file_invalid_raises_usage_error(
    store, safe_urls, tmp_path, content
):
    bad = tmp_path / "bad.json"
    bad.write_text(content, encoding="utf-8")

    with pytest.raises(UsageError):
        research.research_query(store, "q", candidates_file=str(bad))

    assert read_audit(store.root) == []
    reports_dir = store.config.reports_dir
    assert not reports_dir.exists() or list(reports_dir.iterdir()) == []


def test_candidates_file_missing_raises_usage_error(store, safe_urls, tmp_path):
    with pytest.raises(UsageError):
        research.research_query(
            store, "q", candidates_file=str(tmp_path / "missing.json")
        )


def test_provider_chain_skips_failing_provider(store, safe_urls, monkeypatch):
    monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)

    def ddg_down(store_arg, query, limit):
        raise DomainError("ddg blocked")

    monkeypatch.setattr(research, "_search_duckduckgo", ddg_down)
    monkeypatch.setattr(
        research,
        "_search_bing",
        lambda store_arg, query, limit: [{"url": URL_B, "title": "B"}],
    )
    install_fetch(monkeypatch, {URL_B: make_result(URL_B)})

    report = research.research_query(store, "q")

    assert report["providers"] == ["duckduckgo", "bing"]
    assert report["candidates"][0]["provider"] == "bing"
    assert report["candidates"][0]["status"] == "ingested"
    assert any("duckduckgo" in w and "failed" in w for w in report["warnings"])
    records = read_audit(store.root)
    assert records[-1]["action"] == "research"
    assert records[-1]["status"] == "ok"


def test_plugin_search_provider_overrides_builtin(store, safe_urls, monkeypatch):
    calls: list[tuple[str, int]] = []

    class SearchPlugin:
        def search(self, query: str, limit: int = 5):
            calls.append((query, limit))
            return [{"url": URL_A, "title": "Hello result"}]

    def fake_get_plugin(kind: str, name: str):
        if (kind, name) == ("search", "custom"):
            return SearchPlugin()
        return None

    monkeypatch.setattr(research, "get_plugin", fake_get_plugin)
    store.config.values["search"]["providers"] = ["custom"]
    install_fetch(monkeypatch, {URL_A: make_result(URL_A)})

    report = research.research_query(store, "hello")

    assert calls == [("hello", 5)]
    assert report["candidates"][0]["provider"] == "custom"
    assert report["candidates"][0]["status"] == "ingested"
    assert report["providers"] == ["custom"]


def test_discover_query_returns_ranked_candidates_without_fetching_pages(
    store, safe_urls, monkeypatch
):
    monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)
    monkeypatch.setattr(
        research,
        "_search_duckduckgo",
        lambda store_arg, query, limit: [
            {"url": URL_B, "title": "Second"},
            {"url": URL_B, "title": "Duplicate"},
            {"url": URL_A, "title": "First"},
        ],
    )
    monkeypatch.setattr(
        research,
        "guarded_fetch",
        _raise_assertion("discover must not fetch candidate pages"),
    )

    result = research.discover_query(store, "q", limit=5)

    assert result == [
        {"url": URL_B, "title": "Second", "provider": "duckduckgo"},
        {"url": URL_A, "title": "First", "provider": "duckduckgo"},
    ]


def test_discover_query_raises_when_all_providers_fail(store, monkeypatch):
    monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)

    def down(store_arg, query, limit):
        raise DomainError("network down")

    monkeypatch.setattr(research, "_search_duckduckgo", down)
    monkeypatch.setattr(research, "_search_bing", down)

    with pytest.raises(DomainError) as excinfo:
        research.discover_query(store, "q")

    message = str(excinfo.value)
    assert "duckduckgo" in message
    assert "bing" in message


def test_builtin_duckduckgo_html_parser(store, safe_urls, monkeypatch):
    ddg_html = (
        b'<a class="result__a" href="//duckduckgo.com/l/?uddg='
        b'https%3A%2F%2Fexample.org%2Fpython-sqlite">Python SQLite &amp; Only</a>'
    )
    calls: list[str] = []

    def fake_fetch(url: str, **kwargs: Any) -> FetchResult:
        calls.append(url)
        return make_result(url, ddg_html, media_type="text/html")

    monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)
    monkeypatch.setattr(research, "guarded_fetch", fake_fetch)

    result = research.discover_query(store, "python sqlite", limit=3)

    assert result == [
        {
            "url": "https://example.org/python-sqlite",
            "title": "Python SQLite & Only",
            "provider": "duckduckgo",
        }
    ]
    assert len(calls) == 1
    assert "html.duckduckgo.com" in calls[0]


def test_builtin_bing_provider_after_ddg_failure(store, safe_urls, monkeypatch):
    monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)

    def ddg_down(store_arg, query, limit):
        raise DomainError("ddg failed")

    monkeypatch.setattr(research, "_search_duckduckgo", ddg_down)
    bing_html = b'<li class="b_algo"><h2><a href="https://example.org/python-sqlite-guide">Python SQLite &amp; More</a></h2></li>'
    calls: list[str] = []

    def fake_fetch(url: str, **kwargs: Any) -> FetchResult:
        calls.append(url)
        return make_result(url, bing_html, media_type="text/html")

    monkeypatch.setattr(research, "guarded_fetch", fake_fetch)

    result = research.discover_query(store, "python sqlite", limit=3)

    assert result == [
        {
            "url": "https://example.org/python-sqlite-guide",
            "title": "Python SQLite & More",
            "provider": "bing",
        }
    ]
    assert len(calls) == 1
    assert "bing.com/search" in calls[0]


def test_research_no_candidates_persists_report_with_provider_errors(
    store, monkeypatch
):
    monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)

    def down(store_arg, query, limit):
        raise DomainError("network down")

    monkeypatch.setattr(research, "_search_duckduckgo", down)
    monkeypatch.setattr(research, "_search_bing", down)

    report = research.research_query(store, "nothing")

    assert_report_schema(report, "research")
    assert report["candidates"] == []
    assert report["providers"] == ["duckduckgo", "bing"]
    assert any("duckduckgo" in w for w in report["warnings"])
    assert any("bing" in w for w in report["warnings"])
    assert persisted_report(store, report) == report
    records = read_audit(store.root)
    assert len(records) == 1
    assert records[0]["action"] == "research"
    assert records[0]["status"] == "failed"


# ---------------------------------------------------------------------------
# Solver adapters


def test_solver_not_called_for_normal_200(store, safe_urls, monkeypatch):
    store.config.values["solver"]["enabled"] = True
    store.config.values["solver"]["adapter"] = "testsolver"
    called: list[str] = []

    class Solver:
        def solve(self, url: str, timeout: float = 60):
            called.append(url)
            raise AssertionError("solver must not be called for a normal page")

    monkeypatch.setattr(
        research,
        "get_plugin",
        lambda kind, name: (
            Solver() if (kind, name) == ("solver", "testsolver") else None
        ),
    )
    install_fetch(monkeypatch, {URL_A: make_result(URL_A)})

    report = research.ingest_urls(store, [URL_A])

    assert report["candidates"][0]["status"] == "ingested"
    assert called == []


def test_solver_plugin_resolves_challenge(store, safe_urls, monkeypatch):
    store.config.values["solver"]["enabled"] = True
    store.config.values["solver"]["adapter"] = "testsolver"
    store.config.values["solver"]["timeout_seconds"] = 12
    calls: list[tuple[str, float]] = []

    class Solver:
        def solve(self, url: str, timeout: float = 60):
            calls.append((url, timeout))
            return {
                "status": 200,
                "final_url": url,
                "body": (
                    "<html><head><title>After Solver</title></head>"
                    "<body><p>Solved text body.</p></body></html>"
                ),
                "headers": {"Content-Type": "text/html"},
            }

    monkeypatch.setattr(
        research,
        "get_plugin",
        lambda kind, name: (
            Solver() if (kind, name) == ("solver", "testsolver") else None
        ),
    )
    challenge = make_result(
        URL_A,
        b"<html><title>Just a moment...</title><body>cf-chl</body></html>",
        status=403,
    )
    install_fetch(monkeypatch, {URL_A: challenge})

    report = research.ingest_urls(store, [URL_A])

    entry = report["candidates"][0]
    assert calls == [(URL_A, 12.0)]
    assert entry["status"] == "ingested"
    assert entry["http_status"] == 200
    raw = store.get_memory("raw", entry["raw_id"])
    assert raw["extracted_text"] == "Solved text body."
    assert raw["headline"] == "After Solver"


def test_challenge_without_solver_records_blocked(store, safe_urls, monkeypatch):
    monkeypatch.setattr(
        research, "get_plugin", _raise_assertion("solver must not be consulted")
    )
    challenge = make_result(
        URL_A,
        b"<html><body>Attention Required! | Cloudflare</body></html>",
        status=403,
    )
    install_fetch(monkeypatch, {URL_A: challenge})

    report = research.ingest_urls(store, [URL_A])

    entry = report["candidates"][0]
    assert entry["status"] == "blocked"
    assert entry["http_status"] == 403
    assert entry["final_url"] == URL_A
    assert "challenge" in entry["reason"]
    assert "solver disabled" in entry["reason"]
    assert entry["raw_id"] is None


def test_challenge_marker_on_200_without_solver_blocked(store, safe_urls, monkeypatch):
    page = make_result(
        URL_C,
        b"<html><body>Checking your browser before accessing the site</body></html>",
        status=200,
    )
    install_fetch(monkeypatch, {URL_C: page})

    report = research.ingest_urls(store, [URL_C])

    entry = report["candidates"][0]
    assert entry["status"] == "blocked"
    assert entry["http_status"] == 200
    assert "challenge" in entry["reason"]


def test_solver_failure_continues_remaining_candidates(store, safe_urls, monkeypatch):
    store.config.values["solver"]["enabled"] = True

    def fake_urlopen(request, timeout=None):
        raise URLError("connection refused")

    monkeypatch.setattr(research, "urlopen", fake_urlopen)

    def fetch(url: str, **kwargs: Any) -> FetchResult:
        if url == URL_A:
            return make_result(
                url, b"<html><body>Just a moment...</body></html>", status=403
            )
        return make_result(url)

    monkeypatch.setattr(research, "guarded_fetch", fetch)

    report = research.ingest_urls(store, [URL_A, URL_B])

    assert_report_schema(report, "ingest")
    blocked, ok = report["candidates"]
    assert blocked["url"] == URL_A
    assert blocked["status"] == "blocked"
    assert blocked["http_status"] == 403
    assert "FlareSolverr" in blocked["reason"]
    assert blocked["raw_id"] is None
    assert ok["status"] == "ingested"
    assert len(store.list_memories("raw")) == 1
    assert any("flaresolverr" in w for w in report["warnings"])
    persisted = persisted_report(store, report)
    assert persisted["candidates"][0]["url"] == URL_A
    assert persisted["candidates"][0]["status"] == "blocked"


def test_flaresolverr_builtin_adapter_request_shape(store, safe_urls, monkeypatch):
    store.config.values["solver"]["enabled"] = True
    store.config.values["solver"]["url"] = "http://127.0.0.1:8191/v1"
    store.config.values["solver"]["timeout_seconds"] = 15
    captured: dict[str, Any] = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc: object):
            return False

        def read(self) -> bytes:
            payload = {
                "status": "ok",
                "solution": {
                    "url": URL_A,
                    "status": 200,
                    "response": (
                        "<html><head><title>Flare</title></head>"
                        "<body><p>Flare solved content.</p></body></html>"
                    ),
                    "headers": {"Content-Type": "text/html"},
                },
            }
            return json.dumps(payload).encode("utf-8")

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["data"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(research, "urlopen", fake_urlopen)
    challenge = make_result(
        URL_A, b"<html><body>cf-chl challenge</body></html>", status=503
    )
    install_fetch(monkeypatch, {URL_A: challenge})

    report = research.ingest_urls(store, [URL_A])

    entry = report["candidates"][0]
    assert captured["url"] == "http://127.0.0.1:8191/v1"
    assert captured["data"] == {"cmd": "request.get", "url": URL_A, "maxTimeout": 15000}
    assert captured["timeout"] == 15.0
    assert entry["status"] == "ingested"
    raw = store.get_memory("raw", entry["raw_id"])
    assert "Flare solved content." in raw["extracted_text"]


def test_flaresolverr_error_response_blocks_candidate(store, safe_urls, monkeypatch):
    store.config.values["solver"]["enabled"] = True

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc: object):
            return False

        def read(self) -> bytes:
            return json.dumps({"status": "error", "message": "Challenge lost"}).encode(
                "utf-8"
            )

    monkeypatch.setattr(
        research, "urlopen", lambda request, timeout=None: FakeResponse()
    )
    challenge = make_result(
        URL_A, b"<html><body>Just a moment...</body></html>", status=429
    )
    install_fetch(monkeypatch, {URL_A: challenge})

    report = research.ingest_urls(store, [URL_A])

    entry = report["candidates"][0]
    assert entry["status"] == "blocked"
    assert "solver flaresolverr failed" in entry["reason"]
    assert "Challenge lost" in entry["reason"]


def test_solver_unknown_adapter_records_blocked(store, safe_urls, monkeypatch):
    store.config.values["solver"]["enabled"] = True
    store.config.values["solver"]["adapter"] = "missing"
    monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)
    challenge = make_result(
        URL_A, b"<html><body>Just a moment...</body></html>", status=403
    )
    install_fetch(monkeypatch, {URL_A: challenge})

    report = research.ingest_urls(store, [URL_A])

    entry = report["candidates"][0]
    assert entry["status"] == "blocked"
    assert "unknown solver adapter: missing" in entry["reason"]


# ---------------------------------------------------------------------------
# Claim verification


def test_claim_add_verified_with_nfc_and_whitespace_collapse(
    store, safe_urls, monkeypatch
):
    url = "https://93.184.216.34/claims"
    raw_id = ingest_text(
        store, monkeypatch, url, "The cafe\u0301   serves\n\tfresh bread daily."
    )
    quote = "The caf\u00e9 serves fresh bread daily."
    claim = "The caf\u00e9 serves fresh bread daily."

    assert store.list_memories("distilled") == []
    audit_before = len(read_audit(store.root))
    assert research.verify_claim(store, raw_id, url, quote) == {
        "verified": True,
        "reason": None,
    }
    assert store.list_memories("distilled") == []
    assert len(read_audit(store.root)) == audit_before

    record = research.add_claim(store, raw_id, url, quote, claim)

    assert record["id"].startswith("dist_")
    assert record["verification"] == "verified"
    assert record["raw_id"] == raw_id
    assert record["source_url"] == url
    assert record["quote"] == quote
    assert record["quote_start"] == 0
    assert record["quote_end"] == len(quote)
    assert record["body"] == claim
    assert record["importance"] == 0.5
    assert record["confidence"] == 0.5
    assert record["tags"] == []
    assert record["project"] is None
    assert record["status"] == "active"
    assert record["audit_error"] is None
    assert record["audited_at"] is not None
    stored = store.get_memory("distilled", record["id"])
    assert stored["verification"] == "verified"
    assert stored["quote_start"] == 0
    assert stored["quote_end"] == len(quote)
    records = read_audit(store.root)
    assert len(records) == audit_before + 1
    assert records[-1]["action"] == "claim.add"
    assert records[-1]["target_ids"] == [record["id"]]
    assert records[-1]["status"] == "ok"
    assert records[-1]["details"]["verified"] is True


def test_claim_add_url_mismatch_and_final_url_match(store, safe_urls, monkeypatch):
    requested = "https://93.184.216.34/start"
    final = "https://93.184.216.34/final"
    install_fetch(
        monkeypatch,
        {
            requested: make_result(
                requested,
                b"Plain text quote here.",
                media_type="text/plain",
                final_url=final,
            )
        },
    )
    report = research.ingest_urls(store, [requested])
    raw_id = report["candidates"][0]["raw_id"]

    bad = research.add_claim(
        store,
        raw_id,
        "https://93.184.216.34/other",
        "Plain text quote here.",
        "Claim text ok",
    )
    assert bad["verification"] == "unverified"
    assert "URL" in bad["audit_error"]
    assert bad["quote_start"] == 0
    assert bad["quote_end"] == len("Plain text quote here.")
    verify_bad = research.verify_claim(
        store, raw_id, "https://93.184.216.34/other", "Plain text quote here."
    )
    assert verify_bad["verified"] is False
    assert verify_bad["reason"]

    good_requested = research.add_claim(
        store, raw_id, requested, "Plain text quote here.", "Requested URL matches"
    )
    assert good_requested["verification"] == "verified"
    good_final = research.add_claim(
        store, raw_id, final, "Plain text quote here.", "Final URL matches"
    )
    assert good_final["verification"] == "verified"


def test_claim_add_quote_mismatch_unverified(store, safe_urls, monkeypatch):
    url = "https://93.184.216.34/quote"
    raw_id = ingest_text(store, monkeypatch, url, "alpha beta gamma")

    verify = research.verify_claim(store, raw_id, url, "missing words")
    assert verify["verified"] is False
    assert "quote not found" in verify["reason"]

    record = research.add_claim(
        store, raw_id, url, "missing words", "Claim about missing words"
    )

    assert record["verification"] == "unverified"
    assert record["audit_error"] == "quote not found in raw extracted text"
    assert record["quote_start"] == -1
    assert record["quote_end"] == -1
    last = read_audit(store.root)[-1]
    assert last["action"] == "claim.add"
    assert last["status"] == "ok"
    assert last["details"]["verified"] is False


def test_claim_add_missing_raw_raises_without_record(store, safe_urls, monkeypatch):
    missing = "raw_" + "0" * 26

    with pytest.raises(DomainError):
        research.add_claim(store, missing, URL_A, "quote", "claim text")

    assert store.list_memories("distilled") == []
    assert read_audit(store.root) == []
    verify = research.verify_claim(store, missing, URL_A, "quote")
    assert set(verify) == {"verified", "reason"}
    assert verify["verified"] is False
    assert "not found" in verify["reason"]


def test_claim_add_quote_on_unsupported_raw_is_unverified(
    store, safe_urls, monkeypatch
):
    url = "https://93.184.216.34/image.png"
    install_fetch(
        monkeypatch, {url: make_result(url, b"\x89PNG", media_type="image/png")}
    )
    raw_id = research.ingest_urls(store, [url])["candidates"][0]["raw_id"]

    record = research.add_claim(store, raw_id, url, "anything", "Claim against image")

    assert record["verification"] == "unverified"
    assert "no extracted text" in record["audit_error"]
    assert "unsupported" in record["audit_error"]


def test_claim_add_accepts_section_parameter(store, safe_urls, monkeypatch):
    url = "https://93.184.216.34/section"
    raw_id = ingest_text(store, monkeypatch, url, "Sectioned quote is present.")

    record = research.add_claim(
        store,
        raw_id,
        url,
        "Sectioned quote is present.",
        "Sectioned claim",
        section="## Methods",
    )

    assert record["verification"] == "verified"
    assert read_audit(store.root)[-1]["details"]["section"] == "## Methods"


# ---------------------------------------------------------------------------
# Claim audit transitions


def test_audit_claims_transitions_and_failed_state(store, safe_urls, monkeypatch):
    url = "https://93.184.216.34/audit"
    raw_id = ingest_text(store, monkeypatch, url, "Verified sentence stays here.")
    claim = research.add_claim(
        store,
        raw_id,
        url,
        "Verified sentence stays here.",
        "Verified sentence stays here.",
    )
    cid = claim["id"]

    first = research.audit_claims(store)
    assert first["ok"] is True
    assert first["checked"] == 1
    assert first["passed"] == 1
    assert first["failed"] == 0
    assert first["verified"] == 1
    assert first["failed_ids"] == []
    row = first["rows"][0]
    assert row["id"] == cid
    assert row["passed"] is True
    assert row["previous_verification"] == "verified"
    assert row["verification"] == "verified"
    assert row["reason"] is None
    assert store.get_memory("distilled", cid)["verification"] == "verified"
    last = read_audit(store.root)[-1]
    assert last["action"] == "audit"
    assert last["status"] == "ok"
    assert last["target_ids"] == [cid]

    store.delete_memory("raw", raw_id)
    second = research.audit_claims(store)
    assert second["ok"] is False
    assert second["failed"] == 1
    assert second["failed_ids"] == [cid]
    row = second["rows"][0]
    assert row["passed"] is False
    assert row["previous_verification"] == "verified"
    assert row["verification"] == "failed"
    assert "raw snapshot not found" in row["reason"]
    stored = store.get_memory("distilled", cid)
    assert stored["verification"] == "failed"
    assert "raw snapshot not found" in stored["audit_error"]
    last = read_audit(store.root)[-1]
    assert last["action"] == "audit"
    assert last["status"] == "failed"
    assert last["error"]
    assert last["details"]["failed_ids"] == [cid]

    third = research.audit_claims(store)
    assert third["ok"] is False
    assert third["rows"][0]["previous_verification"] == "failed"
    assert third["rows"][0]["verification"] == "unverified"
    assert third["rows"][0]["passed"] is False
    assert third["unverified"] == 1
    assert third["failed_state"] == 0
    assert store.get_memory("distilled", cid)["verification"] == "unverified"

    fourth = research.audit_claims(store)
    assert fourth["rows"][0]["previous_verification"] == "unverified"
    assert fourth["rows"][0]["verification"] == "unverified"
    assert store.get_memory("distilled", cid)["verification"] == "unverified"


def test_audit_claims_promotes_passing_unverified_claim(store, safe_urls, monkeypatch):
    url = "https://93.184.216.34/promote"
    raw_id = ingest_text(store, monkeypatch, url, "Correct quote text.")
    bad = research.add_claim(store, raw_id, url, "not present anywhere", "Claim one")
    assert bad["verification"] == "unverified"
    assert bad["audit_error"] == "quote not found in raw extracted text"

    store.update_memory("distilled", bad["id"], {}, {"quote": "Correct quote text."})
    result = research.audit_claims(store, claim_id=bad["id"])

    assert result["ok"] is True
    assert result["checked"] == 1
    assert result["passed"] == 1
    row = result["rows"][0]
    assert row["previous_verification"] == "unverified"
    assert row["verification"] == "verified"
    assert row["reason"] is None
    stored = store.get_memory("distilled", bad["id"])
    assert stored["verification"] == "verified"
    assert stored["audit_error"] is None
    assert stored["audited_at"] is not None


def test_audit_claims_single_claim_and_unknown_id(store, safe_urls, monkeypatch):
    url = "https://93.184.216.34/single"
    raw_id = ingest_text(store, monkeypatch, url, "Quote shared across claims.")
    first = research.add_claim(
        store, raw_id, url, "Quote shared across claims.", "Claim one"
    )
    second = research.add_claim(
        store, raw_id, url, "Quote shared across claims.", "Claim two"
    )
    store.delete_memory("raw", raw_id)

    single = research.audit_claims(store, claim_id=first["id"])
    assert single["checked"] == 1
    assert single["rows"][0]["id"] == first["id"]
    assert single["rows"][0]["verification"] == "failed"
    assert store.get_memory("distilled", first["id"])["verification"] == "failed"
    assert store.get_memory("distilled", second["id"])["verification"] == "verified"
    assert read_audit(store.root)[-1]["target_ids"] == [first["id"]]

    audit_count = len(read_audit(store.root))
    with pytest.raises(DomainError):
        research.audit_claims(store, claim_id="dist_" + "0" * 26)
    with pytest.raises(DomainError):
        research.audit_claims(store, claim_id=raw_id)
    assert len(read_audit(store.root)) == audit_count


def test_audit_claims_mixed_counts(store, safe_urls, monkeypatch):
    url = "https://93.184.216.34/mixed"
    raw_id = ingest_text(store, monkeypatch, url, "First stable quote here.")
    ok_claim = research.add_claim(
        store, raw_id, url, "First stable quote here.", "Verified claim"
    )
    missing_claim = research.add_claim(
        store, raw_id, url, "First stable quote here.", "Will lose raw"
    )
    unverified_claim = research.add_claim(
        store, raw_id, url, "absent quote", "Never verified"
    )
    store.delete_memory("raw", raw_id)

    result = research.audit_claims(store)

    assert result["ok"] is False
    assert result["checked"] == 3
    assert result["passed"] == 0
    assert result["failed"] == 3
    assert result["verified"] == 0
    assert result["failed_state"] == 2
    assert result["unverified"] == 1
    assert set(result["failed_ids"]) == {
        ok_claim["id"],
        missing_claim["id"],
        unverified_claim["id"],
    }
    states = {row["id"]: row["verification"] for row in result["rows"]}
    assert states[ok_claim["id"]] == "failed"
    assert states[missing_claim["id"]] == "failed"
    assert states[unverified_claim["id"]] == "unverified"


def test_solver_plugin_callable_with_only_url(store, safe_urls, monkeypatch):
    store.config.values["solver"]["enabled"] = True
    store.config.values["solver"]["adapter"] = "minimal"
    seen: list[str] = []

    def plugin(url: str):
        seen.append(url)
        return "<html><body>Minimal solver body.</body></html>"

    monkeypatch.setattr(
        research,
        "get_plugin",
        lambda kind, name: plugin if (kind, name) == ("solver", "minimal") else None,
    )
    challenge = make_result(
        URL_A, b"<html><body>Just a moment...</body></html>", status=403
    )
    install_fetch(monkeypatch, {URL_A: challenge})

    report = research.ingest_urls(store, [URL_A])

    entry = report["candidates"][0]
    assert seen == [URL_A]
    assert entry["status"] == "ingested"
    raw = store.get_memory("raw", entry["raw_id"])
    assert "Minimal solver body." in raw["extracted_text"]


def test_duck_typed_fetch_result_is_accepted(store, safe_urls, monkeypatch):
    class DuckResult:
        def __init__(self):
            self.requested_url = URL_A
            self.final_url = URL_A
            self.status = 200
            self.headers = {"content-type": "text/html"}
            self.body = b"<html><body>Duck typed content.</body></html>"
            self.media_type = "text/html"

    monkeypatch.setattr(research, "guarded_fetch", lambda url, **kwargs: DuckResult())

    report = research.ingest_urls(store, [URL_A])

    entry = report["candidates"][0]
    assert entry["status"] == "ingested"
    raw = store.get_memory("raw", entry["raw_id"])
    assert raw["extracted_text"] == "Duck typed content."
