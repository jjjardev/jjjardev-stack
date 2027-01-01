"""Memory lifecycle: creation defaults, cards, consolidation, supersession.

DELEGATED MODULE — implement against the frozen spec and the shared VaultStore.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .vaults import VaultStore


def create_memory(
    store: VaultStore,
    vault_type: str,
    fields: dict[str, Any],
    *,
    actor: str = "agent",
) -> dict[str, Any]:
    """Create short_term, long_term (research_fact), or temporary memory."""
    raise NotImplementedError


def get_memory(store: VaultStore, memory_id: str, *, with_body: bool = False) -> dict[str, Any]:
    """Return a card-like record (body omitted unless with_body) with link_count."""
    raise NotImplementedError


def list_memories(
    store: VaultStore,
    *,
    vault_type: str | None = None,
    tag: str | None = None,
    project: str | None = None,
) -> list[dict[str, Any]]:
    """Return memory cards, optionally filtered by vault type, tag, project."""
    raise NotImplementedError


def update_memory(
    store: VaultStore,
    memory_id: str,
    fields: dict[str, Any],
    *,
    actor: str = "agent",
) -> dict[str, Any]:
    """Update only short_term or temporary memory fields."""
    raise NotImplementedError


def supersede_memory(
    store: VaultStore,
    old_id: str,
    fields: dict[str, Any],
    from_claim_ids: list[str],
    *,
    actor: str = "agent",
) -> dict[str, Any]:
    """Create a long-term successor with inheritance and supersedes edges."""
    raise NotImplementedError


def delete_memory(store: VaultStore, memory_id: str, *, actor: str = "agent") -> dict[str, Any]:
    """Delete a memory record and its incident active edges; append audit tombstone."""
    raise NotImplementedError


def cleanup(store: VaultStore, *, now: datetime | None = None) -> dict[str, Any]:
    """Delete expired temporary memories."""
    raise NotImplementedError


def consolidate(
    store: VaultStore,
    *,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Promote or archive short-term memory per section 3.3."""
    raise NotImplementedError
