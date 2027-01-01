"""Workspace export and verified restore (section 3.1.10)."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sqlite3
import tarfile
import tempfile
from pathlib import Path

from .config import Config
from .errors import DomainError, UsageError

_WAL = (
    "memory/raw/vault.db",
    "memory/distilled/vault.db",
    "memory/short_term/vault.db",
    "memory/long_term/vault.db",
    "memory/temporary/vault.db",
    "memory/graph.db",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _checkpoint(root: Path) -> None:
    for rel in _WAL:
        path = root / rel
        if not path.exists():
            continue
        try:
            conn = sqlite3.connect(path)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.close()
        except sqlite3.Error:
            continue


def _collect_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for rel in ("memory", "artifacts", "state"):
        base = root / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            if path.name.endswith(("-wal", "-shm", ".db-journal")):
                continue
            out.append(path)
    for name in ("HANDOFF.json", "jds.toml"):
        path = root / name
        if path.is_file():
            out.append(path)
    return out


def export_workspace(config: Config, out_path: str | Path) -> dict:
    root = Path(config.root)
    _checkpoint(root)
    out = Path(out_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    files = _collect_files(root)
    manifest = {"schema_version": 1, "files": {}}
    with tarfile.open(out, "w:gz") as tf:
        for path in files:
            rel = path.relative_to(root).as_posix()
            data = path.read_bytes()
            manifest["files"][rel] = {"sha256": _sha256_bytes(data), "bytes": len(data)}
            info = tarfile.TarInfo(rel)
            info.size = len(data)
            info.mtime = int(path.stat().st_mtime)
            tf.addfile(info, io.BytesIO(data))
        raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode(
            "utf-8"
        )
        info = tarfile.TarInfo("manifest.json")
        info.size = len(raw)
        tf.addfile(info, io.BytesIO(raw))
    return {
        "out": str(out),
        "files": len(files),
        "bytes": out.stat().st_size,
        "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    }


def _is_populated(root: Path) -> bool:
    checks = (
        root / "HANDOFF.json",
        root / "memory" / "raw" / "vault.db",
        root / "state" / "audit.jsonl",
        root / "jds.toml",
    )
    if any(p.exists() for p in checks):
        return True
    for dirname in ("artifacts", "memory"):
        path = root / dirname
        if path.exists() and any(path.iterdir()):
            return True
    return False


def _safe_member(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name:
        return False
    parts = Path(name).parts
    return ".." not in parts


def restore_workspace(config: Config, archive_path: str | Path) -> dict:
    root = Path(config.root)
    archive = Path(archive_path).expanduser().resolve()
    if not archive.is_file():
        raise UsageError(f"archive not found: {archive}")
    if _is_populated(root):
        raise UsageError(f"workspace is not empty: {root}")
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="jds-restore-") as td:
        td_path = Path(td)
        try:
            with tarfile.open(archive, "r:gz") as tf:
                members = tf.getmembers()
                for member in members:
                    if not _safe_member(member.name) or not member.isfile():
                        raise DomainError(
                            f"unsafe or non-file archive member: {member.name}"
                        )
                    if member.name == "manifest.json":
                        continue
                    target = td_path / member.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    data = tf.extractfile(member)
                    if data is None:
                        raise DomainError(f"unreadable archive member: {member.name}")
                    target.write_bytes(data.read())
                manifest_member = tf.getmember("manifest.json")
                mf = tf.extractfile(manifest_member)
                if mf is None:
                    raise DomainError("manifest.json missing from archive")
                manifest = json.loads(mf.read().decode("utf-8"))
        except (tarfile.TarError, OSError, json.JSONDecodeError, KeyError) as exc:
            raise DomainError(f"cannot read archive: {exc}") from exc

        files = manifest.get("files")
        if not isinstance(files, dict):
            raise DomainError("archive manifest has no files map")
        listed = set(files)
        actual = {
            p.relative_to(td_path).as_posix() for p in td_path.rglob("*") if p.is_file()
        }
        if listed != actual:
            raise DomainError(
                "archive manifest file list does not match archive contents"
            )
        for rel, meta in files.items():
            if not _safe_member(rel):
                raise DomainError(f"unsafe archive path: {rel}")
            target = td_path / rel
            data = target.read_bytes()
            if len(data) != meta.get("bytes") or _sha256_bytes(data) != meta.get(
                "sha256"
            ):
                raise DomainError(f"archive hash mismatch for {rel}")
        restored = 0
        for rel in sorted(actual):
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(td_path / rel, target)
            restored += 1
    return {"restored_files": restored, "archive": str(archive)}
