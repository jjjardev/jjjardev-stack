"""Memory lifecycle: creation defaults, cards, consolidation, supersession.

Implements spec sections 2.11, 3.2, and 3.3 with decisions D18-D20, D25-D26,
D46-D47, D55, D60-D63, and D70-D73.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from . import graph
from .audit import append_audit
from .errors import DomainError, UsageError
from .ids import PREFIX_TO_TYPE, TYPE_TO_PREFIX, VAULT_TYPES, new_id
from .models import (
    card_from_memory,
    normalize_tags,
    now_iso,
    parse_iso,
    validate_card_fields,
)
from .security import redact_text
from .vaults import VaultStore, body_hash

_CREATE_VAULTS = ("short_term", "long_term", "temporary")
_UPDATE_FIELDS = ("headline", "abstract", "body", "importance", "pinned")


# ---------- internal helpers ----------


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC).replace(microsecond=0)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def _format_iso(value: datetime) -> str:
    return (
        value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )


def _find_memory(
    store: VaultStore, memory_id: Any
) -> tuple[str, dict[str, Any]] | None:
    """Resolve a prefixed memory ID directly to its vault.

    Mirrors VaultStore.get_memory_any without relying on ids.valid_id, whose
    fixed 30-character check rejects the 29/31-character st_/lt_/dist_ IDs.
    """
    if not isinstance(memory_id, str):
        return None
    for prefix, vault in PREFIX_TO_TYPE.items():
        if memory_id.startswith(prefix):
            row = store.get_memory(vault, memory_id)
            return (vault, row) if row is not None else None
    return None


def _audit(
    store: VaultStore,
    actor: str,
    action: str,
    target_ids: list[str] | tuple[str, ...] = (),
    details: dict[str, Any] | None = None,
) -> None:
    append_audit(
        store.config.root,
        actor=actor,
        action=action,
        target_ids=list(target_ids),
        details=details or {},
    )


def _validate_card(
    headline: Any,
    abstract: Any,
    tags: Any,
    project: Any,
) -> tuple[str, str, list[str], str | None]:
    """Validate card metadata; return stripped text, normalized tags, and project."""
    if not isinstance(headline, str):
        raise UsageError("headline must be a string")
    if not isinstance(abstract, str):
        raise UsageError("abstract must be a string")
    if tags is not None:
        if isinstance(tags, (str, bytes)) or not isinstance(tags, (list, tuple)):
            raise UsageError("tags must be a list of strings")
        if any(not isinstance(tag, str) for tag in tags):
            raise UsageError("tags must be a list of strings")
    if project is not None and not isinstance(project, str):
        raise UsageError("project must be a string")
    clean_headline = headline.strip()
    clean_abstract = abstract.strip()
    clean_project = project.strip() if isinstance(project, str) else None
    if clean_project == "":
        clean_project = None
    normalized_tags = validate_card_fields(
        clean_headline, clean_abstract, tags, clean_project
    )
    return clean_headline, clean_abstract, normalized_tags, clean_project


def _validate_body(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise UsageError("body must be a string")
    return value


def _coerce_unit(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise UsageError(f"{name} must be a number between 0 and 1")
    out = float(value)
    if not math.isfinite(out) or out < 0.0 or out > 1.0:
        raise UsageError(f"{name} must be between 0.0 and 1.0")
    return out


def _coerce_pinned(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise UsageError("pinned must be a boolean")


def _coerce_ttl(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise UsageError("ttl_hours must be a positive number")
    out = float(value)
    if not math.isfinite(out) or out <= 0:
        raise UsageError("ttl_hours must be a positive number")
    return out


def _default_ttl_hours(store: VaultStore) -> float:
    raw = store.config.get("lifecycle", "temporary_ttl_hours", 24)
    return _coerce_ttl(raw)


def _parse_expires(value: Any) -> str:
    if not isinstance(value, str):
        raise UsageError("expires_at must be an ISO 8601 timestamp string")
    try:
        parsed = parse_iso(value)
    except ValueError as exc:
        raise UsageError(
            f"expires_at is not a valid ISO 8601 timestamp: {value}"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return _format_iso(parsed)


def _coerce_claim_ids(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise UsageError("from_claim_ids must be a list of distilled claim IDs")
    out: list[str] = []
    for raw in value:
        if not isinstance(raw, str) or not raw.strip():
            raise UsageError("from_claim_ids entries must be non-empty strings")
        claim_id = raw.strip()
        if claim_id not in out:
            out.append(claim_id)
    return out


def _require_verified_claims(store: VaultStore, claim_ids: list[str]) -> None:
    """D20/D29/D61: research_fact requires at least one verified distilled claim."""
    if not claim_ids:
        raise DomainError(
            "long_term research_fact requires at least one verified --from-claim distilled claim"
        )
    for claim_id in claim_ids:
        found = _find_memory(store, claim_id)
        if found is None:
            raise DomainError(f"claim not found: {claim_id}")
        vault, row = found
        if vault != "distilled":
            raise DomainError(f"not a distilled claim: {claim_id}")
        if row.get("verification") != "verified":
            raise DomainError(
                f"claim {claim_id} is not verified (verification={row.get('verification')})"
            )


def _insert_record(
    store: VaultStore,
    vault_type: str,
    *,
    headline: str,
    abstract: str,
    body: str,
    tags: list[str],
    project: str | None,
    importance: float,
    confidence: float,
    verification: str,
    status: str,
    created_at: str,
    updated_at: str,
    expires_at: str | None = None,
    pinned: bool = False,
    kind: str | None = None,
    task_id: str | None = None,
    supersedes_id: str | None = None,
) -> str:
    memory_id = new_id(TYPE_TO_PREFIX[vault_type])
    headline = redact_text(headline)
    abstract = redact_text(abstract)
    body = redact_text(body)
    row = {
        "id": memory_id,
        "type": vault_type,
        "schema_version": 1,
        "headline": headline,
        "abstract": abstract,
        "body": body,
        "tags": list(tags),
        "project": project,
        "importance": importance,
        "confidence": confidence,
        "verification": verification,
        "status": status,
        "created_at": created_at,
        "updated_at": updated_at,
        "expires_at": expires_at,
        "retrieval_count": 0,
        "last_accessed_at": None,
        "pinned": int(pinned),
        "body_hash": body_hash(body),
    }
    if vault_type == "short_term":
        type_row: dict[str, Any] = {"promoted_to": None}
    elif vault_type == "long_term":
        type_row = {"kind": kind, "supersedes_id": supersedes_id}
    elif vault_type == "temporary":
        type_row = {"task_id": task_id}
    else:
        raise ValueError(f"unsupported memory vault: {vault_type}")
    store.insert_memory(vault_type, row, type_row)
    return memory_id


def _deactivate_incident_edges(store: VaultStore, memory_id: str, now_str: str) -> int:
    """Deactivate active incident edges; inactive history stays stored (D55)."""
    cursor = store.conn.execute(
        "UPDATE graph.edges SET active=0, updated_at=? "
        "WHERE active=1 AND (src_id=? OR dst_id=?)",
        (now_str, memory_id, memory_id),
    )
    store.conn.execute("DELETE FROM graph.nodes WHERE memory_id=?", (memory_id,))
    return int(cursor.rowcount or 0)


# ---------- public API ----------


def create_memory(
    store: VaultStore,
    vault_type: str,
    fields: dict[str, Any],
    *,
    actor: str = "agent",
) -> dict[str, Any]:
    """Create short_term, long_term (research_fact), or temporary memory."""
    if vault_type not in _CREATE_VAULTS:
        raise UsageError(
            f"memory add supports only {', '.join(_CREATE_VAULTS)}; got {vault_type!r}"
        )
    if not isinstance(fields, dict):
        raise UsageError("memory fields must be a mapping")

    headline, abstract, tags, project = _validate_card(
        fields.get("headline"),
        fields.get("abstract"),
        fields.get("tags"),
        fields.get("project"),
    )
    body = _validate_body(fields.get("body"))
    now_dt = _utc_now()
    now_str = _format_iso(now_dt)
    expires_at: str | None = None
    task_id: str | None = None
    pinned = False
    kind: str | None = None
    claim_ids: list[str] = []
    importance_raw = fields.get("importance")
    confidence_raw = fields.get("confidence")

    if vault_type == "short_term":
        verification = "asserted"
        importance = (
            _coerce_unit(importance_raw, "importance")
            if importance_raw is not None
            else 0.5
        )
        confidence = (
            _coerce_unit(confidence_raw, "confidence")
            if confidence_raw is not None
            else 0.5
        )
        if fields.get("pinned") is not None:
            pinned = _coerce_pinned(fields["pinned"])
        if fields.get("expires_at") is not None or fields.get("ttl_hours") is not None:
            raise UsageError("expires_at/ttl_hours apply only to temporary memory")
        if fields.get("kind") is not None:
            raise UsageError("kind applies only to long_term memory")
        if fields.get("task_id") is not None:
            raise UsageError("task_id applies only to temporary memory")
        if _coerce_claim_ids(fields.get("from_claim_ids")):
            raise UsageError(
                "from_claim_ids applies only to long_term research_fact memory"
            )
    elif vault_type == "temporary":
        verification = "not_applicable"
        importance = (
            _coerce_unit(importance_raw, "importance")
            if importance_raw is not None
            else 0.2
        )
        confidence = (
            _coerce_unit(confidence_raw, "confidence")
            if confidence_raw is not None
            else 0.2
        )
        if fields.get("pinned") is not None and _coerce_pinned(fields["pinned"]):
            raise UsageError("pinned applies only to short_term memory")
        if fields.get("expires_at") is not None:
            expires_at = _parse_expires(fields["expires_at"])
        else:
            ttl_raw = fields.get("ttl_hours")
            ttl = (
                _coerce_ttl(ttl_raw)
                if ttl_raw is not None
                else _default_ttl_hours(store)
            )
            expires_at = _format_iso(now_dt + timedelta(hours=ttl))
        if fields.get("task_id") is not None:
            if not isinstance(fields["task_id"], str):
                raise UsageError("task_id must be a string")
            task_id = fields["task_id"].strip() or None
        if fields.get("kind") is not None:
            raise UsageError("kind applies only to long_term memory")
        if _coerce_claim_ids(fields.get("from_claim_ids")):
            raise UsageError(
                "from_claim_ids applies only to long_term research_fact memory"
            )
    else:  # long_term
        kind_raw = fields.get("kind")
        if kind_raw is None:
            kind_raw = "research_fact"
        if kind_raw not in ("research_fact", "personal_memory"):
            raise UsageError(f"unknown long_term kind: {kind_raw!r}")
        if kind_raw == "personal_memory":
            # D73: personal_memory is only created by consolidation or supersession.
            raise UsageError(
                "personal_memory is created only by consolidation or supersession; "
                "--from-claim is rejected"
            )
        kind = "research_fact"
        claim_ids = _coerce_claim_ids(fields.get("from_claim_ids"))
        _require_verified_claims(store, claim_ids)
        verification = "verified"
        importance = (
            _coerce_unit(importance_raw, "importance")
            if importance_raw is not None
            else 0.5
        )
        confidence = (
            _coerce_unit(confidence_raw, "confidence")
            if confidence_raw is not None
            else 0.5
        )
        if fields.get("pinned") is not None and _coerce_pinned(fields["pinned"]):
            raise UsageError("pinned applies only to short_term memory")
        if fields.get("expires_at") is not None or fields.get("ttl_hours") is not None:
            raise UsageError("expires_at/ttl_hours apply only to temporary memory")
        if fields.get("task_id") is not None:
            raise UsageError("task_id applies only to temporary memory")

    with store.transaction():
        memory_id = _insert_record(
            store,
            vault_type,
            headline=headline,
            abstract=abstract,
            body=body,
            tags=tags,
            project=project,
            importance=importance,
            confidence=confidence,
            verification=verification,
            status="active",
            created_at=now_str,
            updated_at=now_str,
            expires_at=expires_at,
            pinned=pinned,
            kind=kind,
            task_id=task_id,
        )
        for claim_id in claim_ids:
            graph.add_edge(store, memory_id, claim_id, "derived_from")

    details: dict[str, Any] = {"vault_type": vault_type}
    if kind is not None:
        details["kind"] = kind
    if claim_ids:
        details["from_claim_ids"] = list(claim_ids)
    _audit(store, actor, "memory.create", [memory_id], details)
    return get_memory(store, memory_id)


def get_memory(
    store: VaultStore, memory_id: str, *, with_body: bool = False
) -> dict[str, Any]:
    """Return a card-like record (body omitted unless with_body) with link_count."""
    found = _find_memory(store, memory_id)
    if found is None:
        raise DomainError(f"memory not found: {memory_id}")
    _, row = found
    card = card_from_memory(row, link_count=graph.link_count(store, memory_id))
    if with_body:
        card["body"] = row.get("body", "")
    return card


def _redact_field(value: Any) -> Any:
    return redact_text(value) if isinstance(value, str) else value


def _default_visible(vault: str, row: dict[str, Any], now_dt: datetime) -> bool:
    """Return whether a record appears in default list/search views."""
    if row.get("status") != "active":
        return False
    if vault == "temporary":
        expires_at = row.get("expires_at")
        if expires_at:
            try:
                if parse_iso(str(expires_at)) <= now_dt:
                    return False
            except (ValueError, TypeError):
                pass
    return True


def list_memories(
    store: VaultStore,
    *,
    vault_type: str | None = None,
    tag: str | None = None,
    project: str | None = None,
    include_inactive: bool = False,
    limit: int | None = None,
    offset: int = 0,
    stale_days: int | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return memory cards, optionally filtered, paginated, or stale-filtered.

    Default visibility matches default search: active records only (promoted,
    archived, superseded, and expired records are hidden unless include_inactive).
    """
    if vault_type is not None and vault_type not in VAULT_TYPES:
        raise UsageError(f"unknown memory type: {vault_type}")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise UsageError("limit must be an integer")
        if limit < 0:
            raise UsageError("limit must be a non-negative integer")
    if isinstance(offset, bool) or not isinstance(offset, int):
        raise UsageError("offset must be an integer")
    if offset < 0:
        raise UsageError("offset must be a non-negative integer")
    if stale_days is not None:
        if isinstance(stale_days, bool) or not isinstance(stale_days, int):
            raise UsageError("stale-days must be an integer")
        if stale_days < 0:
            raise UsageError("stale-days must be a non-negative integer")
    tag_filter: str | None = None
    if tag is not None:
        normalized = normalize_tags([tag])
        if not normalized:
            return []
        tag_filter = normalized[0]
    project_filter: str | None = None
    if project is not None:
        if not isinstance(project, str):
            raise UsageError("project must be a string")
        project_filter = project.strip()

    now_dt = _utc_now(now)
    stale_cutoff: datetime | None = None
    if stale_days is not None:
        stale_cutoff = now_dt - timedelta(days=stale_days)

    vaults = [vault_type] if vault_type is not None else list(VAULT_TYPES)
    rows: list[tuple[str, dict[str, Any]]] = []
    for vault in vaults:
        for row in store.list_memories(vault):
            rows.append((vault, row))
    rows.sort(key=lambda item: (item[1].get("created_at") or "", item[1]["id"]))

    cards: list[dict[str, Any]] = []
    for vault, row in rows:
        if not include_inactive and not _default_visible(vault, row, now_dt):
            continue
        if tag_filter is not None and tag_filter not in (row.get("tags") or []):
            continue
        if project is not None and row.get("project") != project_filter:
            continue
        if stale_cutoff is not None:
            if row.get("verification") != "asserted":
                continue
            try:
                updated = parse_iso(str(row.get("updated_at") or ""))
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=UTC)
            except (ValueError, TypeError):
                continue
            if updated > stale_cutoff:
                continue
        cards.append(
            card_from_memory(row, link_count=graph.link_count(store, row["id"]))
        )
    if offset:
        cards = cards[offset:]
    if limit is not None:
        cards = cards[:limit]
    return cards


