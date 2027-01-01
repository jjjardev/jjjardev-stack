"""Typed, versioned memory graph and bounded activation."""

from __future__ import annotations

import math
from typing import Any

from .audit import append_audit
from .errors import DomainError, UsageError
from .ids import new_id
from .models import now_iso
from .vaults import SCHEMAS, VaultStore

RELATIONS = {
    "derived_from",
    "supports",
    "contradicts",
    "refines",
    "part_of",
    "about",
    "temporal_next",
    "mentions",
    "supersedes",
    "superseded_by",
}

_EDGE_COLUMNS = (
    "id, src_id, dst_id, relation, weight, version, active, evidence_id, "
    "created_at, updated_at"
)


def _edge_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "src_id": row["src_id"],
        "dst_id": row["dst_id"],
        "relation": row["relation"],
        "weight": float(row["weight"]),
        "version": int(row["version"]),
        "active": bool(row["active"]),
        "evidence_id": row["evidence_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _find_vault(store: VaultStore, memory_id: str) -> str | None:
    if not isinstance(memory_id, str) or not memory_id:
        return None
    for vault in SCHEMAS:
        row = store.conn.execute(
            f"SELECT 1 FROM {vault}.memories WHERE id=?", (memory_id,)
        ).fetchone()
        if row is not None:
            return vault
    return None


def add_edge(
    store: VaultStore,
    src_id: str,
    dst_id: str,
    relation: str,
    weight: float = 1.0,
    evidence_id: str | None = None,
) -> dict[str, Any]:
    """Create or version an edge; raise DomainError for a missing endpoint; audit."""
    if not isinstance(relation, str) or relation not in RELATIONS:
        raise UsageError(f"invalid relation: {relation!r}")
    if (
        isinstance(weight, bool)
        or not isinstance(weight, (int, float))
        or not math.isfinite(weight)
        or weight < 0.0
        or weight > 1.0
    ):
        raise UsageError("edge weight must be between 0.0 and 1.0")
    if evidence_id is not None and not isinstance(evidence_id, str):
        raise UsageError("evidence id must be a string")
    evidence = evidence_id or None

    src_vault = _find_vault(store, src_id)
    if src_vault is None:
        raise DomainError(f"cannot link missing memory {src_id}")
    dst_vault = _find_vault(store, dst_id)
    if dst_vault is None:
        raise DomainError(f"cannot link missing memory {dst_id}")

    now = now_iso()
    edge_id = new_id("edge_")
    with store.transaction():
        for mid, vault in ((src_id, src_vault), (dst_id, dst_vault)):
            store.conn.execute(
                "INSERT OR IGNORE INTO graph.nodes(memory_id, vault_type, created_at) "
                "VALUES(?,?,?)",
                (mid, vault, now),
            )
        row = store.conn.execute(
            "SELECT COALESCE(MAX(version), 0) AS v FROM graph.edges "
            "WHERE src_id=? AND relation=? AND dst_id=?",
            (src_id, relation, dst_id),
        ).fetchone()
        version = int(row["v"]) + 1
        store.conn.execute(
            "UPDATE graph.edges SET active=0, updated_at=? "
            "WHERE src_id=? AND relation=? AND dst_id=? AND active=1",
            (now, src_id, relation, dst_id),
        )
        store.conn.execute(
            "INSERT INTO graph.edges(id, src_id, dst_id, relation, weight, version, "
            "active, evidence_id, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                edge_id,
                src_id,
                dst_id,
                relation,
                float(weight),
                version,
                1,
                evidence,
                now,
                now,
            ),
        )

    edge = _edge_dict(
        store.conn.execute(
            f"SELECT {_EDGE_COLUMNS} FROM graph.edges WHERE id=?", (edge_id,)
        ).fetchone()
    )
    append_audit(
        store.root,
        action="link",
        target_ids=[edge_id],
        details={
            "src_id": src_id,
            "dst_id": dst_id,
            "relation": relation,
            "weight": float(weight),
            "version": version,
            "evidence_id": evidence,
        },
    )
    return edge


