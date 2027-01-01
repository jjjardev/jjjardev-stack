"""Runtime documentation sync and drift detection for workspace copies."""

from __future__ import annotations

import re
from pathlib import Path

from .models import now_iso

_VERSION_RE = re.compile(r'^\s*version:\s*"([^"]+)"\s*$', re.MULTILINE)


def runtime_docs_root() -> Path:
    return Path(__file__).resolve().parent / "runtime_docs"


def workspace_docs_version(root: Path) -> str | None:
    skill = Path(root) / "SKILL.md"
    try:
        text = skill.read_text(encoding="utf-8")
    except OSError:
        return None
    match = _VERSION_RE.search(
        text.split("---", 2)[1] if text.startswith("---") else ""
    )
    return match.group(1) if match else None


def _source_files() -> tuple[dict[str, Path], dict[str, Path]]:
    docs_root = runtime_docs_root()
    if docs_root.is_dir():
        main = {
            "SKILL.md": docs_root / "skill_doc.md",
            "AGENTS.md": docs_root / "agents_doc.md",
        }
        refs_dir = docs_root / "references"
    else:
        repo = Path(__file__).resolve().parents[2]
        main = {"SKILL.md": repo / "SKILL.md", "AGENTS.md": repo / "AGENTS.md"}
        refs_dir = repo / "skill_reference"
    refs = {}
    if refs_dir.is_dir():
        refs = {p.name: p for p in sorted(refs_dir.glob("*.md"))}
    return main, refs


def docs_drift_warnings(root: Path) -> list[str]:
    """Return human-readable drift warnings for workspace runtime docs."""
    root = Path(root)
    main, refs = _source_files()
    warnings: list[str] = []
    is_source_checkout = (root / "src" / "jjjardev_stack").is_dir()
    for name, src in main.items():
        if name == "AGENTS.md" and is_source_checkout:
            # The repository root AGENTS.md is the TAM agent protocol, not the
            # runtime template copied into non-source workspaces.
            continue
        if not src.is_file():
            continue
        dst = root / name
        if not dst.exists():
            warnings.append(
                f"workspace docs missing {name}; run: jds init --refresh-docs"
            )
        elif dst.read_bytes() != src.read_bytes():
            warnings.append(
                f"workspace {name} differs from installed jds {workspace_docs_version(root) or 'docs'}; run: jds init --refresh-docs"
            )
    dst_refs = root / "skill_reference"
    if refs:
        for name, src in refs.items():
            dst = dst_refs / name
            if not dst.exists():
                warnings.append(
                    f"workspace skill_reference/{name} missing; run: jds init --refresh-docs"
                )
            elif dst.read_bytes() != src.read_bytes():
                warnings.append(
                    f"workspace skill_reference/{name} differs from installed jds; run: jds init --refresh-docs"
                )
    return warnings


def refresh_workspace_docs(root: Path) -> dict[str, object]:
    """Overwrite only runtime docs; leave state/config/handoff untouched."""
    root = Path(root)
    main, refs = _source_files()
    updated: list[str] = []
    for name, src in main.items():
        if not src.is_file():
            continue
        dst = root / name
        data = src.read_bytes()
        if not dst.exists() or dst.read_bytes() != data:
            dst.write_bytes(data)
            updated.append(name)
    refs_dst = root / "skill_reference"
    refs_dst.mkdir(parents=True, exist_ok=True)
    for name, src in sorted(refs.items()):
        dst = refs_dst / name
        data = src.read_bytes()
        if not dst.exists() or dst.read_bytes() != data:
            dst.write_bytes(data)
            updated.append(f"skill_reference/{name}")
    return {"refreshed": True, "updated": updated, "refreshed_at": now_iso()}