def confirm_memory(
    store: VaultStore,
    memory_id: str,
    *,
    actor: str = "agent",
) -> dict[str, Any]:
    """Refresh updated_at on an active asserted short-term or personal memory."""
    found = _find_memory(store, memory_id)
    if found is None:
        raise DomainError(f"memory not found: {memory_id}")
    vault, row = found
    if vault not in ("short_term", "long_term"):
        raise DomainError(f"memory type {vault} does not support confirm: {memory_id}")
    if vault == "long_term" and row.get("kind") != "personal_memory":
        raise DomainError(
            f"memory {memory_id} is a research_fact; confirm applies only to asserted memory"
        )
    status = row.get("status")
    if status != "active":
        raise DomainError(f"memory {memory_id} is {status}, not active")
    now_str = now_iso()
    with store.transaction():
        store.update_memory(vault, memory_id, {"updated_at": now_str})
    _audit(
        store,
        actor,
        "memory.confirm",
        [memory_id],
        {"vault_type": vault, "reviewed_at": now_str},
    )
    return get_memory(store, memory_id)


def update_memory(
    store: VaultStore,
    memory_id: str,
    fields: dict[str, Any],
    *,
    actor: str = "agent",
) -> dict[str, Any]:
    """Update only short_term or temporary memory fields."""
    if not isinstance(fields, dict):
        raise UsageError("memory fields must be a mapping")
    found = _find_memory(store, memory_id)
    if found is None:
        raise DomainError(f"memory not found: {memory_id}")
    vault, row = found
    if vault not in ("short_term", "temporary"):
        raise DomainError(
            f"memory type {vault} does not support field updates: {memory_id}"
        )
    unknown = sorted(set(fields) - set(_UPDATE_FIELDS))
    if unknown:
        raise UsageError(f"unsupported memory update fields: {', '.join(unknown)}")
    # A falsy pinned value means "--pinned not supplied" (the CLI has no unpin
    # flag), so callers may pass every optional key with falsey defaults.
    provided = {
        key: fields[key]
        for key in _UPDATE_FIELDS
        if fields.get(key) is not None
        and not (key == "pinned" and not fields.get("pinned"))
    }
    if not provided:
        raise UsageError("no fields to update")

    updates: dict[str, Any] = {}
    if "headline" in provided or "abstract" in provided:
        headline, abstract, _, _ = _validate_card(
            _redact_field(provided.get("headline", row["headline"])),
            _redact_field(provided.get("abstract", row["abstract"])),
            row.get("tags"),
            row.get("project"),
        )
        if "headline" in provided:
            updates["headline"] = headline
        if "abstract" in provided:
            updates["abstract"] = abstract
    if "body" in provided:
        body = _validate_body(_redact_field(provided["body"]))
        updates["body"] = body
        updates["body_hash"] = body_hash(body)
    if "importance" in provided:
        updates["importance"] = _coerce_unit(provided["importance"], "importance")
    if "pinned" in provided:
        if vault != "short_term":
            raise UsageError("pinned applies only to short_term memory")
        updates["pinned"] = int(_coerce_pinned(provided["pinned"]))
    updates["updated_at"] = now_iso()

    with store.transaction():
        store.update_memory(vault, memory_id, updates)
    _audit(
        store,
        actor,
        "memory.update",
        [memory_id],
        {"fields": sorted(key for key in updates if key != "updated_at")},
    )
    return get_memory(store, memory_id)


