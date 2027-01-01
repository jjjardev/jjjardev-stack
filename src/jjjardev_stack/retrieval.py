"""Hybrid retrieval: FTS5, optional dense or sparse vectors, RRF, graph ranking.

DELEGATED MODULE — implement against the frozen spec and the shared VaultStore.
"""

from __future__ import annotations

from typing import Any

from .vaults import VaultStore


def embed_text(text: str, *, dense_model: str | None = None, dim: int = 256) -> tuple[str, list[float]]:
    """Return (model_name, vector); densely embed when the extra is available, else 256-d FNV-1a sparse hash."""
    raise NotImplementedError


def search(
    store: VaultStore,
    query: str,
    *,
    vault_types: list[str] | None = None,
    tags: list[str] | None = None,
    project: str | None = None,
    limit: int | None = None,
    graph: bool = True,
    seeds: list[str] | None = None,
    update_stats: bool = True,
) -> dict[str, Any]:
    """Return {"query", "retrieval_mode", "graph", "results": [cards with score signals]}."""
    raise NotImplementedError
