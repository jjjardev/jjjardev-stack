"""Typed, versioned memory graph and bounded activation.

DELEGATED MODULE — implement against the frozen spec and the shared VaultStore.
"""

from __future__ import annotations

from typing import Any

from .vaults import VaultStore

RELATIONS = {
    "derived_from", "supports", "contradicts", "refines", "part_of",
    "about", "temporal_next", "mentions", "supersedes", "superseded_by",
}


def add_edge(
    store: VaultStore,
    src_id: str,
    dst_id: str,
    relation: str,
    weight: float = 1.0,
    evidence_id: str | None = None,
) -> dict[str, Any]:
    """Create or version an edge; raise DomainError for a missing endpoint; audit."""
    raise NotImplementedError


def unlink_edge(store: VaultStore, edge_id: str) -> dict[str, Any]:
    """Deactivate the active edge; raise DomainError for unknown/inactive; audit."""
    raise NotImplementedError


def links(store: VaultStore, memory_id: str, *, active_only: bool = True) -> list[dict[str, Any]]:
    """Return edge records touching memory_id."""
    raise NotImplementedError


def link_count(store: VaultStore, memory_id: str) -> int:
    """Count active edges touching memory_id."""
    raise NotImplementedError


def activate(
    store: VaultStore,
    seed_scores: dict[str, float],
    *,
    max_hops: int = 2,
    decay: float = 0.5,
    max_nodes: int = 50,
) -> dict[str, float]:
    """Bounded weighted spreading activation over active edges."""
    raise NotImplementedError
