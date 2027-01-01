"""Regression coverage for the fresh-user acceptance round (2027-01-01)."""

from __future__ import annotations

import base64
import http.client
import json
import os
import subprocess
import sys
import tarfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from jjjardev_stack import research, webapp
from jjjardev_stack.config import load_config
from jjjardev_stack.errors import DomainError, UsageError

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def jds(
    ws: Path,
    *args: str,
    expect: int = 0,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [sys.executable, "-m", "jjjardev_stack", "--workspace", str(ws), *args],
        capture_output=True,
        text=True,
        env=ENV,
        cwd=cwd or ROOT,
        timeout=60,
        check=False,
    )
    if proc.returncode != expect:
        raise AssertionError(
            f"jds {args} exit {proc.returncode} != {expect}\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
        )
    return proc


def jjson(ws: Path, *args: str, cwd: Path | None = None) -> object:
    return json.loads(jds(ws, *args, "--json", cwd=cwd).stdout)


def test_help_lists_global_flags_and_memory_add_options():
    cases = [
        ["--help"],
        ["ingest", "--help"],
        ["research", "--help"],
        ["memory", "add", "--help"],
    ]
    for args in cases:
        proc = subprocess.run(
            [sys.executable, "-m", "jjjardev_stack", *args],
            capture_output=True,
            text=True,
            env=ENV,
            cwd=ROOT,
            timeout=30,
            check=False,
        )
        assert proc.returncode == 0, (args, proc.stderr)
        for flag in ("--json", "--workspace", "--config"):
            assert flag in proc.stdout, (args, flag)
    memory_help = subprocess.run(
        [sys.executable, "-m", "jjjardev_stack", "memory", "add", "--help"],
        capture_output=True,
        text=True,
        env=ENV,
        cwd=ROOT,
        timeout=30,
        check=False,
    ).stdout
    assert "--task-id" in memory_help and "--pinned" in memory_help
    main_help = subprocess.run(
        [sys.executable, "-m", "jjjardev_stack", "--help"],
        capture_output=True,
        text=True,
        env=ENV,
        cwd=ROOT,
        timeout=30,
        check=False,
    ).stdout
    assert "hybrid memory search" in main_help
    assert "start the local read-only viewer" in main_help


def test_human_links_and_memory_cards_show_documented_fields(tmp_path: Path):
    ws = tmp_path / "ws"
    jjson(ws, "init")
    first = jjson(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        "Alpha decision",
        "--abstract",
        "Recorded alpha context.",
        "--body",
        "Body text for alpha.",
        "--tag",
        "alpha",
        "--project",
        "proj-a",
    )
    second = jjson(
        ws,
        "memory",
        "add",
        "temporary",
        "--headline",
        "Beta scratch",
        "--abstract",
        "Temporary beta note.",
        "--ttl-hours",
        "2",
    )
    edge = jjson(ws, "link", first["id"], "supports", second["id"], "--weight", "0.6")
    links_human = jds(ws, "links", first["id"]).stdout
    for token in (
        f"src_id: {first['id']}",
        f"dst_id: {second['id']}",
        "relation: supports",
        "weight: 0.6",
        "version: 1",
        "active: true",
    ):
        assert token in links_human
    assert edge["id"] in links_human

    listed = jds(ws, "memory", "list").stdout
    assert "tags: alpha" in listed
    assert "project: proj-a" in listed
    assert "links: 1" in listed
    assert f"expires_at: {second['expires_at']}" in listed
    assert "importance:" in listed and "confidence:" in listed

    shown = jds(ws, "memory", "show", first["id"]).stdout
    assert "tags: alpha" in shown and "project: proj-a" in shown and "links: 1" in shown
    body_shown = jds(ws, "memory", "show", first["id"], "--body").stdout
    assert "body: Body text for alpha." in body_shown

    searched = jds(ws, "search", "alpha").stdout
    assert "retrieval_mode:" in searched
    assert "verification: asserted" in searched
    assert "score:" in searched and "similarity:" in searched
    assert "tags: alpha" in searched and "project: proj-a" in searched


def test_human_artifact_and_handoff_outputs_are_informative(tmp_path: Path):
    ws = tmp_path / "ws"
    jjson(ws, "init")
    note = tmp_path / "note.md"
    note.write_text("# Note\n\nBody.\n", encoding="utf-8")
    mem = jjson(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        "Source note",
        "--abstract",
        "Source context for the artifact.",
    )
    artifact = jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "md",
        "--title",
        "Readable artifact",
        "--file",
        str(note),
        "--source",
        mem["id"],
    )
    shown = jds(ws, "artifact", "show", artifact["id"]).stdout
    for token in (
        f"id: {artifact['id']}",
        "title: Readable artifact",
        "type: md · renderer: md",
        "version: 1",
        "verification: unverified",
        f"sources: {mem['id']}",
        "note.md",
    ):
        assert token in shown
    listed = jds(ws, "artifact", "list").stdout
    assert artifact["id"] in listed and "v1" in listed and "unverified" in listed

    handoff = jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "Readable handoff",
        "--memory",
        f"{mem['id']}:Primary context",
        "--next-action",
        "Continue",
    )
    set_human = jds(ws, "handoff", "set", "--task", "Human task").stdout
    assert "task: Human task" in set_human and "updated_at:" in set_human
    validate_human = jds(ws, "handoff", "validate").stdout
    assert validate_human.startswith("valid: true")
    assert "task: Human task" in validate_human
    show_human = jds(ws, "handoff", "show").stdout
    assert "task: Human task" in show_human
    assert handoff["task"] == "Readable handoff"


