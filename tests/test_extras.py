"""Optional extras coverage: real PDF/DOCX extraction, quote verification, dense embedding."""

from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

from jjjardev_stack import research, retrieval
from jjjardev_stack.config import load_config
from jjjardev_stack.security import FetchResult
from jjjardev_stack.vaults import VaultStore


def _minimal_pdf(text: str) -> bytes:
    safe = text.replace("(", "\\(").replace(")", "\\)")
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] "
            "/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        f"<< /Length {len(safe) + 44} >>\nstream\nBT /F1 12 Tf 20 100 Td ({safe}) Tj ET\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n{obj}\nendobj\n".encode("latin-1"))
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


def _ingest_and_verify(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    url: str,
    data: bytes,
    media_type: str,
    quote: str,
) -> dict:
    monkeypatch.setattr(research, "check_url_safety", lambda _url: None)

    def fake_fetch(target: str, **_kwargs) -> FetchResult:
        return FetchResult(target, target, 200, {}, data, media_type)

    monkeypatch.setattr(research, "guarded_fetch", fake_fetch)
    store = VaultStore(load_config(tmp_path))
    try:
        report = research.ingest_urls(store, [url])
        entry = report["candidates"][0]
        assert entry["extraction_status"] == "extracted"
        raw_id = entry["raw_id"]
        raw = store.get_memory("raw", raw_id)
        assert raw["extraction_status"] == "extracted"
        claim = research.add_claim(store, raw_id, url, quote, "Fixture claim text")
        assert claim["verification"] == "verified"
        return {"raw": raw, "claim": claim}
    finally:
        store.close()


def test_documents_extra_extracts_docx_and_verifies_quote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_paragraph("HiliSenti sample sentence for quote verification.")
    buffer = io.BytesIO()
    document.save(buffer)
    result = _ingest_and_verify(
        tmp_path,
        monkeypatch,
        url="https://93.184.216.34/sample.docx",
        data=buffer.getvalue(),
        media_type=research.DOCX_MIME,
        quote="HiliSenti sample sentence",
    )
    assert result["raw"]["extractor"] == "python-docx"


def test_documents_extra_extracts_pdf_and_verifies_quote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    pytest.importorskip("pypdf")
    result = _ingest_and_verify(
        tmp_path,
        monkeypatch,
        url="https://93.184.216.34/sample.pdf",
        data=_minimal_pdf("HiliSenti PDF quote sentence"),
        media_type="application/pdf",
        quote="HiliSenti PDF quote sentence",
    )
    assert result["raw"]["extractor"] == "pypdf"


def test_dense_extra_reports_dense_retrieval_mode(monkeypatch: pytest.MonkeyPatch):
    if os.environ.get("JDS_REQUIRE_EXTRAS") != "1":
        pytest.skip("set JDS_REQUIRE_EXTRAS=1 in the extras CI job")
    pytest.importorskip("fastembed")
    retrieval._DENSE_FAILED.discard("BAAI/bge-small-en-v1.5")
    model, vector = retrieval.embed_text(
        "Filipino sentiment analysis", dense_model="BAAI/bge-small-en-v1.5"
    )
    assert model == "BAAI/bge-small-en-v1.5"
    assert len(vector) > 32
