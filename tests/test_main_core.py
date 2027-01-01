"""Main-owned core tests: config, vault store, security, backup, token resolution."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from jjjardev_stack import backup, webapp
from jjjardev_stack.config import DEFAULTS, Config, load_config
from jjjardev_stack.errors import BlockedError, DomainError, UsageError
from jjjardev_stack.models import card_from_memory, now_iso, validate_card_fields
from jjjardev_stack.security import (
    check_url_safety,
    guarded_fetch,
    redact_text,
    sanitize_environment,
    validate_http_url,
)
from jjjardev_stack.vaults import VaultStore, body_hash, chunk_bytes


def make_store(tmp_path: Path) -> VaultStore:
    config = Config(
        root=tmp_path,
        config_path=tmp_path / "jds.toml",
        values=json.loads(json.dumps(DEFAULTS)),
    )
    return VaultStore(config)


def memory_row(mid: str, vault: str, text: str = "hello memory") -> dict:
    return {
        "id": mid,
        "type": vault,
        "schema_version": 1,
        "headline": "Hello memory",
        "abstract": "A short memory for core tests",
        "body": text,
        "tags": ["alpha"],
        "project": "p",
        "importance": 0.5,
        "confidence": 0.5,
        "verification": "asserted",
        "status": "active",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "expires_at": None,
        "retrieval_count": 0,
        "last_accessed_at": None,
        "pinned": 0,
        "body_hash": body_hash(text),
    }


def test_validate_card_fields_limits():
    with pytest.raises(UsageError):
        validate_card_fields(" ".join(["w"] * 13), "ok")
    with pytest.raises(UsageError):
        validate_card_fields("w" * 97, "ok")
    with pytest.raises(UsageError):
        validate_card_fields("ok", " ".join(["w"] * 41))
    with pytest.raises(UsageError):
        validate_card_fields("ok", "w" * 261)
    assert validate_card_fields("ok", "fine", ["Alpha", "alpha", " BETA "]) == [
        "alpha",
        "beta",
    ]


def test_card_from_memory_excludes_body():
    card = card_from_memory(
        memory_row("st_01JQ8Z3K5N0A2B3C4D5E6F7G8K", "short_term"), link_count=2
    )
    assert card["link_count"] == 2 and "body" not in card and "source_urls" not in card


def test_security_url_and_redaction():
    assert validate_http_url("https://example.com/a") == "https://example.com/a"
    with pytest.raises(UsageError):
        validate_http_url("file:///tmp/x")
    assert check_url_safety("http://127.0.0.1/") is not None
    assert check_url_safety("http://169.254.169.254/") is not None
    env = {"MY_TOKEN": "supersecretvalue", "NORMAL": "visible"}
    san = sanitize_environment(env)
    assert san["MY_TOKEN"] == "[REDACTED]" and san["NORMAL"] == "visible"
    assert "supersecretvalue" not in redact_text("token=supersecretvalue", env=env)


def test_guarded_fetch_blocks_private():
    with pytest.raises(BlockedError):
        guarded_fetch("http://127.0.0.1/")


def test_vault_store_crud_fts_and_chunks(tmp_path: Path):
    store = make_store(tmp_path)
    try:
        row = memory_row(
            "st_01JQ8Z3K5N0A2B3C4D5E6F7G8K", "short_term", "alpha beta gamma"
        )
        store.insert_memory("short_term", row, {"promoted_to": None})
        got = store.get_memory("short_term", row["id"])
        assert got and got["body"] == "alpha beta gamma"
        hits = store.fts_search("short_term", "beta")
        assert [h["id"] for h in hits] == [row["id"]]
        assert store.check_storage() == []

        raw_id = "raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H"
        raw_row = memory_row(raw_id, "raw", "raw body text")
        type_row = {
            "source_url": "https://example.com",
            "final_url": "https://example.com",
            "fetched_at": now_iso(),
            "http_status": 200,
            "media_type": "text/plain",
            "content_hash": "h",
            "size_bytes": 3,
            "extraction_status": "extracted",
            "extractor": "t",
            "extracted_text": "raw body text",
            "chunk_manifest": "[]",
        }
        store.insert_memory("raw", raw_row, type_row)
        data = b"abc" * 100000
        info = store.store_raw_payload(raw_id, data)
        assert store.load_raw_payload(raw_id) == data
        store.delete_memory("raw", raw_id)
        with pytest.raises(DomainError):
            store.load_raw_payload(raw_id)
        assert info["size_bytes"] == len(data)
    finally:
        store.close()


def test_backup_roundtrip_and_populated_reject(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "jds.toml").write_text("x = 1\n", encoding="utf-8")
    (src / "HANDOFF.json").write_text(
        json.dumps({"schema_version": 1}) + "\n", encoding="utf-8"
    )
    (src / "state" / "reports").mkdir(parents=True)
    (src / "state" / "reports" / "rep_x.json").write_text("{}", encoding="utf-8")
    (src / "artifacts").mkdir()
    cfg = Config(
        root=src, config_path=src / "jds.toml", values=json.loads(json.dumps(DEFAULTS))
    )
    out = tmp_path / "backup.tar.gz"
    info = backup.export_workspace(cfg, out)
    assert info["files"] >= 3 and out.is_file()
    dst = tmp_path / "dst"
    restored = backup.restore_workspace(
        Config(
            root=dst,
            config_path=dst / "jds.toml",
            values=json.loads(json.dumps(DEFAULTS)),
        ),
        out,
    )
    assert restored["restored_files"] == info["files"]
    assert (dst / "state" / "reports" / "rep_x.json").read_text(
        encoding="utf-8"
    ) == "{}"
    with pytest.raises(UsageError):
        backup.restore_workspace(
            Config(
                root=dst,
                config_path=dst / "jds.toml",
                values=json.loads(json.dumps(DEFAULTS)),
            ),
            out,
        )


def test_token_resolution_precedence(tmp_path: Path, monkeypatch):
    cfg = Config(
        root=tmp_path,
        config_path=tmp_path / "jds.toml",
        values=json.loads(json.dumps(DEFAULTS)),
    )
    monkeypatch.delenv("JDS_WEB_TOKEN", raising=False)
    monkeypatch.delenv("JDS_WEB_TOKEN_FILE", raising=False)
    token, source = webapp.resolve_token(cfg)
    assert source == "generated" and len(token) >= 32
    monkeypatch.setenv("JDS_WEB_TOKEN", "1234567890abcdef")
    assert webapp.resolve_token(cfg) == ("1234567890abcdef", "env")
    monkeypatch.delenv("JDS_WEB_TOKEN")
    secret = tmp_path / "token"
    secret.write_text("fedcba0987654321\n", encoding="utf-8")
    os.chmod(secret, 0o600)
    monkeypatch.setenv("JDS_WEB_TOKEN_FILE", str(secret))
    assert webapp.resolve_token(cfg) == ("fedcba0987654321", "file")
    os.chmod(secret, 0o644)
    with pytest.raises(UsageError):
        webapp.resolve_token(cfg)


def test_load_config_missing_defaults(tmp_path: Path):
    cfg = load_config(tmp_path)
    assert cfg.get("web", "port") == 8770
    assert cfg.get("retrieval", "graph_hops") == 2
    assert chunk_bytes(b"") == [b""]
    assert len(chunk_bytes(b"x" * 300000)) >= 1


def test_broken_plugin_is_skipped(monkeypatch):
    from jjjardev_stack import plugins

    class EP:
        def __init__(self, name, broken=False):
            self.name = name
            self.broken = broken

        def load(self):
            if self.broken:
                raise RuntimeError("broken renderer")
            return object()

    class EPS:
        def __init__(self):
            self._items = [EP("broken", True), EP("working", False)]

        def select(self, group=None):
            return self._items

    monkeypatch.setattr(plugins, "entry_points", lambda: EPS())
    found = plugins.discover_plugins("renderer")
    assert set(found) == {"working"}
