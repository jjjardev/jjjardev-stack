"""Shared value rules: timestamps, memory cards, and card validation."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from .errors import UsageError

HEADLINE_MAX_WORDS = 12
HEADLINE_MAX_CHARS = 96
ABSTRACT_MAX_WORDS = 40
ABSTRACT_MAX_CHARS = 260
TAG_MAX_COUNT = 6
TAG_MAX_CHARS = 24
PROJECT_MAX_CHARS = 40
HANDOFF_MAX_ENTRIES = 5

CARD_FIELDS = (
    "id",
    "type",
    "headline",
    "abstract",
    "tags",
    "project",
    "importance",
    "confidence",
    "verification",
    "status",
    "updated_at",
    "expires_at",
    "link_count",
)


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_iso_precise() -> str:
    """UTC ISO timestamp with microseconds for compare-and-swap tokens."""
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)


def normalize_tags(tags: list[str] | tuple[str, ...] | None) -> list[str]:
    out: list[str] = []
    for raw in tags or []:
        tag = " ".join(str(raw).strip().lower().split())
        if not tag:
            continue
        if len(tag) > TAG_MAX_CHARS:
            raise UsageError(f"tag exceeds {TAG_MAX_CHARS} characters: {tag[:40]}")
        if tag not in out:
            out.append(tag)
    if len(out) > TAG_MAX_COUNT:
        raise UsageError(f"at most {TAG_MAX_COUNT} tags are allowed")
    return out


def _word_count(text: str) -> int:
    return len(text.split())


def validate_card_fields(
    headline: str,
    abstract: str,
    tags: list[str] | tuple[str, ...] | None = None,
    project: str | None = None,
) -> list[str]:
    """Validate card text; return normalized tags. Raise UsageError on violation."""
    if not isinstance(headline, str) or not headline.strip():
        raise UsageError("headline is required")
    if not isinstance(abstract, str) or not abstract.strip():
        raise UsageError("abstract is required")
    headline = headline.strip()
    abstract = abstract.strip()
    if _word_count(headline) > HEADLINE_MAX_WORDS:
        raise UsageError(f"headline exceeds {HEADLINE_MAX_WORDS} words")
    if len(headline) > HEADLINE_MAX_CHARS:
        raise UsageError(f"headline exceeds {HEADLINE_MAX_CHARS} characters")
    if _word_count(abstract) > ABSTRACT_MAX_WORDS:
        raise UsageError(f"abstract exceeds {ABSTRACT_MAX_WORDS} words")
    if len(abstract) > ABSTRACT_MAX_CHARS:
        raise UsageError(f"abstract exceeds {ABSTRACT_MAX_CHARS} characters")
    if project is not None:
        if not isinstance(project, str):
            raise UsageError("project must be a string")
        project = project.strip()
        if len(project) > PROJECT_MAX_CHARS:
            raise UsageError(f"project exceeds {PROJECT_MAX_CHARS} characters")
    return normalize_tags(tags)


def card_from_memory(row: dict, *, link_count: int = 0) -> dict:
    """Project a stored memory dict onto the public memory-card surface."""
    card = {
        "id": row["id"],
        "type": row["type"],
        "headline": row["headline"],
        "abstract": row["abstract"],
        "tags": list(row.get("tags") or []),
        "project": row.get("project"),
        "importance": row.get("importance", 0.5),
        "confidence": row.get("confidence", 0.5),
        "verification": row.get("verification", "unverified"),
        "status": row.get("status", "active"),
        "updated_at": row.get("updated_at"),
        "link_count": int(link_count or 0),
    }
    if row.get("expires_at") is not None:
        card["expires_at"] = row.get("expires_at")
    return card


_SAFE_TAG = re.compile(r"[^a-z0-9 _\-]+")


def clean_tag_text(value: str) -> str:
    return _SAFE_TAG.sub("", value.strip().lower())
