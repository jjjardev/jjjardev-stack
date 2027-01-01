"""Pointer-only HANDOFF.json schema, validation, and resume packs.

DELEGATED MODULE — implement against the frozen spec and the shared VaultStore.
"""

from __future__ import annotations

from typing import Any

from .vaults import VaultStore


def set_handoff(
    store: VaultStore,
    task: str,
    memories: list[tuple[str, str]],
    *,
    next_action: str | None = None,
    gate: str | None = None,
    actor: str = "agent",
) -> dict[str, Any]:
    """Validate, write HANDOFF.json atomically, return the record."""
    raise NotImplementedError


def show_handoff(store: VaultStore) -> dict[str, Any] | None:
    """Return the current valid handoff record or None when absent."""
    raise NotImplementedError


def validate_handoff(store: VaultStore) -> dict[str, Any]:
    """Return the handoff record; raise DomainError on schema/reference failure."""
    raise NotImplementedError


def resume(store: VaultStore, *, open_n: int = 0) -> dict[str, Any]:
    """Validate first, then return {"handoff", "cards", "opened"}; open_n > 3 is UsageError."""
    raise NotImplementedError
