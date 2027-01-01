"""Pointer-only HANDOFF.json schema, validation, and resume packs.

Implements spec sections 2.8, 3.6, and decisions D9, D26-D27, D36, D37, D58,
D63.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from typing import Any

from .audit import append_audit
from .errors import DomainError, UsageError
from .ids import PREFIX_TO_TYPE
from .memory import get_memory
from .models import HANDOFF_MAX_ENTRIES, now_iso_precise, parse_iso
from .vaults import VaultStore

TASK_MAX_CHARS = 80
WHY_MAX_CHARS = 120
NEXT_ACTION_MAX_CHARS = 160
GATE_MAX_CHARS = 160
MAX_OPEN_BODIES = 3

_ALLOWED_FIELDS = frozenset(
    {"schema_version", "task", "memories", "next_action", "gate", "updated_at"}
)
_REQUIRED_FIELDS = frozenset({"schema_version", "task", "memories", "updated_at"})
_ENTRY_FIELDS = frozenset({"id", "why"})


def _is_single_line(value: str) -> bool:
    return "\n" not in value and "\r" not in value


def _check_text(
    value: Any, field: str, max_chars: int | None, *, required: bool
) -> str:
    if not isinstance(value, str):
        raise UsageError(f"{field} must be a string")
    if not _is_single_line(value):
        raise UsageError(f"{field} must be a single line")
    stripped = value.strip()
    if required and not stripped:
        raise UsageError(f"{field} is required")
    if max_chars is not None and len(stripped) > max_chars:
        raise UsageError(
            f"{field} is {len(stripped)} characters; maximum is {max_chars}"
        )
    return stripped


def _validate_schema(record: Any) -> dict[str, Any]:
    """Validate a handoff pointer record; return a normalized copy or raise UsageError."""
    if not isinstance(record, dict):
        raise UsageError("handoff must be a JSON object")
    unknown = sorted(set(record) - _ALLOWED_FIELDS)
    if unknown:
        raise UsageError(f"unknown handoff fields: {', '.join(unknown)}")
    missing = sorted(_REQUIRED_FIELDS - set(record))
    if missing:
        raise UsageError(f"missing handoff fields: {', '.join(missing)}")

    schema_version = record["schema_version"]
    if (
        isinstance(schema_version, bool)
        or not isinstance(schema_version, int)
        or schema_version != 1
    ):
        raise UsageError("handoff schema_version must be 1")

    task = _check_text(record["task"], "task", TASK_MAX_CHARS, required=True)

    raw_memories = record["memories"]
    if not isinstance(raw_memories, list):
        raise UsageError("memories must be a list")
    if len(raw_memories) > HANDOFF_MAX_ENTRIES:
        raise UsageError(
            f"handoff holds at most {HANDOFF_MAX_ENTRIES} memory entries "
            f"(got {len(raw_memories)})"
        )
    memories: list[dict[str, str]] = []
    for index, item in enumerate(raw_memories):
        if not isinstance(item, dict):
            raise UsageError(f"memories[{index}] must be an object")
        extra = sorted(set(item) - _ENTRY_FIELDS)
        if extra:
            raise UsageError(f"unknown memories[{index}] fields: {', '.join(extra)}")
        if "id" not in item or "why" not in item:
            raise UsageError(f"memories[{index}] requires id and why")
        memory_id = _check_text(
            item["id"], f"memories[{index}].id", None, required=True
        )
        why = _check_text(
            item["why"], f"memories[{index}].why", WHY_MAX_CHARS, required=True
        )
        memories.append({"id": memory_id, "why": why})

    normalized: dict[str, Any] = {
        "schema_version": 1,
        "task": task,
        "memories": memories,
    }
    for optional_field, max_chars in (
        ("next_action", NEXT_ACTION_MAX_CHARS),
        ("gate", GATE_MAX_CHARS),
    ):
        if optional_field in record:
            value = _check_text(
                record[optional_field], optional_field, max_chars, required=False
            )
            if value:
                normalized[optional_field] = value

    updated_at = record["updated_at"]
    if not isinstance(updated_at, str):
        raise UsageError("updated_at must be an ISO 8601 timestamp string")
    try:
        parse_iso(updated_at)
    except ValueError as exc:
        raise UsageError("updated_at must be an ISO 8601 timestamp string") from exc
    normalized["updated_at"] = updated_at
    return normalized


def _find_memory(
    store: VaultStore, memory_id: Any
) -> tuple[str, dict[str, Any]] | None:
    """Resolve a prefixed memory ID directly to its vault (see memory._find_memory)."""
    if not isinstance(memory_id, str):
        return None
    for prefix, vault in PREFIX_TO_TYPE.items():
        if memory_id.startswith(prefix):
            row = store.get_memory(vault, memory_id)
            return (vault, row) if row is not None else None
    return None


def _reference_problem(store: VaultStore, memory_id: str) -> str | None:
    found = _find_memory(store, memory_id)
    if found is None:
        return f"memory {memory_id} is missing"
    vault, row = found
    status = row.get("status")
    if status != "active":
        return f"memory {memory_id} is {status}"
    expires_raw = row.get("expires_at")
    if vault == "temporary" and expires_raw:
        try:
            expires_dt = parse_iso(expires_raw)
        except ValueError:
            return f"memory {memory_id} has an invalid expiry"
        if expires_dt.tzinfo is None:
            expires_dt = expires_dt.replace(tzinfo=UTC)
        if expires_dt <= datetime.now(UTC):
            return f"memory {memory_id} is expired"
    return None


def _check_references(store: VaultStore, record: dict[str, Any]) -> None:
    for item in record["memories"]:
        problem = _reference_problem(store, item["id"])
        if problem is not None:
            raise DomainError(
                f"handoff reference invalid: {problem}; fix with: jds handoff set"
            )


def _read_file(store: VaultStore) -> dict[str, Any] | None:
    path = store.config.handoff_path
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UsageError(f"invalid HANDOFF.json: {exc}") from exc
    return data


def _validate_loaded(store: VaultStore) -> dict[str, Any] | None:
    data = _read_file(store)
    if data is None:
        return None
    record = _validate_schema(data)
    _check_references(store, record)
    return record


def _atomic_write(path: Any, record: dict[str, Any]) -> None:
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(parent), prefix=".HANDOFF.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    try:
        dir_fd = os.open(str(parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass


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
    raw_memories: list[dict[str, str]] = []
    if isinstance(memories, (str, bytes)):
        raise UsageError("memories must be a list of (id, why) pairs")
    for index, entry in enumerate(memories or []):
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            raise UsageError(f"memories[{index}] must be an (id, why) pair")
        memory_id, why = entry
        raw_memories.append({"id": memory_id, "why": why})
    if len(raw_memories) > HANDOFF_MAX_ENTRIES:
        raise UsageError(
            f"handoff holds at most {HANDOFF_MAX_ENTRIES} memory entries "
            f"(got {len(raw_memories)})"
        )
    candidate: dict[str, Any] = {
        "schema_version": 1,
        "task": task,
        "memories": raw_memories,
        "updated_at": now_iso_precise(),
    }
    if next_action is not None:
        candidate["next_action"] = next_action
    if gate is not None:
        candidate["gate"] = gate

    # Schema violations are exit 2 and leave any previous HANDOFF.json intact.
    record = _validate_schema(candidate)
    # Reference failures are exit 1 and also leave the previous file intact.
    _check_references(store, record)

    _atomic_write(store.config.handoff_path, record)
    append_audit(
        store.config.root,
        actor=actor,
        action="handoff.set",
        target_ids=[item["id"] for item in record["memories"]],
        details={"task": record["task"], "gate": record.get("gate")},
    )
    return record


def show_handoff(store: VaultStore) -> dict[str, Any] | None:
    """Return the current valid handoff record or None when absent."""
    return _validate_loaded(store)


def validate_handoff(store: VaultStore) -> dict[str, Any]:
    """Return the handoff record; raise DomainError on schema/reference failure."""
    record = _validate_loaded(store)
    if record is None:
        raise DomainError("no HANDOFF.json found; create one with: jds handoff set")
    return record


def resume(store: VaultStore, *, open_n: int = 0) -> dict[str, Any]:
    """Validate first, then return {"handoff", "cards", "opened"}; open_n > 3 is UsageError."""
    if isinstance(open_n, bool) or not isinstance(open_n, int):
        raise UsageError("--open N must be an integer between 0 and 3")
    if open_n < 0 or open_n > MAX_OPEN_BODIES:
        raise UsageError(
            f"--open N must be between 0 and {MAX_OPEN_BODIES} (got {open_n})"
        )
    handoff = validate_handoff(store)
    cards = [
        get_memory(store, item["id"], with_body=False) for item in handoff["memories"]
    ]
    opened = [
        get_memory(store, item["id"], with_body=True)
        for item in handoff["memories"][:open_n]
    ]
    return {"handoff": handoff, "cards": cards, "opened": opened}
