"""Concurrency, locking, handoff CAS, identity, and log-filter tests."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from jjjardev_stack.config import load_config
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


def add_short(ws: Path, headline: str) -> dict:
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
        f"Body for {headline}",
    )


def test_concurrent_memory_writes_serialize_and_stay_consistent(tmp_path: Path):
    ws = init_ws(tmp_path)
    procs = []
    for index in range(2):
        procs.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "jjjardev_stack",
                    "--workspace",
                    str(ws),
                    "--json",
                    "memory",
                    "add",
                    "short_term",
                    "--headline",
                    f"Concurrent {index}",
                    "--abstract",
                    f"Concurrent write {index}",
                    "--body",
                    "concurrent body",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=BASE_ENV,
                cwd=ROOT,
            )
        )
    for proc in procs:
        out, err = proc.communicate(timeout=60)
        assert proc.returncode == 0, (out, err)
    cards = jjson(ws, "memory", "list")
    assert {card["headline"] for card in cards} == {
        "Concurrent 0",
        "Concurrent 1",
    }
    assert jjson(ws, "check") == {"defects": [], "ok": True}


def test_workspace_lock_timeout_exits_one_with_retry_message(tmp_path: Path):
    ws = init_ws(tmp_path)
    lock_path = ws / ".jds.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        start = time.monotonic()
        proc = jds(
            ws,
            "memory",
            "add",
            "short_term",
            "--headline",
            "Blocked",
            "--abstract",
            "Blocked by lock",
            "--json",
            expect=1,
            env_extra={"JDS_LOCK_TIMEOUT": "0.2"},
        )
        assert "workspace is busy" in proc.stderr
        assert time.monotonic() - start < 5
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert jjson(ws, "memory", "list") == []


def test_handoff_expect_cas_rejects_stale_and_accepts_fresh(tmp_path: Path):
    ws = init_ws(tmp_path)
    card = add_short(ws, "CAS card")
    first = jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "First task",
        "--memory",
        f"{card['id']}:reason",
    )
    stale_expect = first["updated_at"]
    # Another writer updates the handoff after A's read.
    second = jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "Second task",
        "--memory",
        f"{card['id']}:reason",
    )
    assert second["task"] == "Second task"
    proc = jds(
        ws,
        "handoff",
        "set",
        "--task",
        "Stale overwrite",
        "--memory",
        f"{card['id']}:reason",
        "--expect",
        stale_expect,
        "--json",
        expect=1,
    )
    assert "handoff changed since you last read it" in proc.stderr
    current = jjson(ws, "handoff", "show")["handoff"]
    assert current["task"] == "Second task"
    fresh = jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "Fresh task",
        "--memory",
        f"{card['id']}:reason",
        "--expect",
        current["updated_at"],
    )
    assert fresh["task"] == "Fresh task"


def test_artifact_version_append_race_is_serialized(tmp_path: Path):
    ws = init_ws(tmp_path)
    base_file = tmp_path / "base.txt"
    base_file.write_text("base\n", encoding="utf-8")
    artifact = jjson(
        ws,
        "artifact",
        "create",
        "--type",
        "txt",
        "--title",
        "Race artifact",
        "--file",
        str(base_file),
    )
    files = []
    for index in range(2):
        p = tmp_path / f"version-{index}.txt"
        p.write_text(f"version {index}\n", encoding="utf-8")
        files.append(p)
    procs = []
    for p in files:
        procs.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "jjjardev_stack",
                    "--workspace",
                    str(ws),
                    "--json",
                    "artifact",
                    "create",
                    "--type",
                    "txt",
                    "--title",
                    "Race artifact",
                    "--file",
                    str(p),
                    "--version-of",
                    artifact["id"],
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=BASE_ENV,
                cwd=ROOT,
            )
        )
    for proc in procs:
        out, err = proc.communicate(timeout=60)
        assert proc.returncode == 0, (out, err)
    shown = jjson(ws, "artifact", "show", artifact["id"])
    assert [v["version"] for v in shown["versions"]] == [1, 2, 3]
    assert jjson(ws, "check") == {"defects": [], "ok": True}


def test_harness_identity_in_audit_and_log_filters(tmp_path: Path):
    ws = init_ws(tmp_path)
    card = add_short(ws, "Identity card")
    # Simpler: run a second write with identity env through the CLI.
    jds(
        ws,
        "memory",
        "confirm",
        card["id"],
        "--json",
        env_extra={"JDS_AGENT": "test-harness", "JDS_SESSION": "sess-42"},
    )
    records = jjson(ws, "log", "--harness", "test-harness")["records"]
    assert len(records) == 1
    assert records[0]["action"] == "memory.confirm"
    assert records[0]["details"]["harness"] == "test-harness"
    assert records[0]["details"]["session_id"] == "sess-42"
    assert jjson(ws, "log", "--harness", "other")["count"] == 0
    assert jjson(ws, "log", "--since", "2999-01-01T00:00:00Z")["count"] == 0
    assert jjson(ws, "log", "--action", "memory.confirm")["count"] == 1
    bad = jds(ws, "log", "--since", "not-a-date", "--json", expect=2)
    assert "ISO 8601" in bad.stderr


def test_memory_confirm_refreshes_asserted_cards_only(tmp_path: Path):
    ws = init_ws(tmp_path)
    card = add_short(ws, "Confirm me")
    config = load_config(ws)
    with VaultStore(config) as store:
        store.update_memory(
            "short_term", card["id"], {"updated_at": "2020-01-01T00:00:00Z"}
        )
    assert [c["id"] for c in jjson(ws, "memory", "list", "--stale-days", "30")] == [
        card["id"]
    ]
    confirmed = jjson(ws, "memory", "confirm", card["id"])
    assert confirmed["id"] == card["id"]
    assert confirmed["updated_at"] > "2020-01-01T00:00:00Z"
    assert jjson(ws, "memory", "list", "--stale-days", "30") == []
    records = jjson(ws, "log", "--action", "memory.confirm")["records"]
    assert records[-1]["target_ids"] == [card["id"]]

    temp = jjson(
        ws,
        "memory",
        "add",
        "temporary",
        "--headline",
        "Temp card",
        "--abstract",
        "Temp abstract",
    )
    jds(ws, "memory", "confirm", temp["id"], "--json", expect=1)
    jds(ws, "memory", "confirm", "st_" + "0" * 26, "--json", expect=1)
