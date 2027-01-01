"""Research pipeline: discovery, guarded fetching, parsing, reports, claims, audit.

DELEGATED MODULE — implement against the frozen spec, shared VaultStore, and security helpers.
"""

from __future__ import annotations

from typing import Any

from .vaults import VaultStore


def ingest_urls(store: VaultStore, urls: list[str], *, actor: str = "agent") -> dict[str, Any]:
    """Fetch URLs, persist raw snapshots, persist one report, return the report dict."""
    raise NotImplementedError


def discover_query(store: VaultStore, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
    """Return ranked candidate dicts with url/title/provider; raise DomainError on none."""
    raise NotImplementedError


def research_query(
    store: VaultStore,
    query: str,
    *,
    urls: list[str] | None = None,
    candidates_file: str | None = None,
    limit: int | None = None,
    actor: str = "agent",
) -> dict[str, Any]:
    """Resolve candidates (urls, candidates file, providers), ingest, persist report, return it."""
    raise NotImplementedError


def verify_claim(store: VaultStore, raw_id: str, url: str, quote: str) -> dict[str, Any]:
    """Check a quote against a raw snapshot without writing; return {"verified": bool, "reason": str|None}."""
    raise NotImplementedError


def add_claim(
    store: VaultStore,
    raw_id: str,
    url: str,
    quote: str,
    claim: str,
    *,
    section: str | None = None,
    actor: str = "agent",
) -> dict[str, Any]:
    """Create a distilled claim (verified or unverified) with canonical verification state."""
    raise NotImplementedError


def audit_claims(store: VaultStore, *, claim_id: str | None = None, actor: str = "agent") -> dict[str, Any]:
    """Re-verify all or one distilled claim; update canonical states; return counts and claim rows."""
    raise NotImplementedError