def supersede_memory(
    store: VaultStore,
    old_id: str,
    fields: dict[str, Any],
    from_claim_ids: list[str],
    *,
    actor: str = "agent",
) -> dict[str, Any]:
    """Create a long-term successor with inheritance and supersedes edges."""
    if not isinstance(fields, dict):
        raise UsageError("memory fields must be a mapping")
    found = _find_memory(store, old_id)
    if found is None:
        raise DomainError(f"memory not found: {old_id}")
    vault, old = found
    if vault != "long_term":
        raise DomainError(f"only long_term memory can be superseded: {old_id}")
    if old.get("status") != "active":
        raise DomainError(f"memory {old_id} is {old.get('status')}, not active")
    kind = old.get("kind")
    if kind not in ("research_fact", "personal_memory"):
        raise DomainError(f"memory {old_id} has unknown kind: {kind!r}")

    for required in ("headline", "abstract", "body"):
        if fields.get(required) is None:
            raise UsageError(f"{required} is required for supersede")
    supplied_tags = fields.get("tags")
    if supplied_tags is not None and supplied_tags != [] and supplied_tags != ():
        tags_input: Any = supplied_tags
    else:
        tags_input = old.get("tags")
    project_input = fields.get("project")
    if project_input is None:
        project_input = old.get("project")
    headline, abstract, tags, project = _validate_card(
        _redact_field(fields.get("headline")),
        _redact_field(fields.get("abstract")),
        tags_input,
        project_input,
    )
    body = _validate_body(_redact_field(fields.get("body")))
    importance = (
        _coerce_unit(fields["importance"], "importance")
        if fields.get("importance") is not None
        else float(old.get("importance", 0.5))
    )
    confidence = (
        _coerce_unit(fields["confidence"], "confidence")
        if fields.get("confidence") is not None
        else float(old.get("confidence", 0.5))
    )

    claim_ids = _coerce_claim_ids(from_claim_ids)
    if kind == "research_fact":
        _require_verified_claims(store, claim_ids)
        verification = "verified"
    else:  # personal_memory: D73
        if claim_ids:
            raise UsageError("personal_memory cannot cite --from-claim evidence")
        verification = "asserted"

    now_str = now_iso()
    with store.transaction():
        successor_id = _insert_record(
            store,
            "long_term",
            headline=headline,
            abstract=abstract,
            body=body,
            tags=tags,
            project=project,
            importance=importance,
            confidence=confidence,
            verification=verification,
            status="active",
            created_at=now_str,
            updated_at=now_str,
            kind=kind,
            supersedes_id=old_id,
        )
        for claim_id in claim_ids:
            graph.add_edge(store, successor_id, claim_id, "derived_from")
        graph.add_edge(store, successor_id, old_id, "supersedes")
        graph.add_edge(store, old_id, successor_id, "superseded_by")
        store.update_memory(
            "long_term", old_id, {"status": "superseded", "updated_at": now_str}
        )

    details: dict[str, Any] = {"kind": kind, "old_id": old_id, "new_id": successor_id}
    if claim_ids:
        details["from_claim_ids"] = list(claim_ids)
    _audit(store, actor, "memory.supersede", [old_id, successor_id], details)
    return get_memory(store, successor_id)


