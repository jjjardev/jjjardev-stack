"""Workspace export and verified restore (sections 3.1.10 and 5.2)."""

from __future__ import annotations

import hashlib
import io
import json
import os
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
_SIDECARS = {
    f"{rel}{suffix}" for rel in _WAL for suffix in ("-wal", "-shm", "-journal")
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _checkpoint(root: Path) -> None:
    for rel in _WAL:
        path = root / rel
        if not path.exists():
            continue
        try:
            conn = sqlite3.connect(path)
            try:
                row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                busy = int(row[0]) if row else 0
                if busy:
                    raise DomainError(f"cannot checkpoint busy database: {rel}")
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise DomainError(f"cannot checkpoint {rel}: {exc}") from exc


def _is_env_file(name: str) -> bool:
    return name == ".env" or name.startswith(".env.")


def _collect_files(root: Path) -> list[Path]:
    out: list[Path] = []
    resolved_root = root.resolve()
    for rel in ("memory", "artifacts", "state"):
        base = root / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            rel_path = path.relative_to(root).as_posix()
            if rel_path in _SIDECARS or _is_env_file(path.name):
                continue
            try:
                path.resolve().relative_to(resolved_root)
            except ValueError:
                continue
            out.append(path)
    for name in ("HANDOFF.json", "jds.toml"):
        path = root / name
        if path.is_file() and not path.is_symlink():
            try:
                path.resolve().relative_to(resolved_root)
            except ValueError:
                continue
            out.append(path)
    return out


def export_workspace(config: Config, out_path: str | Path) -> dict:
    root = Path(config.root)
    _checkpoint(root)
    out = Path(out_path).expanduser().resolve()
    try:
        if out.exists() and out.is_dir():
            raise UsageError(f"export output is a directory: {out}")
        out.parent.mkdir(parents=True, exist_ok=True)
        files = _collect_files(root)
    except UsageError:
        raise
    except OSError as exc:
        raise UsageError(f"cannot prepare export archive {out}: {exc}") from exc
    manifest = {"schema_version": 1, "files": {}}
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=".jds-export-", suffix=".tar.gz", dir=str(out.parent)
        )
        os.close(fd)
        tmp_path = Path(tmp_name)
        with tarfile.open(tmp_path, "w:gz") as tf:
            for path in files:
                rel = path.relative_to(root).as_posix()
                data = path.read_bytes()
                manifest["files"][rel] = {
                    "sha256": _sha256_bytes(data),
                    "bytes": len(data),
                }
                info = tarfile.TarInfo(rel)
                info.size = len(data)
                info.mtime = int(path.stat().st_mtime)
                tf.addfile(info, io.BytesIO(data))
            raw = json.dumps(
                manifest, ensure_ascii=False, sort_keys=True, indent=2
            ).encode("utf-8")
            info = tarfile.TarInfo("manifest.json")
            info.size = len(raw)
            tf.addfile(info, io.BytesIO(raw))
        os.replace(tmp_path, out)
        tmp_path = None
    except OSError as exc:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise UsageError(f"cannot write export archive {out}: {exc}") from exc
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    try:
        return {
            "out": str(out),
            "files": len(files),
            "bytes": out.stat().st_size,
            "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        }
    except OSError as exc:
        raise UsageError(f"cannot read export archive {out}: {exc}") from exc


def _is_populated(root: Path) -> bool:
    if not root.exists():
        return False
    for name in ("HANDOFF.json", "jds.toml", "AGENTS.md", "SKILL.md"):
        if (root / name).exists():
            return True
    for dirname in (
        "artifacts",
        "memory",
        "state",
        "src",
        "tests",
        "spec",
        "skill_reference",
    ):
        path = root / dirname
        if path.exists() and any(path.iterdir()):
            return True
    return False


def _safe_member(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name or "\x00" in name:
        return False
    parts = Path(name).parts
    return not (".." in parts or any(_is_env_file(part) for part in parts))


def _allowed_restore_path(name: str) -> bool:
    if name in {"HANDOFF.json", "jds.toml"}:
        return True
    if name in _WAL:
        return True
    return name.startswith(("artifacts/", "state/")) and not name.startswith(
        ("artifacts/.", "state/.")
    )


def restore_workspace(config: Config, archive_path: str | Path) -> dict:
    root = Path(config.root)
    archive = Path(archive_path).expanduser().resolve()
    if not archive.is_file():
        raise UsageError(f"archive not found: {archive}")
    if _is_populated(root):
        raise UsageError(f"workspace is not empty: {root}")
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".jds-restore-", dir=str(root)))
    try:
        try:
            with tarfile.open(archive, "r:gz") as tf:
                members = tf.getmembers()
                for member in members:
                    if not _safe_member(member.name):
                        raise DomainError(f"unsafe archive member: {member.name}")
                    if member.isdir():
                        continue
                    if not member.isfile():
                        raise DomainError(
                            f"unsafe or non-file archive member: {member.name}"
                        )
                    if member.name == "manifest.json":
                        continue
                    if not _allowed_restore_path(member.name):
                        raise DomainError(
                            f"archive member outside workspace data surface: {member.name}"
                        )
                    target = staging / member.name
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
            p.relative_to(staging).as_posix() for p in staging.rglob("*") if p.is_file()
        }
        if listed != actual:
            raise DomainError(
                "archive manifest file list does not match archive contents"
            )
        for rel, meta in files.items():
            if not _safe_member(rel) or not _allowed_restore_path(rel):
                raise DomainError(f"unsafe archive path: {rel}")
            target = staging / rel
            data = target.read_bytes()
            if len(data) != meta.get("bytes") or _sha256_bytes(data) != meta.get(
                "sha256"
            ):
                raise DomainError(f"archive hash mismatch for {rel}")
        restored = 0
        for rel in sorted(actual):
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(staging / rel, target)
            restored += 1
        return {"restored_files": restored, "archive": str(archive)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)
