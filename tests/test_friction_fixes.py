"""Regression coverage for the four friction reports (2027-01-01)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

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


def jjson(ws: Path, *args: str) -> dict:
    return json.loads(jds(ws, *args, "--json").stdout)


def init_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    jjson(ws, "init")
    return ws


def add_short(
    ws: Path, *, headline: str = "Alpha card", abstract: str = "Alpha abstract."
) -> dict:
    return jjson(
        ws,
        "memory",
        "add",
        "short_term",
        "--headline",
        headline,
        "--abstract",
        abstract,
        "--body",
        "Original body text.",
    )


def test_handoff_errors_report_actual_lengths_and_counts(tmp_path: Path):
    ws = init_ws(tmp_path)
    card = add_short(ws)
    valid = jjson(
        ws,
        "handoff",
        "set",
        "--task",
        "Valid task",
        "--memory",
        f"{card['id']}:reason",
    )
    assert valid["task"] == "Valid task"

    task = jds(
        ws,
        "handoff",
        "set",
        "--task",
        "t" * 81,
        "--memory",
        f"{card['id']}:reason",
        expect=2,
    )
    assert "task is 81 characters; maximum is 80" in task.stderr
    next_action = jds(
        ws,
        "handoff",
        "set",
        "--task",
        "Valid task",
        "--memory",
        f"{card['id']}:reason",
        "--next-action",
        "n" * 161,
        expect=2,
    )
    assert "next_action is 161 characters; maximum is 160" in next_action.stderr
    gate = jds(
        ws,
        "handoff",
        "set",
        "--task",
        "Valid task",
        "--memory",
        f"{card['id']}:reason",
        "--gate",
        "g" * 161,
        expect=2,
    )
    assert "gate is 161 characters; maximum is 160" in gate.stderr
    too_many = jds(
        ws,
        "handoff",
        "set",
        "--task",
        "Valid task",
        *["--memory", f"{card['id']}:reason"] * 6,
        expect=2,
    )
    assert "handoff holds at most 5 memory entries (got 6)" in too_many.stderr
    # Failed writes leave the previous valid handoff intact.
    shown = jjson(ws, "handoff", "show")
    assert shown["handoff"]["task"] == "Valid task"


def test_memory_update_warns_when_card_and_body_drift(tmp_path: Path):
    ws = init_ws(tmp_path)
    card = add_short(ws)
    changed_abstract = jds(
        ws,
        "memory",
        "update",
        card["id"],
        "--abstract",
        "Updated abstract only.",
        "--json",
    )
    assert (
        "warning: headline/abstract updated without --body" in changed_abstract.stderr
    )
    assert json.loads(changed_abstract.stdout)["abstract"] == "Updated abstract only."
    body = jjson(ws, "memory", "show", card["id"], "--body")
    assert body["body"] == "Original body text."

    changed_body = jds(
        ws,
        "memory",
        "update",
        card["id"],
        "--body",
        "Updated body only.",
        "--json",
    )
    assert "warning: body updated without --headline/--abstract" in changed_body.stderr

    together = jds(
        ws,
        "memory",
        "update",
        card["id"],
        "--headline",
        "Updated headline",
        "--abstract",
        "Updated abstract together.",
        "--body",
        "Updated body together.",
        "--json",
    )
    assert "warning:" not in together.stderr
    changed = jjson(ws, "memory", "show", card["id"], "--body")
    assert changed["headline"] == "Updated headline"
    assert changed["abstract"] == "Updated abstract together."
    assert changed["body"] == "Updated body together."


@pytest.mark.parametrize(
    "filename",
    [
        "SKILL.md",
        "skill_reference/handoff.md",
        "skill_reference/memory-model.md",
        "README.md",
    ],
)
def test_friction_guidance_is_packaged_in_sync(filename: str):
    repo = (ROOT / filename).read_text(encoding="utf-8")
    if filename == "SKILL.md":
        assert "$HOME/jjjardev-workspace" in repo
        assert "character counts" in repo
        assert "bodies are not auto-regenerated" in repo
        runtime = ROOT / "src/jjjardev_stack/runtime_docs/skill_doc.md"
        assert runtime.read_text(encoding="utf-8") == repo
    elif filename.startswith("skill_reference/"):
        runtime = (
            ROOT / "src/jjjardev_stack/runtime_docs/references" / Path(filename).name
        )
        assert runtime.read_text(encoding="utf-8") == repo
    elif filename == "README.md":
        assert "~/jjjardev-workspace" in repo


def test_memory_cadence_guidance_is_synced():
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "Memory cadence (keep memory current as you go)" in skill
    assert (ROOT / "src/jjjardev_stack/runtime_docs/skill_doc.md").read_text(
        encoding="utf-8"
    ) == skill
    agents = (ROOT / "src/jjjardev_stack/runtime_docs/agents_doc.md").read_text(
        encoding="utf-8"
    )
    assert "Update memory as you go, not only at session end." in agents
    assert "Checkpoint at milestones during long tasks" in agents
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "checkpoint at milestones" in readme
