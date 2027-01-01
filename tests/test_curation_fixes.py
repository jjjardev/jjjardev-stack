"""Regression coverage for curation, pagination, freshness, and token hygiene."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from jjjardev_stack.config import load_config
from jjjardev_stack.vaults import VaultStore

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def jds(ws: Path, *args: str, expect: int = 0) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [sys.executable, "-m", "jjjardev_stack", "--workspace", str(ws), *args],
        capture_output=True,
        text=True,
        env=ENV,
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


def jjson(ws: Path, *args: str) -> object:
    return json.loads(jds(ws, *args, "--json").stdout)


def init_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    jjson(ws, "init")
    return ws


def add_short(ws: Path, headline: str, *, importance: str = "0.5") -> dict:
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
        "--importance",
        importance,
    )


def test_memory_list_hides_promoted_by_default_and_all_shows_history(tmp_path: Path):
    ws = init_ws(tmp_path)
    promoted = add_short(ws, "Promoted card", importance="0.8")
    kept = add_short(ws, "Active card")
    cons = jjson(ws, "consolidate")
    assert cons["promoted"][0]["id"] == promoted["id"]
    long_id = cons["promoted"][0]["promoted_to"]

    default_ids = {card["id"] for card in jjson(ws, "memory", "list")}
    assert default_ids == {long_id, kept["id"]}
    assert promoted["id"] not in default_ids

    history = {card["id"]: card for card in jjson(ws, "memory", "list", "--all")}
    assert set(history) == {long_id, kept["id"], promoted["id"]}
    assert history[promoted["id"]]["status"] == "promoted"

    shown = jjson(ws, "memory", "show", promoted["id"])
    assert shown["promoted_to"] == long_id


def test_memory_list_limit_offset_and_stale_days(tmp_path: Path):
    ws = init_ws(tmp_path)
    cards = [
        add_short(ws, headline)
        for headline in ("Alpha card", "Beta card", "Gamma card")
    ]
    all_ids = [card["id"] for card in jjson(ws, "memory", "list")]
    assert len(all_ids) == 3

    assert [c["id"] for c in jjson(ws, "memory", "list", "--limit", "2")] == all_ids[:2]
    assert [c["id"] for c in jjson(ws, "memory", "list", "--offset", "1")] == all_ids[
        1:
    ]
    assert [
        c["id"] for c in jjson(ws, "memory", "list", "--offset", "1", "--limit", "1")
    ] == [all_ids[1]]
    assert jjson(ws, "memory", "list", "--limit", "0") == []
    for args in (
        ("memory", "list", "--limit", "-1"),
        ("memory", "list", "--offset", "-1"),
        ("memory", "list", "--stale-days", "-1"),
    ):
        proc = jds(ws, *args, "--json", expect=2)
        assert "non-negative integer" in proc.stderr

    # Make one card old so the freshness filter can find it.
    old_id = cards[0]["id"]
    config = load_config(ws)
    with VaultStore(config) as store:
        store.update_memory(
            "short_term", old_id, {"updated_at": "2020-01-01T00:00:00Z"}
        )
    stale = jjson(ws, "memory", "list", "--stale-days", "30")
    assert [card["id"] for card in stale] == [old_id]

    # A stale asserted card referenced by the handoff is surfaced on resume.
    jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "Stale review",
        "--memory",
        f"{old_id}:needs review",
    )
    resumed = jds(ws, "resume", "--json")
    assert "older than 30 days need re-check" in resumed.stderr
    assert old_id in resumed.stderr
    assert json.loads(resumed.stdout)["cards"][0]["id"] == old_id


def test_memory_text_redacts_viewer_tokens_and_secret_assignments(tmp_path: Path):
    ws = init_ws(tmp_path)
    tokenized = "http://192.168.1.9:8770/artifacts/art_x?token=abcdefghijklmnop123456"
    card = jjson(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        "Viewer reference",
        "--abstract",
        f"Artifact at {tokenized}",
        "--body",
        f"Open {tokenized} then JDS_WEB_TOKEN=anothersecret123456",
    )
    shown = jjson(ws, "memory", "show", card["id"], "--body")
    assert "abcdefghijklmnop123456" not in shown["abstract"]
    assert "token=[REDACTED]" in shown["abstract"]
    assert "abcdefghijklmnop123456" not in shown["body"]
    assert "token=[REDACTED]" in shown["body"]
    assert "anothersecret123456" not in shown["body"]
    assert "JDS_WEB_TOKEN=[REDACTED]" in shown["body"]

    updated = jjson(
        ws,
        "memory",
        "update",
        card["id"],
        "--body",
        "New link http://127.0.0.1:8770/?token=fedcba9876543210abcdef",
    )
    assert "fedcba9876543210abcdef" not in json.dumps(updated)
    body = jjson(ws, "memory", "show", card["id"], "--body")["body"]
    assert "fedcba9876543210abcdef" not in body
    assert "token=[REDACTED]" in body
