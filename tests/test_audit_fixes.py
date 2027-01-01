"""Regression tests for the Stage 4 audit findings (blockers/majors)."""

from __future__ import annotations

import http.client
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from jjjardev_stack import (
    artifacts,
    backup,
    cli,
    graph,
    research,
    security,
    webapp,
)
from jjjardev_stack.config import load_config
from jjjardev_stack.errors import BlockedError, DomainError, UsageError
from jjjardev_stack.ids import new_id
from jjjardev_stack.models import now_iso
from jjjardev_stack.vaults import VaultStore, body_hash

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def jds(
    ws: Path, *args: str, expect: int | None = 0, env_extra: dict | None = None
) -> subprocess.CompletedProcess:
    env = {**ENV, **(env_extra or {})}
    p = subprocess.run(
        [sys.executable, "-m", "jjjardev_stack", "--workspace", str(ws), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=60,
        check=False,
    )
    if expect is not None and p.returncode != expect:
        raise AssertionError(
            f"{args}: rc={p.returncode} want={expect}\n{p.stdout}\n{p.stderr}"
        )
    return p


def jjson(ws: Path, *args: str, expect: int | None = 0) -> object:
    return json.loads(jds(ws, *args, "--json", expect=expect).stdout)


def init_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    jjson(ws, "init")
    return ws


def test_uninitialized_workspace_fails_without_creating_files(tmp_path: Path):
    empty = tmp_path / "empty"
    p = jds(empty, "memory", "list", "--json", expect=2)
    assert "jds init" in json.loads(p.stdout)["error"]
    assert not empty.exists() or not any(empty.iterdir())
    ws = init_ws(tmp_path / "w")
    (ws / "memory" / "temporary" / "vault.db").unlink()
    p = jds(ws, "check", "--json", expect=1)
    assert "missing vault file" in json.loads(p.stdout)["error"]
    (ws / "HANDOFF.json").unlink()
    # restore vault file so guard reaches check and reports missing handoff as defect
    VaultStore(load_config(ws)).close()
    p = jds(ws, "check", "--json", expect=1)
    assert any("missing HANDOFF.json" in d for d in json.loads(p.stdout)["defects"])


def test_security_guard_and_redaction_fixes():
    assert security.check_url_safety("http://100.100.100.200/latest/") is not None
    assert security.check_url_safety("http://100.64.0.1/") is not None
    assert security.check_url_safety("http://[::ffff:127.0.0.1]/") is not None
    with pytest.raises(UsageError):
        security.validate_http_url("http://example.com:99999/")
    with pytest.raises(UsageError):
        security.validate_http_url("http://[::1/")
    env = {"MY_TOKEN": "abc"}
    assert "abc" not in security.redact_text("leaked:abc", env=env)
    assert security.redact_text("leaked:abc", env=env) == "leaked:[REDACTED]"


def test_guarded_fetch_connects_to_pinned_ip_and_disables_redirect_escape(
    tmp_path: Path, monkeypatch
):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", "http://private.invalid/secret")
                self.end_headers()
                return
            body = b"PINNED-OK"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:

        def fake_resolve(url):
            if "private.invalid" in url:
                raise BlockedError("blocked address: 127.0.0.1")
            return ("pinned.test", port, "127.0.0.1", "http")

        monkeypatch.setattr(security, "_resolve_safe", fake_resolve)
        res = security.guarded_fetch(f"http://pinned.test:{port}/ok", timeout=5)
        assert res.status == 200 and res.body == b"PINNED-OK"
        with pytest.raises(BlockedError):
            security.guarded_fetch(f"http://pinned.test:{port}/start", timeout=5)
    finally:
        srv.shutdown()
        srv.server_close()


def test_backup_rejects_symlink_env_and_unsafe_restore(tmp_path: Path):
    ws = init_ws(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("OUTSIDE-SECRET", encoding="utf-8")
    (ws / "artifacts").mkdir(exist_ok=True)
    os.symlink(outside, ws / "artifacts" / "link.txt")
    (ws / "artifacts" / ".env").write_text("DB_PASSWORD=x", encoding="utf-8")
    valid = ws / "artifacts" / "note-wal"
    valid.write_text("legit wal-named artifact", encoding="utf-8")
    archive = tmp_path / "out.tar.gz"
    backup.export_workspace(load_config(ws), archive)
    with tarfile.open(archive, "r:gz") as tf:
        names = tf.getnames()
        assert "artifacts/link.txt" not in names
        assert "artifacts/.env" not in names
        assert "artifacts/note-wal" in names
    # crafted archive tries to write src file
    bad = tmp_path / "bad.tar.gz"
    data = b"planted"
    manifest = {
        "schema_version": 1,
        "files": {
            "src/jjjardev_stack/webapp.py": {
                "sha256": __import__("hashlib").sha256(data).hexdigest(),
                "bytes": len(data),
            }
        },
    }
    with tarfile.open(bad, "w:gz") as tf:
        ti = tarfile.TarInfo("src/jjjardev_stack/webapp.py")
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
        raw = json.dumps(manifest).encode()
        ti2 = tarfile.TarInfo("manifest.json")
        ti2.size = len(raw)
        tf.addfile(ti2, io.BytesIO(raw))
    dst = tmp_path / "dst"
    with pytest.raises(DomainError):
        backup.restore_workspace(load_config(dst), bad)
    assert not (dst / "src").exists()
    # populated state rejects
    ws2 = init_ws(tmp_path / "w2")
    (ws2 / "state" / "reports").mkdir(parents=True, exist_ok=True)
    (ws2 / "state" / "reports" / "rep_old.json").write_text("{}", encoding="utf-8")
    with pytest.raises(UsageError):
        backup.restore_workspace(load_config(ws2), archive)
    # env artifact rejected
    with pytest.raises(UsageError):
        artifacts.create_artifact(
            VaultStore(load_config(ws), create=False),
            type="txt",
            title="x",
            files=[(".env", "X=1")],
        )


def test_integrity_checks_and_stale_embeddings(tmp_path: Path):
    ws = init_ws(tmp_path)
    store = VaultStore(load_config(ws), create=False)
    try:
        row = {
            "id": new_id("st_"),
            "type": "short_term",
            "schema_version": 1,
            "headline": "Alpha memory",
            "abstract": "short",
            "body": "alpha body",
            "tags": [],
            "project": None,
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
            "body_hash": body_hash("alpha body"),
        }
        store.insert_memory("short_term", row, {"promoted_to": None})
        assert store.check_storage() == []
        store.conn.execute("UPDATE short_term.memories_fts SET headline='HACKED'")
        assert any("fts content mismatch" in d for d in store.check_storage())
        store.conn.execute("DELETE FROM short_term.memories_fts")
        store.insert_memory("short_term", row, {"promoted_to": None}) if False else None
        store.conn.execute(
            "INSERT INTO short_term.memories_fts(id,headline,abstract,body,tags) VALUES(?,?,?,?,?)",
            (row["id"], "Alpha memory", "short", "alpha body", ""),
        )
        store.conn.execute(
            "INSERT INTO short_term.embeddings(memory_id,model,dim,vector) VALUES(?,?,?,?)",
            ("st_01JQ8Z3K5N0A2B3C4D5E6F7G8A", "m", 3, b"123"),
        )
        assert any("embedding" in d for d in store.check_storage())
        store.conn.execute(
            "DELETE FROM short_term.embeddings WHERE memory_id=?",
            ("st_01JQ8Z3K5N0A2B3C4D5E6F7G8A",),
        )
        # stale embedding invalidation on update
        _, vec = __import__(
            "jjjardev_stack.retrieval", fromlist=["embed_text"]
        ).embed_text("alpha body")
        store.set_embedding("short_term", row["id"], "sparse", vec)
        store.update_memory("short_term", row["id"], {"body": "beta body"})
        assert store.get_embedding("short_term", row["id"]) is None
        # raw hash check
        rid = new_id("raw_")
        data = b"raw-payload-content"
        meta = store.store_raw_payload(rid, data)
        rawrow = {
            "id": rid,
            "type": "raw",
            "schema_version": 1,
            "headline": "R",
            "abstract": "A",
            "body": "raw-payload-content",
            "tags": [],
            "project": None,
            "importance": 0.5,
            "confidence": 0.5,
            "verification": "not_applicable",
            "status": "active",
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "expires_at": None,
            "retrieval_count": 0,
            "last_accessed_at": None,
            "pinned": 0,
            "body_hash": body_hash("raw-payload-content"),
        }
        trow = {
            "source_url": "https://example.com",
            "final_url": "https://example.com",
            "fetched_at": now_iso(),
            "http_status": 200,
            "media_type": "text/plain",
            "content_hash": meta["content_hash"],
            "size_bytes": len(data),
            "extraction_status": "extracted",
            "extractor": "x",
            "extracted_text": "raw-payload-content",
            "chunk_manifest": meta["chunk_manifest"],
        }
        store.insert_memory("raw", rawrow, trow)
        assert store.check_storage() == []
        store.conn.execute(
            "UPDATE raw.raw_captures SET content_hash='00' WHERE memory_id=?", (rid,)
        )
        assert any("whole-content hash mismatch" in d for d in store.check_storage())
    finally:
        store.close()


def test_graph_activation_relaxes_stronger_path_and_links_missing():
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="jds-graph-"))
    store = VaultStore(load_config(tmp))
    try:
        ids = []
        for i in range(3):
            mid = new_id("st_")
            row = {
                "id": mid,
                "type": "short_term",
                "schema_version": 1,
                "headline": "H",
                "abstract": "A",
                "body": "B",
                "tags": [],
                "project": None,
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
                "body_hash": body_hash("B"),
            }
            store.insert_memory("short_term", row, {"promoted_to": None})
            ids.append(mid)
        s, a, b = ids
        graph.add_edge(store, s, a, "mentions", 0.1)
        graph.add_edge(store, s, b, "mentions", 1.0)
        graph.add_edge(store, b, a, "mentions", 1.0)
        act = graph.activate(store, {s: 1.0}, max_hops=2, decay=0.5, max_nodes=10)
        assert act[a] == pytest.approx(0.25)
        with pytest.raises(DomainError):
            graph.links(store, "st_01JQ8Z3K5N0A2B3C4D5E6F7G8A")
    finally:
        store.close()


