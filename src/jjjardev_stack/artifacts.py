"""Artifact manifests, versions, renderer metadata, and safe file access.

DELEGATED MODULE — implement against the frozen spec and the shared VaultStore.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .vaults import VaultStore

BUILTIN_TYPES = ("md", "txt", "html", "json", "csv", "svg", "experiment")
GENERIC_TYPES = ("generic",)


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
    raise NotImplementedError


def list_artifacts(
    store: VaultStore,
    *,
    type: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    """Return artifact metadata summaries without reading file bodies."""
    raise NotImplementedError


def show_artifact(store: VaultStore, artifact_id: str, *, version: int | None = None) -> dict[str, Any]:
    """Return manifest metadata (no file bodies); default latest version."""
    raise NotImplementedError


def open_artifact(
    store: VaultStore,
    artifact_id: str,
    file_path: str,
    *,
    version: int | None = None,
) -> dict[str, Any]:
    """Return {"path", "version", "bytes", "encoding", "content"} for one file."""
    raise NotImplementedError


def artifact_dir(store: VaultStore, artifact_id: str) -> Path:
    """Return the artifact directory, validating the artifact ID."""
    raise NotImplementedError