def test_candidates_file_accepts_plain_text_urls_and_comments(tmp_path: Path):
    text_file = tmp_path / "candidates.txt"
    text_file.write_text(
        "# harness candidates\n\nhttps://example.com/a\nhttps://example.com/b\n",
        encoding="utf-8",
    )
    loaded = research._load_candidates_file(str(text_file))
    assert [item["url"] for item in loaded] == [
        "https://example.com/a",
        "https://example.com/b",
    ]
    bad = tmp_path / "bad.txt"
    bad.write_text("not-a-url\n", encoding="utf-8")
    with pytest.raises(UsageError):
        research._load_candidates_file(str(bad))
    empty = tmp_path / "empty.txt"
    empty.write_text("# only comments\n\n", encoding="utf-8")
    with pytest.raises(UsageError):
        research._load_candidates_file(str(empty))
    broken = tmp_path / "broken.json"
    broken.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(UsageError, match="not valid JSON"):
        research._load_candidates_file(str(broken))


def test_provider_chain_records_zero_result_provider_warnings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from jjjardev_stack.vaults import VaultStore

    cfg = load_config(tmp_path)
    store = VaultStore(cfg)
    try:
        monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)
        monkeypatch.setattr(research, "_search_duckduckgo", lambda st, query, limit: [])
        monkeypatch.setattr(
            research,
            "_search_bing",
            lambda st, query, limit: [
                {"url": "https://example.com/query", "title": "Query result"}
            ],
        )
        warnings: list[str] = []
        found, attempted, diagnostics = research._provider_chain(
            store, "query", 5, warnings
        )
        assert found and found[0]["provider"] == "bing"
        assert attempted == ["duckduckgo", "bing"]
        assert any("duckduckgo" in w and "no candidates" in w for w in warnings)
        assert any("duckduckgo" in d for d in diagnostics)
    finally:
        store.close()


def test_negative_log_tail_is_usage_error(tmp_path: Path):
    ws = tmp_path / "ws"
    jjson(ws, "init")
    result = jds(ws, "log", "--tail", "-1", "--json", expect=2)
    assert json.loads(result.stdout)["exit_code"] == 2


def test_bing_redirect_urls_are_decoded_to_destination():
    target = "https://example.org/report?x=1"
    encoded = base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    markup = (
        '<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?...&u=a1'
        + encoded
        + '&ntb=1">Report</a></h2></li>'
    )
    results = research._parse_bing_html(markup, 5)
    assert results == [{"url": target, "title": "Report"}]


def experiment_server_request(ws: Path, path: str) -> tuple[int, dict[str, str], bytes]:
    cfg = load_config(ws)
    token = "0123456789abcdef"
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.make_handler(cfg, token))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", path, headers={"Cookie": f"jds_web={token}"})
        resp = conn.getresponse()
        body = resp.read()
        headers = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        return resp.status, headers, body
    finally:
        srv.shutdown()
        srv.server_close()


def test_experiment_inputs_are_copied_and_documented_files_command_runs(
    tmp_path: Path,
):
    ws = tmp_path / "ws"
    jjson(ws, "init")
    inputs = tmp_path / "exp"
    inputs.mkdir()
    script = inputs / "compute.py"
    script.write_text(
        "import sys\n"
        "text = open(sys.argv[1], encoding='utf-8').read().strip()\n"
        "open(sys.argv[2], 'w', encoding='utf-8').write(text.upper() + '\\n')\n",
        encoding="utf-8",
    )
    (inputs / "data.txt").write_text("hello input\n", encoding="utf-8")
    created = jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "experiment",
        "--title",
        "Input copy experiment",
        "--file",
        "compute.py",
        "--input",
        "data.txt",
        "--entry-command",
        "python3 files/compute.py files/data.txt summary.txt",
        "--output",
        "summary.txt",
        cwd=inputs,
    )
    version = created["versions"][0]  # type: ignore[index]
    paths = {item["path"] for item in version["files"]}
    assert {"compute.py", "data.txt"} <= paths
    assert version["experiment"]["inputs"] == ["data.txt"]
    assert "data.txt" in version["experiment"]["initial_checksums"]
    run = jjson(ws, "artifact", "run", created["id"])  # type: ignore[index]
    assert run["status"] == "ok" and run["exit_code"] == 0
    assert run["output_checksums"]["summary.txt"]["sha256"]
    opened = jjson(
        ws,
        "artifact",
        "open",
        created["id"],
        "--file",
        "data.txt",  # type: ignore[index]
    )
    assert opened["content"] == "hello input\n"
    human_run = jds(ws, "artifact", "run", created["id"]).stdout  # type: ignore[index]
    assert "status: ok" in human_run and "output_checksums:" in human_run
    human_show = jds(ws, "artifact", "show", created["id"]).stdout  # type: ignore[index]
    assert "files (2):" in human_show

    detail_status, _headers, body = experiment_server_request(
        ws,
        f"/artifacts/{created['id']}",  # type: ignore[index]
    )
    assert detail_status == 200
    html = body.decode()
    assert "checksum-line" in html
    assert "summary.txt=" in html
    _, headers_static, css = experiment_server_request(ws, "/static/style.css")
    assert headers_static["content-type"].startswith("text/css")
    assert ".run-list li > div" in css.decode()

    env_file = inputs / ".env"
    env_file.write_text("SECRET=1\n", encoding="utf-8")
    result = jds(
        ws,
        "artifact",
        "create",
        "--type",
        "experiment",
        "--title",
        "Secret input",
        "--file",
        "compute.py",
        "--input",
        ".env",
        "--entry-command",
        "python3 files/compute.py files/data.txt summary.txt",
        "--json",
        cwd=inputs,
        expect=2,
    )
    assert "input" in json.loads(result.stdout)["error"].lower()