def delete_memory(
    store: VaultStore, memory_id: str, *, actor: str = "agent"
) -> dict[str, Any]:
    """Delete a memory record and its incident active edges; append audit tombstone."""
    found = _find_memory(store, memory_id)
    if found is None:
        raise DomainError(f"memory not found: {memory_id}")
    vault, _ = found
    now_str = now_iso()
    with store.transaction():
        deactivated = _deactivate_incident_edges(store, memory_id, now_str)
        store.delete_memory(vault, memory_id)
    _audit(
        store,
        actor,
        "memory.delete",
        [memory_id],
        {"tombstone": True, "vault_type": vault, "deactivated_edges": deactivated},
    )
    return {
        "id": memory_id,
        "deleted": True,
        "type": vault,
        "deactivated_edges": deactivated,
    }


def cleanup(store: VaultStore, *, now: datetime | None = None) -> dict[str, Any]:
    """Delete expired temporary memories."""
    now_dt = _utc_now(now)
    expired: list[str] = []
    for row in store.list_memories("temporary"):
        expires_raw = row.get("expires_at")
        if not expires_raw:
            continue
        try:
            expires_dt = parse_iso(expires_raw)
        except ValueError:
            continue
        if expires_dt.tzinfo is None:
            expires_dt = expires_dt.replace(tzinfo=UTC)
        if expires_dt <= now_dt:
            expired.append(row["id"])
    if not expired:
        return {"deleted": [], "count": 0}
    now_str = _format_iso(now_dt)
    with store.transaction():
        for memory_id in expired:
            _deactivate_incident_edges(store, memory_id, now_str)
            store.delete_memory("temporary", memory_id)
    _audit(
        store,
        "agent",
        "memory.cleanup",
        expired,
        {"deleted": list(expired), "count": len(expired)},
    )
    return {"deleted": expired, "count": len(expired)}