def test_web_security_fixes(tmp_path: Path):
    ws = init_ws(tmp_path)
    # create experiment artifact and html artifact
    script = tmp_path / "script.py"
    script.write_text("print('hello')\n", encoding="utf-8")
    exp = jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "experiment",
        "--title",
        "Exp",
        "--file",
        str(script),
        "--entry-command",
        "python3 files/script.py",
    )
    jjson(ws, "artifact", "run", exp["id"])
    html = tmp_path / "page.html"
    html.write_text("<html><body>Hello</body></html>", encoding="utf-8")
    art = jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "html",
        "--title",
        "Page",
        "--file",
        str(html),
    )
    # craft traversal manifest
    bad_id = "art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q"
    bad_dir = ws / "artifacts" / bad_id / "versions" / "1" / "files"
    bad_dir.mkdir(parents=True)
    manifest = {
        "schema_version": 1,
        "id": bad_id,
        "title": "Bad",
        "type": "txt",
        "renderer": "txt",
        "source_memory_ids": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "versions": [
            {
                "version": 1,
                "created_at": now_iso(),
                "verification_status": "not_applicable",
                "files": [
                    {
                        "path": "../../../../../../etc/hostname",
                        "sha256": "x",
                        "bytes": 1,
                        "media_type": "text/plain",
                    }
                ],
                "experiment": None,
            }
        ],
    }
    (ws / "artifacts" / bad_id / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    token = "abcdefghijklmnop+q"
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), webapp.make_handler(load_config(ws), token)
    )
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:

        def req(path, cookie=None, method="GET"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request(method, path, headers={"Cookie": cookie} if cookie else {})
            r = c.getresponse()
            b = r.read()
            h = {k.lower(): v for k, v in r.getheaders()}
            c.close()
            return r.status, h, b

        cookie = f"jds_web={token}"
        st, h, _ = req("/?token=" + "abcdefghijklmnop%2Bq")
        assert st == 302 and h["location"] == "/"
        assert req("/", cookie, method="POST")[0] == 405
        for method in ("PUT", "DELETE", "PATCH"):
            assert req("/", cookie, method=method)[0] == 405
            assert req("/", method=method)[0] == 401
        assert req("/", method="POST")[0] == 401
        assert req("/", method="HEAD")[0] == 401
        assert req("/?token=%C3%A9%C3%A9%C3%A9%C3%A9%C3%A9%C3%A9%C3%A9%C3%A9")[0] == 401
        # malicious manifest path must not be read/embedded
        st, h, b = req(f"/artifacts/{bad_id}", cookie)
        assert st == 200
        assert "etc/hostname" not in b.decode() or b"root:" not in b
        assert "text-preview" not in b.decode()
        # run logs and checksums visible
        st, h, b = req(f"/artifacts/{exp['id']}", cookie)
        assert st == 200
        page = b.decode()
        assert "checksums:" in page and "stdout log" in page and "hello" in page
        # direct file header sanitized with media params / filenames
        st, h, b = req(f"/artifacts/{art['id']}/file/1/page.html", cookie)
        assert h["content-disposition"] == 'attachment; filename="page.html"'
        assert h["content-security-policy"] == "sandbox"
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_handoff_schema_human_outputs_and_unsupported_ingest(
    tmp_path: Path, monkeypatch, capsys
):
    ws = init_ws(tmp_path)
    mem = jjson(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        "Body test",
        "--abstract",
        "A",
        "--body",
        "visible body text",
    )
    # human memory show --body
    out = jds(ws, "memory", "show", mem["id"], "--body").stdout
    assert "visible body text" in out
    # human resume --open renders body
    jjson(ws, "handoff", "set", "--task", "T", "--memory", f"{mem['id']}:why reason")
    out = jds(ws, "resume", "--open", "1").stdout
    assert "visible body text" in out and "why reason" in out
    assert "visible body text" not in jds(ws, "resume").stdout
    # handoff schema violation -> exit 2
    (ws / "HANDOFF.json").write_text(
        json.dumps({"schema_version": 1, "task": "t", "memories": [], "extra": 1}),
        encoding="utf-8",
    )
    p = jds(ws, "handoff", "validate", "--json", expect=2)
    assert json.loads(p.stdout)["exit_code"] == 2
    # restore valid empty handoff
    jjson(ws, "handoff", "set", "--task", "Recovered")
    # unsupported extraction snapshot still exits 0 on ingest
    html = b"irrelevant"
    monkeypatch.setattr(
        research,
        "guarded_fetch",
        lambda url, **kw: security.FetchResult(url, url, 200, {}, html, "image/png"),
    )
    monkeypatch.setattr(research, "check_url_safety", lambda url: None)
    code = cli.main(
        ["--workspace", str(ws), "ingest", "https://example.com/image.png", "--json"]
    )
    assert code == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert (
        report["candidates"][0]["status"] == "unsupported"
        and report["candidates"][0]["raw_id"]
    )
    # human log/discover render records/urls
    log_out = jds(ws, "log").stdout
    assert "memory.create" in log_out
    # invalid human entry command exits 2 JSON
    bad = tmp_path / "x.txt"
    bad.write_text("x", encoding="utf-8")
    p = jds(
        ws,
        "artifact",
        "create",
        "--type",
        "experiment",
        "--title",
        "Bad",
        "--file",
        str(bad),
        "--entry-command",
        "echo 'oops",
        "--json",
        expect=2,
    )
    assert json.loads(p.stdout)["exit_code"] == 2


def test_init_runtime_docs_are_self_contained(tmp_path: Path):
    ws = init_ws(tmp_path)
    assert (ws / "SKILL.md").is_file() and (ws / "AGENTS.md").is_file()
    assert (ws / "skill_reference" / "cli.md").is_file()
    runtime_agents = (ws / "AGENTS.md").read_text(encoding="utf-8")
    runtime_skill = (ws / "SKILL.md").read_text(encoding="utf-8")
    assert "spec/spec.md" not in runtime_agents and "HANDOFF.md" not in runtime_agents
    assert "jds resume" in runtime_agents
    assert "Automatic skill startup" in runtime_agents
    assert "Automatic startup on skill load" in runtime_skill
    assert not (ws / "spec").exists()
