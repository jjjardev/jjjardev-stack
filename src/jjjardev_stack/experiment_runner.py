"""Main-owned experiment execution and run records."""

from __future__ import annotations

from typing import Any

from .vaults import VaultStore


def run_artifact(store: VaultStore, artifact_id: str, *, version: int | None = None) -> dict[str, Any]:
    raise NotImplementedError
