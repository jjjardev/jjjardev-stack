"""Main-owned experiment execution and run records (sections 3.7.7-3.7.9)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from .audit import append_audit
from .errors import DomainError
from .ids import new_id, valid_id
from .models import now_iso
from .security import redact_text, sanitize_environment
from .vaults import VaultStore


def _load_manifest(artifact_dir: Path) -> dict:
    manifest_path = artifact_dir / "manifest.json"
    if not manifest_path.is_file():
        raise DomainError(f"artifact manifest missing: {manifest_path}")
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DomainError(f"invalid artifact manifest: {exc}") from exc


def _pick_version(manifest: dict, version: int | None) -> dict:
    versions = manifest.get("versions") or []
    if not versions:
        raise DomainError("artifact has no versions")
    if version is None:
        return max(versions, key=lambda v: int(v["version"]))
    for entry in versions:
        if int(entry.get("version", -1)) == int(version):
            return entry
    raise DomainError(f"artifact version not found: {version}")


def _write_manifest_atomic(path: Path, manifest: dict) -> None:
    payload = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(
        prefix=".manifest-", suffix=".json", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _safe_rel(path_value: str) -> Path:
    p = Path(path_value)
    if p.is_absolute() or ".." in p.parts or "\\" in str(p):
        raise DomainError(f"unsafe experiment path: {path_value}")
    return p


def run_artifact(
    store: VaultStore, artifact_id: str, *, version: int | None = None
) -> dict:
    if not valid_id(artifact_id, "art_"):
        raise DomainError(f"invalid artifact id: {artifact_id}")
    artifact_dir = (store.root / "artifacts" / artifact_id).resolve()
    try:
        artifact_dir.relative_to((store.root / "artifacts").resolve())
    except ValueError as exc:
        raise DomainError("artifact path escapes artifacts root") from exc
    manifest = _load_manifest(artifact_dir)
    ver = _pick_version(manifest, version)
    number = int(ver["version"])
    experiment = ver.get("experiment")
    if not isinstance(experiment, dict):
        raise DomainError(f"artifact {artifact_id} is not an experiment")
    entry = experiment.get("entry")
    if (
        not isinstance(entry, list)
        or not entry
        or not all(isinstance(x, str) and x for x in entry)
    ):
        raise DomainError("experiment entry command must be a non-empty argv list")
    version_dir = (artifact_dir / "versions" / str(number)).resolve()
    if not version_dir.is_dir():
        raise DomainError(f"artifact version directory missing: {version_dir}")
    run_id = new_id("run_")
    run_dir = version_dir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    stdout_path = run_dir / "stdout.log"
    stderr_path = run_dir / "stderr.log"
    started_at = now_iso()
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            entry,
            cwd=str(version_dir),
            env=os.environ.copy(),
            capture_output=True,
            shell=False,
            check=False,
        )
        exit_code = int(proc.returncode)
        stdout_raw = proc.stdout or b""
        stderr_raw = proc.stderr or b""
    except OSError as exc:
        exit_code = 127
        stdout_raw = b""
        stderr_raw = f"failed to execute: {exc}".encode("utf-8", "replace")
    duration_ms = int((time.monotonic() - t0) * 1000)
    ended_at = now_iso()
    stdout = redact_text(stdout_raw.decode("utf-8", "replace"), env=os.environ)
    stderr = redact_text(stderr_raw.decode("utf-8", "replace"), env=os.environ)
    stdout_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")
    outputs: dict[str, dict] = {}
    for rel in experiment.get("outputs", []) or []:
        out_path = _safe_rel(str(rel))
        target = (version_dir / out_path).resolve()
        try:
            target.relative_to(version_dir)
        except ValueError:
            continue
        if target.is_file():
            data = target.read_bytes()
            outputs[str(rel)] = {
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
        else:
            outputs[str(rel)] = {"sha256": None, "bytes": None}
    status = "ok" if exit_code == 0 else "failed"
    record = {
        "schema_version": 1,
        "run_id": run_id,
        "artifact_id": artifact_id,
        "version": number,
        "entry": entry,
        "status": status,
        "exit_code": exit_code,
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_ms": duration_ms,
        "stdout_path": f"runs/{run_id}/stdout.log",
        "stderr_path": f"runs/{run_id}/stderr.log",
        "output_checksums": outputs,
        "environment": sanitize_environment(os.environ),
    }
    (run_dir / "run.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    runs = experiment.setdefault("runs", [])
    if run_id not in runs:
        runs.append(run_id)
    _write_manifest_atomic(artifact_dir / "manifest.json", manifest)
    append_audit(
        store.root,
        actor="agent",
        action="artifact.run",
        target_ids=[artifact_id, run_id],
        status="ok" if status == "ok" else "failed",
        error=None if status == "ok" else f"exit code {exit_code}",
        details={"version": number, "run_id": run_id},
    )
    return record
