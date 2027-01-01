"""Black-box CLI acceptance coverage across the frozen contract."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from jjjardev_stack import research
from jjjardev_stack.config import load_config
from jjjardev_stack.security import FetchResult
from jjjardev_stack.vaults import VaultStore

ROOT = Path(__file__).resolve().parents[1]
BASE_ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def jds(
    workspace: Path, *args: str, expect: int | None = 0, env_extra: dict | None = None
) -> subprocess.CompletedProcess:
    env = {**BASE_ENV, **(env_extra or {})}
    proc = subprocess.run(
        [sys.executable, "-m", "jjjardev_stack", "--workspace", str(workspace), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=60,
        check=False,
    )
    if expect is not None and proc.returncode != expect:
        raise AssertionError(
            f"jds {args} exit {proc.returncode} != {expect}\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
        )
    return proc


def jjson(workspace: Path, *args: str, expect: int | None = 0) -> object:
    proc = jds(workspace, *args, "--json", expect=expect)
    return json.loads(proc.stdout)


def init_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    result = jjson(ws, "init")
    assert result["initialized"] is True
    return ws


def make_short(
    ws: Path,
    headline: str = "Alpha memory",
    body: str = "alpha beta gamma",
    **extra: str,
) -> dict:
    args = [
        "memory",
        "add",
        "short_term",
        "--headline",
        headline,
        "--abstract",
        "A short test memory",
        "--body",
        body,
    ]
    for k, v in extra.items():
        args.extend([f"--{k.replace('_', '-')}", v])
    return jjson(ws, *args)


def seed_raw(
    ws: Path,
    monkeypatch: pytest.MonkeyPatch,
    url: str = "https://example.com/water",
    text: str = "Water boils at 100 degrees Celsius.",
) -> tuple[str, dict]:
    html = f"<html><head><title>Water facts</title></head><body><h1>Boiling</h1><p>{text}</p></body></html>"

    def fake_fetch(u: str, **kwargs: object) -> FetchResult:
        return FetchResult(
            u, u, 200, {"content-type": "text/html"}, html.encode("utf-8"), "text/html"
        )

    monkeypatch.setattr(research, "guarded_fetch", fake_fetch)
    monkeypatch.setattr(research, "check_url_safety", lambda u: None)
    cfg = load_config(ws)
    store = VaultStore(cfg)
    try:
        report = research.ingest_urls(store, [url])
    finally:
        store.close()
    raw_id = report["candidates"][0]["raw_id"]
    assert raw_id and report["candidates"][0]["status"] == "ingested"
    return raw_id, report


def test_init_check_export_restore(tmp_path: Path):
    ws = init_ws(tmp_path)
    for vault in ("raw", "distilled", "short_term", "long_term", "temporary"):
        assert (ws / "memory" / vault / "vault.db").is_file()
    assert (ws / "memory" / "graph.db").is_file()
    assert (ws / "state" / "audit.jsonl").is_file()
    assert jjson(ws, "check") == {"defects": [], "ok": True}
    before = {
        p.relative_to(ws).as_posix(): p.read_bytes()
        for p in ws.rglob("*")
        if p.is_file() and not p.name.endswith(("-wal", "-shm"))
    }
    jjson(ws, "init")
    after = {
        p.relative_to(ws).as_posix(): p.read_bytes()
        for p in ws.rglob("*")
        if p.is_file() and not p.name.endswith(("-wal", "-shm"))
    }
    assert before == after
    mem = make_short(ws)
    temp = jjson(
        ws,
        "memory",
        "add",
        "temporary",
        "--headline",
        "Scratch",
        "--abstract",
        "Temporary note",
        "--ttl-hours",
        "1",
    )
    archive = tmp_path / "backup.tar.gz"
    exported = jjson(ws, "export", "--out", str(archive))
    assert exported["files"] >= 7 and archive.is_file()
    restored_ws = tmp_path / "restored"
    restored = jjson(restored_ws, "restore", str(archive))
    assert restored["restored_files"] == exported["files"]
    ids = {m["id"] for m in jjson(restored_ws, "memory", "list")}
    assert mem["id"] in ids and temp["id"] in ids
    handoff_before = (restored_ws / "HANDOFF.json").read_bytes()
    jds(restored_ws, "restore", str(archive), "--json", expect=2)
    assert (restored_ws / "HANDOFF.json").read_bytes() == handoff_before


def test_cli_errors_and_card_limits(tmp_path: Path):
    ws = init_ws(tmp_path)
    proc = jds(ws, "nonsense", "--json", expect=2)
    assert json.loads(proc.stdout)["exit_code"] == 2
    bad = " ".join(["word"] * 13)
    proc = jds(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        bad,
        "--abstract",
        "ok",
        "--json",
        expect=2,
    )
    assert json.loads(proc.stdout)["exit_code"] == 2
    assert jjson(ws, "memory", "list") == []
    long_abs = " ".join(["word"] * 41)
    jds(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        "ok",
        "--abstract",
        long_abs,
        "--json",
        expect=2,
    )
    long_chars = "x" * 97
    jds(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        long_chars,
        "--abstract",
        "ok",
        "--json",
        expect=2,
    )


def test_cli_memory_lifecycle_search_and_handoff(tmp_path: Path):
    ws = init_ws(tmp_path)
    mem = make_short(ws, "Alpha memory", "alpha beta gamma", importance="0.8")
    assert mem["id"].startswith("st_") and mem["importance"] == 0.8
    shown = jjson(ws, "memory", "show", mem["id"])
    assert "body" not in shown
    full = jjson(ws, "memory", "show", mem["id"], "--body")
    assert full["body"] == "alpha beta gamma"
    listed = jjson(ws, "memory", "list")
    assert listed and "body" not in listed[0]
    res = jjson(ws, "search", "alpha")
    assert res["retrieval_mode"] in {"hybrid-sparse", "hybrid-dense"}
    assert res["results"] and "body" not in res["results"][0]
    cons = jjson(ws, "consolidate")
    assert cons["promoted"] and cons["promoted"][0]["id"] == mem["id"]
    long_id = cons["promoted"][0]["promoted_to"]
    long_rec = jjson(ws, "memory", "show", long_id)
    assert (
        long_rec["kind"] == "personal_memory" and long_rec["verification"] == "asserted"
    )
    ho = jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "Resume task",
        "--memory",
        f"{long_id}:Primary context",
        "--next-action",
        "Continue",
    )
    assert ho["memories"][0]["id"] == long_id
    assert jjson(ws, "handoff", "validate")["valid"] is True
    cards = jjson(ws, "resume")
    assert cards["cards"] and "body" not in cards["cards"][0] and cards["opened"] == []
    opened = jjson(ws, "resume", "--open", "1")
    assert (
        len(opened["opened"]) == 1 and opened["opened"][0]["body"] == "alpha beta gamma"
    )
    jds(ws, "resume", "--open", "4", "--json", expect=2)
    jds(
        ws,
        "handoff",
        "set",
        "--task",
        "Too many",
        *[x for i in range(6) for x in ("--memory", f"{long_id}:r{i}")],
        "--json",
        expect=2,
    )
    jds(
        ws, "memory", "delete", long_id, "--json", expect=2
    )  # missing --yes is usage error
    jds(ws, "memory", "delete", long_id, "--yes")
    jds(ws, "handoff", "validate", "--json", expect=1)
    jjson(ws, "handoff", "set", "--task", "Recovered task")
    log = jjson(ws, "log")
    assert any(r["action"] == "memory.delete" for r in log["records"])
    # graph link/unlink and checks
    s2 = make_short(ws, "Beta memory", "beta gamma")
    lk = jjson(ws, "link", s2["id"], "mentions", mem["id"], "--weight", "0.7")
    assert lk["version"] == 1
    assert jjson(ws, "links", s2["id"])[0]["id"] == lk["id"]
    jds(ws, "unlink", lk["id"])
    assert jjson(ws, "links", s2["id"]) == []
    assert jjson(ws, "check")["ok"] is True


def test_temporary_expiry_cleanup_and_update(tmp_path: Path):
    ws = init_ws(tmp_path)
    temp = jjson(
        ws,
        "memory",
        "add",
        "temporary",
        "--headline",
        "Scratch",
        "--abstract",
        "Temporary note",
        "--ttl-hours",
        "1",
    )
    assert temp["expires_at"]
    cfg = load_config(ws)
    store = VaultStore(cfg)
    try:
        store.conn.execute(
            "UPDATE temporary.memories SET expires_at='2000-01-01T00:00:00Z' WHERE id=?",
            (temp["id"],),
        )
    finally:
        store.close()
    assert jjson(ws, "search", "Scratch")["results"] == []
    cleaned = jjson(ws, "cleanup")
    assert len(cleaned["deleted"]) == 1 and cleaned["count"] == 1
    jds(ws, "memory", "show", temp["id"], "--json", expect=1)
    s = make_short(ws, "Updatable")
    upd = jjson(ws, "memory", "update", s["id"], "--importance", "0.9", "--pinned")
    assert upd["importance"] == 0.9
    jds(ws, "memory", "update", "lt_missing", "--importance", "0.9", "--json", expect=1)


def test_claim_research_audit_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ws = init_ws(tmp_path)
    raw_id, report = seed_raw(ws, monkeypatch)
    assert (ws / "state" / "reports" / f"{report['report_id']}.json").is_file()
    raw_shown = jjson(ws, "memory", "show", raw_id)
    for field in (
        "content_hash",
        "size_bytes",
        "chunk_manifest",
        "fetched_at",
        "extractor",
        "http_status",
        "source_url",
    ):
        assert field in raw_shown
    quote = "Water boils at 100 degrees Celsius."
    url = "https://example.com/water"
    ok = jjson(ws, "verify", "--raw", raw_id, "--url", url, "--quote", quote)
    assert ok["verified"] is True
    jds(
        ws,
        "verify",
        "--raw",
        raw_id,
        "--url",
        url,
        "--quote",
        "No such quote",
        "--json",
        expect=1,
    )
    claim = jjson(
        ws,
        "claim",
        "add",
        "--raw",
        raw_id,
        "--url",
        url,
        "--quote",
        quote,
        "--claim",
        "Water boils at 100 C",
    )
    assert claim["verification"] == "verified" and claim["id"].startswith("dist_")
    assert "body" not in claim and "body_hash" not in claim
    assert claim["raw_id"] == raw_id and claim["quote"]
    bad = jjson(
        ws,
        "claim",
        "add",
        "--raw",
        raw_id,
        "--url",
        url,
        "--quote",
        "Wrong words here",
        "--claim",
        "Wrong claim",
    )
    assert bad["verification"] == "unverified"
    jds(
        ws,
        "memory",
        "add",
        "long_term",
        "--headline",
        "Boiling point",
        "--abstract",
        "Water boils at 100 C",
        "--body",
        "Water boils at 100 C",
        "--from-claim",
        bad["id"],
        "--json",
        expect=1,
    )
    lt = jjson(
        ws,
        "memory",
        "add",
        "long_term",
        "--headline",
        "Boiling point",
        "--abstract",
        "Water boils at 100 C",
        "--body",
        "Water boils at 100 C",
        "--from-claim",
        claim["id"],
    )
    assert lt["id"].startswith("lt_")
    assert jjson(ws, "memory", "show", lt["id"])["kind"] == "research_fact"
    initial_audit = jjson(ws, "audit", expect=1)
    assert any(
        row["id"] == bad["id"] and row["verification"] == "unverified"
        for row in initial_audit["rows"]
    )
    # blocked URL is recorded without fetching
    blocked = jds(ws, "ingest", "http://127.0.0.1/", "--json", expect=1)
    blocked_report = json.loads(blocked.stdout)
    assert blocked_report["candidates"][0]["status"] == "blocked"
    jds(ws, "ingest", "file:///tmp/a.txt", "--json", expect=2)
    # candidate file produces one report entry per candidate, even blocked
    cand_file = tmp_path / "candidates.json"
    cand_file.write_text(
        json.dumps(["http://127.0.0.1/", "http://169.254.169.254/"]), encoding="utf-8"
    )
    proc = jds(
        ws, "research", "blocked", "--candidates", str(cand_file), "--json", expect=0
    )
    rep = json.loads(proc.stdout)
    assert len(rep["candidates"]) == 2 and all(
        c["status"] == "blocked" for c in rep["candidates"]
    )
    # zero candidates exits 1 with a report
    cfg_file = ws / "jds.toml"
    import re

    text = cfg_file.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^providers = \[.*\]$", "providers = []", text)
    cfg_file.write_text(text, encoding="utf-8")
    proc = jds(ws, "research", "nothing", "--json", expect=1)
    empty_report = json.loads(proc.stdout)
    assert empty_report["candidates"] == []
    # audit failure transitions
    jjson(ws, "memory", "delete", raw_id, "--yes")
    audit_proc = jds(ws, "audit", "--json", expect=1)
    audit_result = json.loads(audit_proc.stdout)
    assert audit_result["ok"] is False
    assert any(
        row["id"] == claim["id"] and row["verification"] == "failed"
        for row in audit_result["rows"]
    )
    assert jjson(ws, "check")["ok"] is True


def test_artifact_cli_versions_experiment_and_redaction(tmp_path: Path):
    ws = init_ws(tmp_path)
    text_file = tmp_path / "note.txt"
    text_file.write_text("hello artifact", encoding="utf-8")
    html_file = tmp_path / "page.html"
    html_file.write_text("<html><body><h1>Hello</h1></body></html>", encoding="utf-8")
    arts = {}
    for typ, fp in (
        ("md", text_file),
        ("txt", text_file),
        ("html", html_file),
        ("json", text_file),
        ("csv", text_file),
        ("svg", html_file),
    ):
        arts[typ] = jjson(
            ws,
            "artifact",
            "create",
            "--type",
            typ,
            "--title",
            f"Art {typ}",
            "--file",
            str(fp),
        )
        assert arts[typ]["type"] == typ
    aid = arts["txt"]["id"]
    assert jjson(ws, "artifact", "show", aid)["id"] == aid
    assert all("body" not in item for item in jjson(ws, "artifact", "list"))
    raw = jds(ws, "artifact", "open", aid, "--file", "note.txt")
    assert raw.stdout.encode("utf-8") == b"hello artifact"
    env_open = jjson(ws, "artifact", "open", aid, "--file", "note.txt")
    assert env_open["encoding"] == "utf-8" and env_open["content"] == "hello artifact"
    v2 = jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "txt",
        "--title",
        "Art txt v2",
        "--file",
        str(text_file),
        "--version-of",
        aid,
    )
    assert len(v2["versions"]) == 2
    old = jjson(ws, "artifact", "open", aid, "--file", "note.txt", "--version", "1")
    assert old["version"] == 1
    # experiment plus secret redaction
    script = tmp_path / "run.py"
    script.write_text(
        "import os\nprint('TOKEN=' + os.environ.get('MY_SECRET_TOKEN',''))\nopen('out.txt','w').write('done')\n",
        encoding="utf-8",
    )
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
        "python3 files/run.py",
        "--output",
        "out.txt",
    )
    exp_id = exp["id"]
    env = {"MY_SECRET_TOKEN": "topsecretvalue"}
    proc = jds(ws, "artifact", "run", exp_id, "--json", env_extra=env, expect=0)
    run = json.loads(proc.stdout)
    assert run["status"] == "ok" and run["exit_code"] == 0
    manifest = jjson(ws, "artifact", "show", exp_id)
    assert manifest["versions"][0]["experiment"]["runs"]
    run_dir = ws / "artifacts" / exp_id / "versions" / "1" / "runs" / run["run_id"]
    assert "topsecretvalue" not in (run_dir / "stdout.log").read_text(encoding="utf-8")
    assert run["output_checksums"]["out.txt"]["sha256"]
    # unknown type generic
    unk = jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "custom",
        "--title",
        "Custom",
        "--file",
        str(text_file),
    )
    assert unk["renderer"] == "generic"
    assert jjson(ws, "check")["ok"] is True


def test_static_harness_and_tam_hash(tmp_path: Path):
    root = ROOT
    assert len(list(root.glob("SKILL.md"))) == 1
    assert len(list(root.glob("AGENTS.md"))) == 1
    skill = (root / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---\n") and "name: jjjardev-stack" in skill
    agents = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert "SKILL.md" in agents and "read `SKILL.md` first" in agents
    refs = root / "skill_reference"
    assert all(
        (refs / name).is_file()
        for name in (
            "cli.md",
            "memory-model.md",
            "research.md",
            "artifacts.md",
            "handoff.md",
            "tam-integration.md",
            "security.md",
            "plugins.md",
            "examples.md",
        )
    )
    ws = init_ws(tmp_path)
    from jjjardev_stack.tam_bridge import tree_hash

    fake_tam = tmp_path / "tam-fixture"
    fake_tam.mkdir()
    (fake_tam / "SKILL.md").write_text("tam fixture\n", encoding="utf-8")
    before = tree_hash(fake_tam)
    make_short(ws, "TAM boundary memory", "no-touch body")
    jjson(ws, "check")
    assert tree_hash(fake_tam) == before
    real_tam = Path("/home/jjjarder/.agents/skills/the-artifact-method")
    if real_tam.exists():
        real_before = tree_hash(real_tam)
        jjson(ws, "handoff", "set", "--task", "Boundary check")
        assert tree_hash(real_tam) == real_before


def test_memory_add_does_not_open_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    ws = init_ws(tmp_path)
    from jjjardev_stack import cli

    def blocked(*a: object, **k: object) -> None:
        raise AssertionError("network socket opened")

    monkeypatch.setattr(socket, "socket", blocked)
    code = cli.main(
        [
            "--workspace",
            str(ws),
            "memory",
            "add",
            "short_term",
            "--headline",
            "Local only",
            "--abstract",
            "No socket opened",
            "--body",
            "local",
            "--json",
        ]
    )
    assert code == 0


def test_check_detects_corrupt_chunk_and_dangling_active_edge(tmp_path: Path):
    ws = init_ws(tmp_path)
    assert jjson(ws, "check")["ok"] is True
    from jjjardev_stack.ids import new_id

    cfg = load_config(ws)
    store = VaultStore(cfg)
    try:
        raw_id = new_id("raw_")
        store.store_raw_payload(raw_id, b"corrupt me please " * 5000)
        store.conn.execute(
            "UPDATE raw.chunks SET data=X'00' WHERE digest=(SELECT digest FROM raw.chunks LIMIT 1)"
        )
    finally:
        store.close()
    assert jds(ws, "check", "--json", expect=1).returncode == 1
    ws2 = init_ws(tmp_path / "second")
    store = VaultStore(load_config(ws2))
    try:
        store.conn.execute(
            "INSERT INTO graph.edges(id,src_id,dst_id,relation,weight,version,active,evidence_id,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                new_id("edge_"),
                "lt_01JQ8Z3K5N0A2B3C4D5E6F7G8A",
                "lt_01JQ8Z3K5N0A2B3C4D5E6F7G8B",
                "mentions",
                0.5,
                1,
                1,
                None,
                "2027-01-01T00:00:00Z",
                "2027-01-01T00:00:00Z",
            ),
        )
    finally:
        store.close()
    proc = jds(ws2, "check", "--json", expect=1)
    assert any("missing endpoint" in d for d in json.loads(proc.stdout)["defects"])


def test_worst_case_resume_fixture_within_budget(tmp_path: Path):
    fixture = json.loads(
        (ROOT / "tests" / "fixtures" / "handoff" / "worst_case.json").read_text(
            encoding="utf-8"
        )
    )
    ws = tmp_path / "ws"
    ws.mkdir()
    cfg = load_config(ws)
    store = VaultStore(cfg)
    try:
        for mem in fixture["memories"]:
            row = {
                **mem,
                "schema_version": 1,
                "created_at": "2027-01-01T00:00:00Z",
                "updated_at": "2027-01-01T00:00:00Z",
                "expires_at": None,
                "retrieval_count": 0,
                "last_accessed_at": None,
                "pinned": 0,
            }
            row.pop("kind")
            row["body_hash"] = (
                __import__("hashlib")
                .blake2b(mem["body"].encode(), digest_size=32)
                .hexdigest()
            )
            store.insert_memory(
                "long_term", row, {"kind": "personal_memory", "supersedes_id": None}
            )
    finally:
        store.close()
    (ws / "HANDOFF.json").write_text(
        json.dumps(fixture["handoff"], ensure_ascii=False), encoding="utf-8"
    )
    human = jds(ws, "resume")
    as_json = jds(ws, "resume", "--json")
    assert len(human.stdout) <= 6000
    assert len(as_json.stdout) <= 6000
    data = json.loads(as_json.stdout)
    assert len(data["cards"]) == 5 and len(data["handoff"]["memories"]) == 5


def test_artifact_body_not_indexed_in_memory_fts(tmp_path: Path):
    ws = init_ws(tmp_path)
    body = "<html><body>ZzzArtifactOnlyWord never becomes memory</body></html>"
    fp = tmp_path / "unique.html"
    fp.write_text(body, encoding="utf-8")
    aid = jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "html",
        "--title",
        "Unique",
        "--file",
        str(fp),
    )["id"]
    assert aid.startswith("art_")
    assert jjson(ws, "search", "ZzzArtifactOnlyWord")["results"] == []
    assert (
        json.loads(jds(ws, "search", "ZzzArtifactOnlyWord", "--json").stdout)["results"]
        == []
    )
