"""Append-only JSONL audit log."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from .models import now_iso

_LOCK = threading.Lock()
VALID_ACTORS = {"agent", "user", "system", "web"}


def append_audit(
    workspace: Path,
    *,
    actor: str = "agent",
    action: str,
    target_ids: list[str] | tuple[str, ...] = (),
    sources: list[str] | tuple[str, ...] = (),
    status: str = "ok",
    error: str | None = None,
    details: dict | None = None,
) -> dict:
    record = {
        "timestamp": now_iso(),
        "actor": actor if actor in VALID_ACTORS else "system",
        "action": str(action),
        "target_ids": list(target_ids or []),
        "sources": list(sources or []),
        "status": status,
        "error": error,
        "details": details or {},
    }
    path = Path(workspace) / "state" / "audit.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True)
    with _LOCK, path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return record


def read_audit(
    workspace: Path,
    *,
    tail: int | None = None,
    actor: str | None = None,
    action: str | None = None,
    status: str | None = None,
) -> list[dict]:
    path = Path(workspace) / "state" / "audit.jsonl"
    if not path.exists():
        return []
    records: list[dict] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if actor and str(rec.get("actor", "")).lower() != actor.lower():
                continue
            if action and str(rec.get("action", "")).lower() != action.lower():
                continue
            if status and str(rec.get("status", "")).lower() != status.lower():
                continue
            records.append(rec)
    if tail is not None and tail >= 0:
        records = records[-tail:] if tail else []
    return records