def consolidate(
    store: VaultStore,
    *,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Promote or archive short-term memory per section 3.3."""
    now_dt = _utc_now(now)
    now_str = _format_iso(now_dt)
    access_threshold = int(
        store.config.get("lifecycle", "short_term_promote_access_count", 3)
    )
    importance_threshold = float(
        store.config.get("lifecycle", "short_term_promote_importance", 0.7)
    )
    archive_days = int(store.config.get("lifecycle", "short_term_archive_days", 30))

    candidates = store.list_memories("short_term", status="active")
    plan_promote: list[dict[str, Any]] = []
    plan_archive: list[dict[str, Any]] = []
    for row in candidates:
        promote = (
            int(row.get("retrieval_count") or 0) >= access_threshold
            or float(row.get("importance") or 0.0) >= importance_threshold
            or bool(row.get("pinned"))
        )
        if promote:
            plan_promote.append(row)
            continue
        reference_raw = row.get("last_accessed_at") or row.get("created_at")
        if not reference_raw:
            continue
        try:
            reference_dt = parse_iso(reference_raw)
        except ValueError:
            continue
        if reference_dt.tzinfo is None:
            reference_dt = reference_dt.replace(tzinfo=UTC)
        if now_dt - reference_dt > timedelta(days=archive_days):
            plan_archive.append(row)

    if dry_run:
        return {
            "dry_run": True,
            "promoted": [
                {"id": row["id"], "promoted_to": None} for row in plan_promote
            ],
            "archived": [{"id": row["id"]} for row in plan_archive],
        }

    promoted: list[dict[str, Any]] = []
    archived: list[dict[str, Any]] = []
    if plan_promote or plan_archive:
        with store.transaction():
            for row in plan_promote:
                long_term_id = _insert_record(
                    store,
                    "long_term",
                    headline=row["headline"],
                    abstract=row["abstract"],
                    body=row.get("body", ""),
                    tags=list(row.get("tags") or []),
                    project=row.get("project"),
                    importance=float(row.get("importance", 0.5)),
                    confidence=float(row.get("confidence", 0.5)),
                    verification="asserted",
                    status="active",
                    created_at=now_str,
                    updated_at=now_str,
                    kind="personal_memory",
                )
                graph.add_edge(store, long_term_id, row["id"], "derived_from")
                store.update_memory(
                    "short_term",
                    row["id"],
                    {"status": "promoted", "updated_at": now_str},
                    {"promoted_to": long_term_id},
                )
                promoted.append({"id": row["id"], "promoted_to": long_term_id})
            for row in plan_archive:
                store.update_memory(
                    "short_term",
                    row["id"],
                    {"status": "archived", "updated_at": now_str},
                )
                archived.append({"id": row["id"]})
        target_ids: list[str] = []
        for entry in promoted:
            target_ids.extend([entry["id"], entry["promoted_to"]])
        target_ids.extend(entry["id"] for entry in archived)
        _audit(
            store,
            "agent",
            "memory.consolidate",
            target_ids,
            {"dry_run": False, "promoted": promoted, "archived": archived},
        )
    return {"dry_run": False, "promoted": promoted, "archived": archived}
