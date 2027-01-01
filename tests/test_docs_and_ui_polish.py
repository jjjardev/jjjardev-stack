"""Docs-sync guard, changelog presence, and next-state theme label."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_repo_and_runtime_docs_are_byte_identical():
    skill = (ROOT / "SKILL.md").read_bytes()
    assert skill == (ROOT / "src/jjjardev_stack/runtime_docs/skill_doc.md").read_bytes()
    refs = sorted((ROOT / "skill_reference").glob("*.md"))
    runtime_refs = sorted(
        (ROOT / "src/jjjardev_stack/runtime_docs/references").glob("*.md")
    )
    assert [p.name for p in refs] == [p.name for p in runtime_refs]
    for ref in refs:
        runtime = ROOT / "src/jjjardev_stack/runtime_docs/references" / ref.name
        assert runtime.read_bytes() == ref.read_bytes(), ref.name
    assert (ROOT / "src/jjjardev_stack/runtime_docs/agents_doc.md").is_file()
    assert (ROOT / "CHANGELOG.md").is_file()


def test_theme_toggle_announces_next_state():
    script = (ROOT / "src/jjjardev_stack/static/app.js").read_text(encoding="utf-8")
    assert "switch to" in script
    assert "(click to switch)" not in script