def unlink_edge(store: VaultStore, edge_id: str) -> dict[str, Any]:
    """Deactivate the active edge; raise DomainError for unknown/inactive; audit."""
    row = store.conn.execute(
        f"SELECT {_EDGE_COLUMNS} FROM graph.edges WHERE id=?", (edge_id,)
    ).fetchone()
    if row is None:
        raise DomainError(f"edge not found: {edge_id}")
    if not int(row["active"]):
        raise DomainError(f"edge is not active: {edge_id}")
    now = now_iso()
    with store.transaction():
        cur = store.conn.execute(
            "UPDATE graph.edges SET active=0, updated_at=? WHERE id=? AND active=1",
            (now, edge_id),
        )
        if cur.rowcount != 1:
            raise DomainError(f"edge is not active: {edge_id}")
    edge = _edge_dict(
        store.conn.execute(
            f"SELECT {_EDGE_COLUMNS} FROM graph.edges WHERE id=?", (edge_id,)
        ).fetchone()
    )
    append_audit(
        store.root,
        action="unlink",
        target_ids=[edge_id],
        details={
            "src_id": edge["src_id"],
            "dst_id": edge["dst_id"],
            "relation": edge["relation"],
            "version": edge["version"],
        },
    )
    return edge


def links(
    store: VaultStore, memory_id: str, *, active_only: bool = True
) -> list[dict[str, Any]]:
    """Return edge records touching memory_id."""
    sql = f"SELECT {_EDGE_COLUMNS} FROM graph.edges WHERE (src_id=? OR dst_id=?)"
    if active_only:
        sql += " AND active=1"
    sql += " ORDER BY created_at, id"
    rows = store.conn.execute(sql, (memory_id, memory_id)).fetchall()
    return [_edge_dict(r) for r in rows]


def link_count(store: VaultStore, memory_id: str) -> int:
    """Count active edges touching memory_id."""
    row = store.conn.execute(
        "SELECT COUNT(*) AS n FROM graph.edges "
        "WHERE active=1 AND (src_id=? OR dst_id=?)",
        (memory_id, memory_id),
    ).fetchone()
    return int(row["n"])


def _chunks(items: list[str], size: int = 400) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _neighbor_edges(
    store: VaultStore, node_ids: list[str]
) -> list[tuple[str, str, float]]:
    out: list[tuple[str, str, float]] = []
    for chunk in _chunks(node_ids):
        placeholders = ",".join("?" for _ in chunk)
        rows = store.conn.execute(
            "SELECT src_id, dst_id, weight FROM graph.edges "
            f"WHERE active=1 AND (src_id IN ({placeholders}) OR dst_id IN ({placeholders}))",
            [*chunk, *chunk],
        ).fetchall()
        for row in rows:
            out.append((row["src_id"], row["dst_id"], float(row["weight"])))
    return out


def activate(
    store: VaultStore,
    seed_scores: dict[str, float],
    *,
    max_hops: int = 2,
    decay: float = 0.5,
    max_nodes: int = 50,
) -> dict[str, float]:
    """Bounded weighted spreading activation over active edges.

    Seeds keep their initial score and are not counted against max_nodes;
    non-seed nodes are expanded breadth-first by hop, keeping the strongest
    path score for each node and at most max_nodes newly reached nodes.
    """
    scores: dict[str, float] = {}
    for key, value in (seed_scores or {}).items():
        try:
            scores[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    visited = set(scores)
    frontier = {k: v for k, v in scores.items() if v > 0.0}
    hops = max(0, int(max_hops))
    cap = max(0, int(max_nodes))
    decay_f = float(decay)
    expanded = 0

    for _ in range(hops):
        if not frontier or expanded >= cap or decay_f <= 0.0:
            break
        edges = _neighbor_edges(store, list(frontier))
        candidates: dict[str, float] = {}
        for src, dst, weight in edges:
            if weight <= 0.0:
                continue
            if src in frontier and dst not in visited:
                contrib = frontier[src] * weight * decay_f
                if contrib > candidates.get(dst, 0.0):
                    candidates[dst] = contrib
            if dst in frontier and src not in visited:
                contrib = frontier[dst] * weight * decay_f
                if contrib > candidates.get(src, 0.0):
                    candidates[src] = contrib
        ranked = sorted(
            ((node, score) for node, score in candidates.items() if score > 0.0),
            key=lambda item: (-item[1], item[0]),
        )
        room = cap - expanded
        next_frontier: dict[str, float] = {}
        for node, score in ranked[:room]:
            scores[node] = score
            visited.add(node)
            next_frontier[node] = score
            expanded += 1
        frontier = next_frontier
    return scores
