"""Read-only workspace orientation summary for `jds status`."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from . import __version__
from .audit import read_audit
from .config import Config
from .docs import docs_drift_warnings, workspace_docs_version
from .errors import StackError
from .lock import lock_busy
from .models import parse_iso
from .vaults import VaultStore


def build_status(config: Config, store: VaultStore) -> dict[str, Any]:
    root = config.root
    docs_warn = docs_drift_warnings(root)
    handoff_summary = None
    handoff_error = None
    stale: list[str] = []
    try:
        from . import handoff

        record = handoff.validate_handoff(store)
        handoff_summary = {
            "task": record.get("task"),
            "next_action": record.get("next_action"),
            "gate": record.get("gate"),
            "updated_at": record.get("updated_at"),
        }
        cutoff = datetime.now(UTC) - timedelta(days=30)
        for entry in record.get("memories") or []:
            card = handoff.get_memory(store, entry["id"])
            if card.get("verification") != "asserted":
                continue
            try:
                updated = parse_iso(str(card.get("updated_at") or ""))
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=UTC)
            except (TypeError, ValueError):
                continue
            if updated <= cutoff:
                stale.append(entry["id"])
    except StackError as exc:
        handoff_error = str(exc)

    recent = []
    for record in read_audit(root, tail=5):
        details = record.get("details") or {}
        recent.append(
            {
                "timestamp": record.get("timestamp"),
                "action": record.get("action"),
                "actor": record.get("actor"),
                "harness": details.get("harness"),
                "session_id": details.get("session_id"),
                "target_ids": record.get("target_ids", []),
            }
        )

    from . import webapp

    viewer = webapp.read_serve_status(config)
    return {
        "workspace": str(root),
        "version": __version__,
        "docs": {
            "version": workspace_docs_version(root),
            "drift": docs_warn,
        },
        "handoff": handoff_summary,
        "handoff_error": handoff_error,
        "stale_handoff_cards": stale,
        "recent_activity": recent,
        "lock_busy": lock_busy(root),
        "viewer": viewer,
    }
