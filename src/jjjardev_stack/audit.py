"""Append-only JSONL audit log."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from .errors import UsageError
from .models import now_iso, parse_iso

_LOCK = threading.Lock()
VALID_ACTORS = {"agent", "user", "system", "web"}
_IDENTITY_MAX = 80


def _clean_identity(value: str) -> str:
    return "".join(ch for ch in value.strip() if ch.isprintable())[:_IDENTITY_MAX]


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
    details_out = dict(details or {})
    harness = _clean_identity(os.environ.get("JDS_AGENT", ""))
    session = _clean_identity(os.environ.get("JDS_SESSION", ""))
    if harness and "harness" not in details_out:
        details_out["harness"] = harness
    if session and "session_id" not in details_out:
        details_out["session_id"] = session
    record = {
        "timestamp": now_iso(),
        "actor": actor if actor in VALID_ACTORS else "system",
        "action": str(action),
        "target_ids": list(target_ids or []),
        "sources": list(sources or []),
        "status": status,
        "error": error,
        "details": details_out,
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
    harness: str | None = None,
    since: str | None = None,
) -> list[dict]:
    since_dt = None
    if since is not None:
        try:
            since_dt = parse_iso(since)
        except (TypeError, ValueError) as exc:
            raise UsageError("--since must be an ISO 8601 timestamp") from exc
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
            if harness:
                rec_harness = str((rec.get("details") or {}).get("harness", ""))
                if rec_harness.lower() != harness.lower():
                    continue
            if since_dt is not None:
                try:
                    rec_dt = parse_iso(str(rec.get("timestamp", "")))
                except (TypeError, ValueError):
                    continue
                if rec_dt < since_dt:
                    continue
            records.append(rec)
    if tail is not None and tail >= 0:
        records = records[-tail:] if tail else []
    return records
