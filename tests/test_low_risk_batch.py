"""Tests for the quick low-risk batch: status, docs refresh, scans, CAS helpers, serve status."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

from jjjardev_stack import research
from jjjardev_stack.config import load_config
from jjjardev_stack.security import FetchResult
from jjjardev_stack.vaults import VaultStore

ROOT = Path(__file__).resolve().parents[1]
BASE_ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def jds(
    ws: Path,
    *args: str,
    expect: int = 0,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    env = {**BASE_ENV, **(env_extra or {})}
    proc = subprocess.run(
        [sys.executable, "-m", "jjjardev_stack", "--workspace", str(ws), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=60,
        check=False,
    )
    if proc.returncode != expect:
        raise AssertionError(
            f"jds {args} exit {proc.returncode} != {expect}\n"
            f"STDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
        )
    return proc


def jjson(ws: Path, *args: str, env_extra: dict[str, str] | None = None) -> object:
    return json.loads(jds(ws, *args, "--json", env_extra=env_extra).stdout)


def init_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    jjson(ws, "init")
    return ws


def add_short(ws: Path, headline: str, body: str = "body") -> dict:
    return jjson(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        headline,
        "--abstract",
        f"Abstract for {headline}",
        "--body",
        body,
    )


def test_resume_recent_activity_warning_respects_identity(tmp_path: Path):
    ws = init_ws(tmp_path)
    card = add_short(ws, "Activity card")
    jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "Activity task",
        "--memory",
        f"{card['id']}:reason",
    )
    jds(
        ws,
        "memory",
        "confirm",
        card["id"],
        "--json",
        env_extra={"JDS_AGENT": "harness-a", "JDS_SESSION": "s1"},
    )
    other = jds(
        ws,
        "resume",
        "--json",
        env_extra={"JDS_AGENT": "harness-b", "JDS_SESSION": "s2"},
    )
    assert "recent activity by harness=harness-a session=s1" in other.stderr
    same = jds(
        ws,
        "resume",
        "--json",
        env_extra={"JDS_AGENT": "harness-a", "JDS_SESSION": "s1"},
    )
    assert "recent activity" not in same.stderr


def test_docs_drift_warning_and_refresh_docs(tmp_path: Path):
    ws = init_ws(tmp_path)
    (ws / "SKILL.md").write_text("stale skill\n", encoding="utf-8")
    (ws / "AGENTS.md").unlink()
    before_handoff = (ws / "HANDOFF.json").read_bytes()
    before_vault = (ws / "memory/short_term/vault.db").read_bytes()
    checked = jds(ws, "check", "--json")
    assert "warning: workspace SKILL.md differs" in checked.stderr
    assert "warning: workspace docs missing AGENTS.md" in checked.stderr
    refreshed = jjson(ws, "init", "--refresh-docs")
    assert refreshed["initialized"] is True
    assert "docs_refreshed" in refreshed
    runtime = ROOT / "src/jjjardev_stack/runtime_docs"
    assert (ws / "SKILL.md").read_bytes() == (runtime / "skill_doc.md").read_bytes()
    assert (ws / "AGENTS.md").read_bytes() == (runtime / "agents_doc.md").read_bytes()
    assert (ws / "HANDOFF.json").read_bytes() == before_handoff
    assert (ws / "memory/short_term/vault.db").read_bytes() == before_vault
    clean = jds(ws, "check", "--json")
    assert "warning:" not in clean.stderr


def test_check_warns_on_unredacted_secrets_without_failing(tmp_path: Path):
    ws = init_ws(tmp_path)
    card = add_short(
        ws,
        "Secret scan card",
        "github token ghp_abcdefghijklmnopqrstuvwxyz0123456789 in body",
    )
    artifact_file = tmp_path / "note.txt"
    artifact_file.write_text("JDS_WEB_TOKEN=supersecretvalue123\n", encoding="utf-8")
    jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "txt",
        "--title",
        "Secret note",
        "--file",
        str(artifact_file),
    )
    proc = jds(ws, "check", "--json")
    assert json.loads(proc.stdout) == {"defects": [], "ok": True}
    assert f"possible secret in memory {card['id']}" in proc.stderr
    assert "possible secret in artifact" in proc.stderr


def test_status_is_read_only_and_reports_orientation(tmp_path: Path):
    ws = init_ws(tmp_path)
    card = add_short(ws, "Status card")
    jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "Status task",
        "--memory",
        f"{card['id']}:reason",
    )
    audit_before = (ws / "state/audit.jsonl").read_bytes()
    status = jjson(ws, "status")
    assert status["workspace"] == str(ws)
    assert status["version"]
    assert status["handoff"]["task"] == "Status task"
    assert status["docs"]["drift"] == []
    assert status["recent_activity"]
    assert status["viewer"]["running"] is False
    assert (ws / "state/audit.jsonl").read_bytes() == audit_before
    human = jds(ws, "status").stdout
    assert "workspace:" in human and "handoff_task: Status task" in human


def test_duplicate_claim_advisory_and_force(tmp_path: Path, monkeypatch):
    ws = init_ws(tmp_path)
    monkeypatch.setattr(research, "check_url_safety", lambda _url: None)
    url = "https://93.184.216.34/dup"
    html = b"<html><body><p>Duplicate quote sentence here.</p></body></html>"

    def fake_fetch(target: str, **_kwargs) -> FetchResult:
        return FetchResult(target, target, 200, {}, html, "text/html")

    monkeypatch.setattr(research, "guarded_fetch", fake_fetch)
    store = VaultStore(load_config(ws))
    try:
        report = research.ingest_urls(store, [url])
        raw_id = report["candidates"][0]["raw_id"]
    finally:
        store.close()
    args = [
        "claim",
        "add",
        "--raw",
        raw_id,
        "--url",
        url,
        "--quote",
        "Duplicate quote sentence here.",
        "--claim",
        "Atomic duplicate claim.",
    ]
    first = jjson(ws, *args)
    second_proc = jds(ws, *args, "--json")
    assert second_proc.returncode == 0
    second = json.loads(second_proc.stdout)
    assert second["id"] == first["id"]
    assert "duplicate claim already exists" in second_proc.stderr
    assert len(jjson(ws, "memory", "list", "--type", "distilled")) == 1
    forced = jjson(ws, *args, "--force")
    assert forced["id"] != first["id"]
    assert len(jjson(ws, "memory", "list", "--type", "distilled")) == 2


def test_serve_status_runtime_file_and_lifecycle(tmp_path: Path):
    ws = init_ws(tmp_path)
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    env = {
        **BASE_ENV,
        "JDS_WEB_TOKEN": "0123456789abcdef",
        "XDG_RUNTIME_DIR": str(runtime_dir),
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "jjjardev_stack",
            "--workspace",
            str(ws),
            "serve",
            "--json",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        cwd=ROOT,
    )
    try:
        startup = json.loads(proc.stdout.readline())
        status_proc = jds(
            ws,
            "serve",
            "--status",
            "--json",
            env_extra={"XDG_RUNTIME_DIR": str(runtime_dir)},
        )
        status = json.loads(status_proc.stdout)
        assert status["running"] is True
        assert status["url"] == startup["url"]
        assert status["port"] == startup["port"]
        runtime_files = list(runtime_dir.rglob("serve-*.json"))
        assert len(runtime_files) == 1
        assert stat.S_IMODE(runtime_files[0].stat().st_mode) == 0o600
        assert not list(ws.glob("serve-*.json"))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    time.sleep(0.1)
    after = jds(
        ws,
        "serve",
        "--status",
        "--json",
        expect=1,
        env_extra={"XDG_RUNTIME_DIR": str(runtime_dir)},
    )
    assert json.loads(after.stdout)["running"] is False


def test_resume_contract_max_pack_and_stale_ref_guard(tmp_path: Path):
    ws = init_ws(tmp_path)
    headline = (
        "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima"
    )
    abstract = " ".join(f"w{i}" for i in range(40))
    ids = []
    for index in range(5):
        card = jjson(
            ws,
            "memory",
            "add",
            "short_term",
            "--headline",
            headline,
            "--abstract",
            abstract,
            "--body",
            "x",
            "--tag",
            f"t{index}",
            "--project",
            "p" * 40,
        )
        ids.append(card["id"])
    memory_args: list[str] = []
    for mid in ids:
        memory_args.extend(["--memory", f"{mid}:{'r' * 120}"])
    jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "t" * 80,
        *memory_args,
        "--next-action",
        "n" * 160,
        "--gate",
        "g" * 160,
    )
    resumed = jds(ws, "resume", "--json")
    data = json.loads(resumed.stdout)
    assert len(data["cards"]) == 5
    assert len(resumed.stdout) <= 6000
    assert jjson(ws, "handoff", "validate")["valid"] is True
    jds(ws, "memory", "delete", ids[0], "--yes", "--json")
    failed = jds(ws, "resume", "--json", expect=1)
    failed_data = json.loads(failed.stdout)
    assert "error" in failed_data and "cards" not in failed_data
    failed_human = jds(ws, "resume", expect=1)
    assert failed_human.stdout == ""
