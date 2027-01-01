"""Artifact manifests, immutable versions, experiment metadata, and safe file access.

Implements spec sections 2.7 and 3.7 (D31, D32, D33, D35, D52, D65, D71).
Manifests are the source of truth; file bodies are only exposed through
``open_artifact`` / ``artifact_file_path`` and never through list/show.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import mimetypes
import os
import re
import shlex
import shutil
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

from .errors import DomainError, UsageError
from .ids import ALPHABET, PREFIX_TO_TYPE, new_id, valid_id
from .models import now_iso
from .security import sanitize_environment
from .vaults import VaultStore

BUILTIN_TYPES = ("md", "txt", "html", "json", "csv", "svg", "experiment")
GENERIC_TYPES = ("generic",)
SCHEMA_VERSION = 1
MANIFEST_NAME = "manifest.json"
VERIFICATION_STATES = ("verified", "partial", "unverified", "not_applicable")

_TOKEN_RE = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,31}$")

_MEDIA_TYPES = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".json": "application/json",
    ".csv": "text/csv",
    ".svg": "image/svg+xml",
    ".css": "text/css",
    ".js": "text/javascript",
    ".py": "text/x-python",
    ".sh": "text/x-shellscript",
    ".xml": "application/xml",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".toml": "application/toml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".pdf": "application/pdf",
}


# ---------- shared helpers ----------


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _media_type(path: str) -> str:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in _MEDIA_TYPES:
        return _MEDIA_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


def _normalize_token(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise UsageError(f"{field} is required")
    token = value.strip().lower()
    if not _TOKEN_RE.fullmatch(token):
        raise UsageError(f"invalid {field}: {value[:40]}")
    return token


def _normalize_artifact_type(value: Any) -> str:
    return _normalize_token(value, field="artifact type")


def _normalize_renderer(value: Any) -> str:
    return _normalize_token(value, field="renderer")


def _normalize_title(title: Any) -> str:
    if not isinstance(title, str) or not title.strip():
        raise UsageError("title is required")
    clean = title.strip()
    if "\x00" in clean:
        raise UsageError("title contains an invalid character")
    return clean


def _normalize_rel_path(value: Any, *, field: str = "artifact file path") -> str:
    """Return a normalized relative POSIX path, rejecting traversal/absolute paths."""
    if not isinstance(value, str):
        raise UsageError(f"{field} must be a string")
    raw = value.strip()
    if not raw:
        raise UsageError(f"{field} is required")
    if (
        "\x00" in raw
        or "\\" in raw
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw)
    ):
        raise UsageError(f"invalid {field}: {raw[:80]}")
    if raw.startswith("/") or raw.endswith("/"):
        raise UsageError(f"{field} must be a relative file path: {raw[:80]}")
    parts = PurePosixPath(raw).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise UsageError(f"invalid {field}: {raw[:80]}")
    return "/".join(parts)


def _normalize_files(files: Any) -> list[dict[str, Any]]:
    if not isinstance(files, (list, tuple)) or not files:
        raise UsageError("at least one artifact file is required")
    prepared: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in files:
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            raise UsageError("each artifact file must be a (path, content) pair")
        raw_path, content = entry
        rel = _normalize_rel_path(raw_path, field="artifact file path")
        if PurePosixPath(rel).name == ".env" or PurePosixPath(rel).name.startswith(
            ".env."
        ):
            raise UsageError(
                "secret environment files (.env, .env.*) are not accepted as artifacts"
            )
        if rel in seen:
            raise UsageError(f"duplicate artifact file path: {rel}")
        seen.add(rel)
        if isinstance(content, str):
            data = content.encode("utf-8")
        elif isinstance(content, (bytes, bytearray, memoryview)):
            data = bytes(content)
        else:
            raise UsageError(f"content for {rel} must be bytes or str")
        prepared.append(
            {
                "path": rel,
                "data": data,
                "sha256": _sha256_hex(data),
                "bytes": len(data),
                "media_type": _media_type(rel),
            }
        )
    return prepared


def _normalize_arg_list(value: Any, *, field: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            parts = shlex.split(value)
        except ValueError as exc:
            raise UsageError(f"invalid {field}: {exc}") from exc
        return list(parts)
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise UsageError(f"{field} must contain only strings")
            out.append(item)
        return out
    raise UsageError(f"{field} must be a list of strings or a command string")


def _normalize_declared_paths(
    value: Any, *, field: str, relative: bool = False
) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise UsageError(f"{field} must be a list of paths")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise UsageError(f"{field} entries must be non-empty strings")
        clean = _normalize_rel_path(item, field=field) if relative else item.strip()
        if clean not in out:
            out.append(clean)
    return out


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _lookup_memory(
    store: VaultStore, memory_id: str
) -> tuple[str, dict[str, Any]] | None:
    """Resolve a prefixed memory ID without relying on fixed-width ID checks.

    Prefixes are 3, 4, or 5 characters plus the 26-character ULID suffix, so the
    suffix is validated against its own prefix length.
    """
    if not isinstance(memory_id, str):
        return None
    for prefix, vault in PREFIX_TO_TYPE.items():
        if memory_id.startswith(prefix):
            suffix = memory_id[len(prefix) :]
            if len(suffix) != 26 or any(char not in ALPHABET for char in suffix):
                return None
            record = store.get_memory(vault, memory_id, include_extracted=False)
            if record is None:
                return None
            return vault, record
    return None


def _validate_sources(store: VaultStore, source_memory_ids: Any) -> list[str]:
    if source_memory_ids is None:
        return []
    if not isinstance(source_memory_ids, (list, tuple)):
        raise UsageError("source_memory_ids must be a list")
    validated: list[str] = []
    for raw in source_memory_ids:
        if not isinstance(raw, str) or not raw.strip():
            raise UsageError("source memory IDs must be non-empty strings")
        memory_id = raw.strip()
        found = _lookup_memory(store, memory_id)
        if found is None:
            raise DomainError(
                f"source memory not found: {memory_id}; "
                "create it with `jds memory add` or `jds claim add` first"
            )
        vault, _record = found
        if vault == "temporary" or memory_id.startswith("tmp_"):
            raise DomainError(
                f"temporary memory cannot be an artifact source: {memory_id}; "
                "cite a non-temporary memory instead"
            )
        if memory_id not in validated:
            validated.append(memory_id)
    return validated


def compute_verification_status(verifications: list[str] | tuple[str, ...]) -> str:
    """Map source verification states to an artifact version status (section 2.7)."""
    if not verifications:
        return "not_applicable"
    total = len(verifications)
    verified = sum(1 for value in verifications if value == "verified")
    if verified == total:
        return "verified"
    if verified > 0:
        return "partial"
    if all(value == "not_applicable" for value in verifications):
        return "not_applicable"
    return "unverified"


def _verification_for_sources(store: VaultStore, source_ids: list[str]) -> str:
    values: list[str] = []
    for memory_id in source_ids:
        found = _lookup_memory(store, memory_id)
        if found is None:
            raise DomainError(
                f"source memory not found: {memory_id}; "
                "create it with `jds memory add` or `jds claim add` first"
            )
        record = found[1]
        values.append(str(record.get("verification") or "unverified"))
    return compute_verification_status(values)


def _initial_checksums(
    prepared_files: list[dict[str, Any]], inputs: list[str]
) -> dict[str, str]:
    checksums = {entry["path"]: entry["sha256"] for entry in prepared_files}
    for declared in inputs:
        candidate = Path(declared)
        try:
            if candidate.is_file():
                checksums.setdefault(declared, _sha256_file(candidate))
        except OSError:
            continue
    return checksums


def _include_input_files(
    prepared_files: list[dict[str, Any]], input_paths: list[str]
) -> list[dict[str, Any]]:
    """Copy existing declared input files into the version bundle under their basenames."""
    out = list(prepared_files)
    by_path = {entry["path"]: entry for entry in out}
    for raw in input_paths:
        source = Path(raw).expanduser()
        try:
            if not source.is_file():
                continue
        except OSError:
            continue
        rel = _normalize_rel_path(source.name, field="input file name")
        if rel == ".env" or rel.startswith(".env."):
            raise UsageError(
                "secret environment files (.env, .env.*) are not accepted as inputs"
            )
        try:
            data = source.read_bytes()
        except OSError:
            continue
        digest = _sha256_hex(data)
        existing = by_path.get(rel)
        if existing is not None:
            if existing["sha256"] != digest:
                raise UsageError(
                    f"input file {raw} collides with artifact file {rel} (different content)"
                )
            continue
        entry = {
            "path": rel,
            "data": data,
            "sha256": digest,
            "bytes": len(data),
            "media_type": _media_type(rel),
        }
        out.append(entry)
        by_path[rel] = entry
    return out


def _build_experiment(
    artifact_type: str,
    entry_command: Any,
    inputs: Any,
    outputs: Any,
    prepared_files: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if artifact_type != "experiment":
        return None
    entry = _normalize_arg_list(entry_command, field="entry command")
    if not entry:
        raise UsageError("experiment artifacts require --entry-command")
    input_paths = _normalize_declared_paths(inputs, field="input paths")
    output_paths = _normalize_declared_paths(
        outputs, field="output paths", relative=True
    )
    return {
        "entry": entry,
        "inputs": input_paths,
        "environment": sanitize_environment(),
        "outputs": output_paths,
        "initial_checksums": _initial_checksums(prepared_files, input_paths),
        "runs": [],
    }


# ---------- manifest / directory helpers ----------


def artifact_dir(store: VaultStore, artifact_id: str) -> Path:
    """Return the artifact directory, validating the artifact ID."""
    if not isinstance(artifact_id, str) or not valid_id(artifact_id, "art_"):
        raise DomainError(f"invalid artifact id: {artifact_id}")
    return Path(store.config.artifacts_dir) / artifact_id


def version_dir(store: VaultStore, artifact_id: str, version: int) -> Path:
    """Return ``artifacts/<id>/versions/<n>`` after validating the ID and number."""
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise UsageError(f"version must be a positive integer: {version!r}")
    return artifact_dir(store, artifact_id) / "versions" / str(version)


def _validate_manifest_shape(artifact_id: str, manifest: Any) -> dict[str, Any]:
    def corrupt(reason: str) -> DomainError:
        return DomainError(f"corrupt artifact manifest for {artifact_id}: {reason}")

    if not isinstance(manifest, dict):
        raise corrupt("not a JSON object")
    if manifest.get("id") != artifact_id:
        raise corrupt("id mismatch")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise corrupt("unsupported schema_version")
    for key in ("title", "type", "renderer", "created_at", "updated_at"):
        if not isinstance(manifest.get(key), str) or not manifest.get(key):
            raise corrupt(f"missing or invalid {key}")
    sources = manifest.get("source_memory_ids")
    if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
        raise corrupt("invalid source_memory_ids")
    versions = manifest.get("versions")
    if not isinstance(versions, list) or not versions:
        raise corrupt("versions must be a non-empty list")
    seen: set[int] = set()
    for entry in versions:
        if not isinstance(entry, dict):
            raise corrupt("version entry is not an object")
        number = entry.get("version")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise corrupt("invalid version number")
        if number in seen:
            raise corrupt(f"duplicate version {number}")
        seen.add(number)
        if not isinstance(entry.get("created_at"), str) or not entry.get("created_at"):
            raise corrupt("missing version created_at")
        if entry.get("verification_status") not in VERIFICATION_STATES:
            raise corrupt("invalid verification_status")
        files = entry.get("files")
        if not isinstance(files, list):
            raise corrupt("version files must be a list")
        for item in files:
            if not isinstance(item, dict):
                raise corrupt("file entry is not an object")
            if not isinstance(item.get("path"), str) or not item["path"]:
                raise corrupt("invalid file path")
            if not isinstance(item.get("sha256"), str) or not item["sha256"]:
                raise corrupt("invalid file sha256")
            size = item.get("bytes")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise corrupt("invalid file bytes")
            if not isinstance(item.get("media_type"), str):
                raise corrupt("invalid file media_type")
        experiment = entry.get("experiment")
        if "experiment" not in entry:
            raise corrupt("missing experiment field")
        if experiment is not None:
            if not isinstance(experiment, dict):
                raise corrupt("invalid experiment field")
            for key in ("entry", "inputs", "outputs", "runs"):
                if not isinstance(experiment.get(key), list):
                    raise corrupt(f"invalid experiment {key}")
            if not isinstance(experiment.get("environment"), dict):
                raise corrupt("invalid experiment environment")
            if not isinstance(experiment.get("initial_checksums"), dict):
                raise corrupt("invalid experiment initial_checksums")
    return manifest


def load_manifest(store: VaultStore, artifact_id: str) -> dict[str, Any]:
    """Read and validate ``manifest.json``; raise DomainError when missing/corrupt."""
    directory = artifact_dir(store, artifact_id)
    path = directory / MANIFEST_NAME
    if not directory.is_dir():
        raise DomainError(f"artifact not found: {artifact_id}")
    if not path.is_file():
        raise DomainError(
            f"corrupt artifact manifest for {artifact_id}: manifest.json is missing"
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DomainError(
            f"cannot read artifact manifest for {artifact_id}: {exc}"
        ) from exc
    try:
        manifest = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DomainError(
            f"corrupt artifact manifest for {artifact_id}: {exc.msg}"
        ) from exc
    return _validate_manifest_shape(artifact_id, manifest)


def _write_manifest_atomic(directory: Path, manifest: dict[str, Any]) -> None:
    tmp = directory / f".manifest-{uuid.uuid4().hex}.tmp"
    payload = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, directory / MANIFEST_NAME)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def save_manifest(store: VaultStore, manifest: dict[str, Any]) -> dict[str, Any]:
    """Atomically write a validated manifest (used by experiment runs)."""
    if not isinstance(manifest, dict):
        raise UsageError("manifest must be an object")
    artifact_id = manifest.get("id")
    directory = artifact_dir(store, artifact_id)
    if not directory.is_dir():
        raise DomainError(f"artifact not found: {artifact_id}")
    _validate_manifest_shape(artifact_id, manifest)
    try:
        _write_manifest_atomic(directory, manifest)
    except OSError as exc:
        raise DomainError(
            f"cannot write artifact manifest for {artifact_id}: {exc}"
        ) from exc
    return manifest


def resolve_version(
    manifest: dict[str, Any],
    version: int | None = None,
    *,
    artifact_id: str | None = None,
) -> dict[str, Any]:
    """Select a version entry; ``None`` selects the latest version."""
    versions = manifest.get("versions") or []
    aid = artifact_id or manifest.get("id", "artifact")
    if not versions:
        raise DomainError(f"corrupt artifact manifest for {aid}: no versions")
    if version is None:
        return max(versions, key=lambda entry: int(entry["version"]))
    if isinstance(version, bool) or not isinstance(version, int):
        raise UsageError(f"version must be an integer: {version!r}")
    for entry in versions:
        if int(entry["version"]) == version:
            return entry
    raise DomainError(f"artifact {aid} has no version {version}")


def _version_entry(
    number: int,
    created_at: str,
    verification_status: str,
    prepared_files: list[dict[str, Any]],
    experiment: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "version": number,
        "created_at": created_at,
        "verification_status": verification_status,
        "files": [
            {
                "path": entry["path"],
                "sha256": entry["sha256"],
                "bytes": entry["bytes"],
                "media_type": entry["media_type"],
            }
            for entry in prepared_files
        ],
        "experiment": experiment,
    }


def _write_version_files(files_dir: Path, prepared_files: list[dict[str, Any]]) -> None:
    files_dir.mkdir(parents=True, exist_ok=True)
    root = files_dir.resolve()
    for entry in prepared_files:
        target = files_dir / entry["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            parent_resolved = target.parent.resolve()
        except OSError as exc:
            raise DomainError(
                f"cannot resolve artifact path {entry['path']}: {exc}"
            ) from exc
        if not parent_resolved.is_relative_to(root):
            raise DomainError(
                f"artifact file path escapes version directory: {entry['path']}"
            )
        try:
            with target.open("wb") as fh:
                fh.write(entry["data"])
        except OSError as exc:
            raise DomainError(
                f"cannot write artifact file {entry['path']}: {exc}"
            ) from exc


def _next_free_version(directory: Path, versions: list[dict[str, Any]]) -> int:
    number = max(int(entry["version"]) for entry in versions) + 1
    versions_root = directory / "versions"
    while (versions_root / str(number)).exists():
        number += 1
    return number


def _create_new_artifact(
    store: VaultStore, manifest: dict[str, Any], prepared_files: list[dict[str, Any]]
) -> None:
    artifacts_root = Path(store.config.artifacts_dir)
    try:
        artifacts_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DomainError(f"cannot create artifacts directory: {exc}") from exc
    artifact_id = manifest["id"]
    final_dir = artifacts_root / artifact_id
    staging = artifacts_root / f".staging-{artifact_id}-{uuid.uuid4().hex}"
    try:
        files_dir = staging / "versions" / "1" / "files"
        _write_version_files(files_dir, prepared_files)
        _write_manifest_atomic(staging, manifest)
        os.rename(staging, final_dir)
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        if isinstance(exc, (UsageError, DomainError)):
            raise
        if isinstance(exc, OSError):
            raise DomainError(
                f"failed to create artifact {artifact_id}: {exc}"
            ) from exc
        raise


def _append_version_atomic(
    store: VaultStore,
    manifest: dict[str, Any],
    artifact_id: str,
    version_number: int,
    prepared_files: list[dict[str, Any]],
) -> None:
    directory = artifact_dir(store, artifact_id)
    versions_root = directory / "versions"
    try:
        versions_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DomainError(
            f"cannot prepare versions directory for {artifact_id}: {exc}"
        ) from exc
    staging = versions_root / f".staging-{uuid.uuid4().hex}"
    target = versions_root / str(version_number)
    renamed = False
    try:
        _write_version_files(staging / "files", prepared_files)
        os.rename(staging, target)
        renamed = True
        _write_manifest_atomic(directory, manifest)
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        if renamed:
            shutil.rmtree(target, ignore_errors=True)
        if isinstance(exc, (UsageError, DomainError)):
            raise
        if isinstance(exc, OSError):
            raise DomainError(
                f"failed to append version {version_number} to artifact {artifact_id}: {exc}"
            ) from exc
        raise


# ---------- public API ----------


def create_artifact(
    store: VaultStore,
    *,
    type: str,
    title: str,
    files: list[tuple[str, bytes | str]],
    source_memory_ids: list[str] | None = None,
    renderer: str | None = None,
    version_of: str | None = None,
    entry_command: list[str] | None = None,
    inputs: list[str] | None = None,
    outputs: list[str] | None = None,
    actor: str = "agent",
) -> dict[str, Any]:
    """Atomically create an artifact or append an immutable version; return the manifest."""
    del actor  # audit records are appended by the CLI layer
    artifact_type = _normalize_artifact_type(type)
    clean_title = _normalize_title(title)
    prepared = _normalize_files(files)
    if renderer is not None:
        clean_renderer = _normalize_renderer(renderer)
    else:
        clean_renderer = artifact_type if artifact_type in BUILTIN_TYPES else "generic"
    experiment = _build_experiment(
        artifact_type, entry_command, inputs, outputs, prepared
    )
    if experiment is not None:
        prepared = _include_input_files(prepared, experiment["inputs"])
        for entry in prepared:
            experiment["initial_checksums"].setdefault(entry["path"], entry["sha256"])
    timestamp = now_iso()

    if version_of is not None:
        existing = load_manifest(store, version_of)
        if existing["type"] != artifact_type:
            raise UsageError(
                f"artifact type mismatch for {version_of}: "
                f"existing type is {existing['type']}, got {artifact_type}"
            )
        if source_memory_ids:
            sources = _validate_sources(store, source_memory_ids)
        else:
            sources = _validate_sources(store, existing["source_memory_ids"])
        verification = _verification_for_sources(store, sources)
        manifest = copy.deepcopy(existing)
        manifest["title"] = clean_title
        if renderer is not None:
            manifest["renderer"] = clean_renderer
        manifest["source_memory_ids"] = sources
        manifest["updated_at"] = timestamp
        directory = artifact_dir(store, version_of)
        next_version = _next_free_version(directory, manifest["versions"])
        version_entry = _version_entry(
            next_version, timestamp, verification, prepared, experiment
        )
        manifest["versions"].append(version_entry)
        _append_version_atomic(store, manifest, version_of, next_version, prepared)
        return copy.deepcopy(manifest)

    sources = _validate_sources(store, source_memory_ids)
    verification = _verification_for_sources(store, sources)
    artifact_id = new_id("art_")
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "id": artifact_id,
        "title": clean_title,
        "type": artifact_type,
        "renderer": clean_renderer,
        "source_memory_ids": sources,
        "created_at": timestamp,
        "updated_at": timestamp,
        "versions": [_version_entry(1, timestamp, verification, prepared, experiment)],
    }
    _create_new_artifact(store, manifest, prepared)
    return copy.deepcopy(manifest)


def list_artifacts(
    store: VaultStore,
    *,
    type: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    """Return artifact metadata summaries without reading file bodies."""
    artifacts_root = Path(store.config.artifacts_dir)
    if not artifacts_root.is_dir():
        return []
    type_filter = None
    if type is not None:
        if not isinstance(type, str) or not type.strip():
            raise UsageError("type filter must be non-empty")
        type_filter = _normalize_artifact_type(type)
    normalized_query = (
        " ".join(str(query).split()).casefold() if query is not None else ""
    )
    tokens = [token for token in normalized_query.split(" ") if token]
    try:
        children = sorted(artifacts_root.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        raise DomainError(f"cannot list artifacts: {exc}") from exc
    summaries: list[dict[str, Any]] = []
    for child in children:
        if not child.is_dir() or not valid_id(child.name, "art_"):
            continue
        manifest = load_manifest(store, child.name)
        if type_filter is not None and manifest["type"] != type_filter:
            continue
        if tokens:
            haystack = _metadata_haystack(manifest)
            if not all(token in haystack for token in tokens):
                continue
        latest = max(manifest["versions"], key=lambda entry: int(entry["version"]))
        summaries.append(
            {
                "id": manifest["id"],
                "title": manifest["title"],
                "type": manifest["type"],
                "renderer": manifest["renderer"],
                "source_memory_ids": list(manifest["source_memory_ids"]),
                "created_at": manifest["created_at"],
                "updated_at": manifest["updated_at"],
                "version": int(latest["version"]),
                "latest_version": int(latest["version"]),
                "version_count": len(manifest["versions"]),
                "verification_status": latest["verification_status"],
            }
        )
    return summaries


def _metadata_haystack(manifest: dict[str, Any]) -> str:
    parts: list[str] = [
        str(manifest.get("id", "")),
        str(manifest.get("title", "")),
        str(manifest.get("type", "")),
        str(manifest.get("renderer", "")),
        str(manifest.get("created_at", "")),
        str(manifest.get("updated_at", "")),
    ]
    parts.extend(str(item) for item in manifest.get("source_memory_ids") or [])
    for version in manifest.get("versions") or []:
        parts.append(str(version.get("verification_status", "")))
        for item in version.get("files") or []:
            if isinstance(item, dict):
                parts.append(str(item.get("path", "")))
                parts.append(str(item.get("media_type", "")))
    return " ".join(parts).casefold()


def show_artifact(
    store: VaultStore, artifact_id: str, *, version: int | None = None
) -> dict[str, Any]:
    """Return manifest metadata (no file bodies); default latest version."""
    manifest = load_manifest(store, artifact_id)
    selected = resolve_version(manifest, version, artifact_id=artifact_id)
    latest = max(manifest["versions"], key=lambda entry: int(entry["version"]))
    result = copy.deepcopy(manifest)
    result["version"] = int(selected["version"])
    result["latest_version"] = int(latest["version"])
    result["selected_version"] = copy.deepcopy(selected)
    return result


def _resolve_file(
    store: VaultStore,
    artifact_id: str,
    manifest: dict[str, Any],
    selected: dict[str, Any],
    file_path: str,
) -> tuple[Path, dict[str, Any]]:
    try:
        rel = _normalize_rel_path(file_path, field="artifact file path")
    except UsageError as exc:
        raise DomainError(str(exc)) from exc
    entry: dict[str, Any] | None = None
    for item in selected.get("files") or []:
        if item.get("path") == rel:
            entry = item
            break
    if entry is None:
        raise DomainError(
            f"file not found in artifact {artifact_id} "
            f"version {selected['version']}: {file_path!r}"
        )
    number = int(selected["version"])
    files_root = version_dir(store, artifact_id, number) / "files"
    try:
        root = files_root.resolve(strict=True)
    except OSError as exc:
        raise DomainError(
            f"artifact files directory missing for {artifact_id} version {number}"
        ) from exc
    candidate = files_root / rel
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise DomainError(
            f"artifact file missing for {artifact_id} version {number}: {rel}"
        ) from exc
    if not resolved.is_relative_to(root) or resolved == root:
        raise DomainError(f"artifact file path escapes artifact directory: {rel}")
    if not resolved.is_file():
        raise DomainError(f"artifact file is not a regular file: {rel}")
    return resolved, entry


def artifact_file_path(
    store: VaultStore,
    artifact_id: str,
    file_path: str,
    *,
    version: int | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Return the safe on-disk path and manifest file entry for one artifact file."""
    manifest = load_manifest(store, artifact_id)
    selected = resolve_version(manifest, version, artifact_id=artifact_id)
    return _resolve_file(store, artifact_id, manifest, selected, file_path)


def open_artifact(
    store: VaultStore,
    artifact_id: str,
    file_path: str,
    *,
    version: int | None = None,
) -> dict[str, Any]:
    """Return {"path", "version", "bytes", "encoding", "content"} for one file."""
    manifest = load_manifest(store, artifact_id)
    selected = resolve_version(manifest, version, artifact_id=artifact_id)
    resolved, entry = _resolve_file(store, artifact_id, manifest, selected, file_path)
    try:
        data = resolved.read_bytes()
    except OSError as exc:
        raise DomainError(
            f"cannot read artifact file {entry['path']} for {artifact_id}: {exc}"
        ) from exc
    try:
        content = data.decode("utf-8")
        encoding = "utf-8"
    except UnicodeDecodeError:
        content = base64.b64encode(data).decode("ascii")
        encoding = "base64"
    return {
        "path": entry["path"],
        "version": int(selected["version"]),
        "bytes": len(data),
        "encoding": encoding,
        "content": content,
    }