def test_export_errors_are_clean_and_restore_accepts_directory_entries(
    tmp_path: Path,
):
    ws = tmp_path / "ws"
    jjson(ws, "init")
    out_dir = tmp_path / "outdir"
    out_dir.mkdir()
    result = jds(ws, "export", "--out", str(out_dir), "--json", expect=2)
    payload = json.loads(result.stdout)
    assert payload["exit_code"] == 2
    assert "directory" in payload["error"].lower()
    assert "Traceback" not in result.stderr

    archive = tmp_path / "export.tar.gz"
    exported = jjson(ws, "export", "--out", str(archive))
    repacked = tmp_path / "repacked.tar.gz"
    with tarfile.open(archive, "r:gz") as src, tarfile.open(repacked, "w:gz") as dst:
        for member in src.getmembers():
            data = src.extractfile(member) if member.isfile() else None
            dst.addfile(member, data)
        directory = tarfile.TarInfo("memory/")
        directory.type = tarfile.DIRTYPE
        dst.addfile(directory)
    restored = tmp_path / "restored"
    outcome = jjson(restored, "restore", str(repacked))
    assert outcome["restored_files"] == exported["files"]
    assert jjson(restored, "check")["ok"] is True


def test_body_and_body_file_are_mutually_exclusive(tmp_path: Path):
    ws = tmp_path / "ws"
    jjson(ws, "init")
    body_file = tmp_path / "body.txt"
    body_file.write_text("from file", encoding="utf-8")
    result = jds(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        "Body conflict",
        "--abstract",
        "Both body flags supplied.",
        "--body",
        "inline",
        "--body-file",
        str(body_file),
        "--json",
        expect=2,
    )
    assert json.loads(result.stdout)["exit_code"] == 2


def test_markdown_renderer_handles_lists_links_code_and_escaping():
    source = (
        "# Heading\n\n"
        "- one\n"
        "- two\n\n"
        "1. first\n"
        "2. second\n\n"
        "[Example](https://example.com) and `inline` and **bold**\n\n"
        "[bad](javascript:alert(1))\n"
        "<script>alert(1)</script>\n"
    )
    rendered = webapp._render_markdown(source)
    assert "<ul>" in rendered and "<li>one</li>" in rendered
    assert "<ol>" in rendered and "<li>first</li>" in rendered
    assert "<a href='https://example.com'" in rendered
    assert "<code>inline</code>" in rendered and "<strong>bold</strong>" in rendered
    assert "javascript:alert" not in rendered or "<a" not in rendered
    assert "<script>" not in rendered and "&lt;script&gt;" in rendered
    assert "<p>bad</p>" in rendered and "bad)." not in rendered


def test_provider_chain_skips_irrelevant_search_noise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from jjjardev_stack.vaults import VaultStore

    cfg = load_config(tmp_path)
    store = VaultStore(cfg)
    try:
        monkeypatch.setattr(research, "get_plugin", lambda kind, name: None)
        monkeypatch.setattr(research, "_search_duckduckgo", lambda st, query, limit: [])
        monkeypatch.setattr(
            research,
            "_search_bing",
            lambda st, query, limit: [
                {
                    "url": "https://events.example/philippines",
                    "title": "Events in Pampanga",
                }
            ],
        )
        with pytest.raises(DomainError, match="irrelevant"):
            research.discover_query(store, "rust borrow checker", limit=3)
    finally:
        store.close()


def test_missing_explicit_config_path_is_usage_error(tmp_path: Path):
    ws = tmp_path / "ws"
    jjson(ws, "init")
    missing = tmp_path / "missing.toml"
    result = jds(
        ws,
        "--config",
        str(missing),
        "check",
        "--json",
        expect=2,
    )
    payload = json.loads(result.stdout)
    assert payload["exit_code"] == 2
    assert "config file not found" in payload["error"]
