"""Hybrid retrieval: FTS5, optional dense or sparse vectors, RRF, graph ranking."""

from __future__ import annotations

import inspect
import json
import math
import operator
import re
import struct
import sys
from datetime import UTC, datetime
from typing import Any

from .errors import UsageError
from .graph import activate
from .models import card_from_memory, now_iso, parse_iso
from .vaults import SCHEMAS, VaultStore

FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3
FNV_MASK = 0xFFFFFFFFFFFFFFFF
RRF_K = 60.0
SPARSE_PREFIX = "sparse-fnv1a"

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)
_DENSE_MODELS: dict[str, Any] = {}
_DENSE_FAILED: set[str] = set()


def _sparse_embed(text: str, dim: int) -> list[float]:
    vec = [0.0] * dim
    for token in _TOKEN_RE.findall((text or "").lower()):
        h = FNV_OFFSET
        for byte in token.encode("utf-8"):
            h ^= byte
            h = (h * FNV_PRIME) & FNV_MASK
        idx = h % dim
        vec[idx] += 1.0 if ((h >> 63) & 1) == 0 else -1.0
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [v / norm for v in vec]
    return vec


def _dense_embed(text: str, model_name: str) -> list[float] | None:
    """Embed through optional fastembed; local-only so search never downloads."""
    if not model_name or model_name in _DENSE_FAILED:
        return None
    model = _DENSE_MODELS.get(model_name)
    if model is None:
        try:
            from fastembed import TextEmbedding
        except Exception:  # noqa: BLE001 - optional extra must degrade to sparse
            _DENSE_FAILED.add(model_name)
            return None
        try:
            params = inspect.signature(TextEmbedding).parameters
        except (TypeError, ValueError):
            params = {}
        accepts_local_only = "local_files_only" in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        if not accepts_local_only:
            _DENSE_FAILED.add(model_name)
            return None
        try:
            model = TextEmbedding(model_name=model_name, local_files_only=True)
        except Exception:  # noqa: BLE001 - optional extra must degrade to sparse
            _DENSE_FAILED.add(model_name)
            return None
        _DENSE_MODELS[model_name] = model
    try:
        vectors = list(model.embed([text or ""]))
        if not vectors:
            return None
        return [float(x) for x in vectors[0]]
    except Exception:  # noqa: BLE001 - optional extra must degrade to sparse
        return None


def embed_text(
    text: str, *, dense_model: str | None = None, dim: int = 256
) -> tuple[str, list[float]]:
    """Return (model_name, vector); densely embed when the extra is available, else 256-d FNV-1a sparse hash."""
    if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0:
        dim = 256
    if dense_model:
        vec = _dense_embed(text or "", str(dense_model))
        if vec:
            return str(dense_model), vec
    return f"{SPARSE_PREFIX}-{dim}", _sparse_embed(text or "", dim)


def _as_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _clamp01(value: Any) -> float:
    out = _as_float(value, 0.0)
    return max(0.0, min(1.0, out))


def _chunks(items: list[str], size: int = 400) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _parse_tags(value: Any) -> list[Any]:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _doc_text(row: dict[str, Any]) -> str:
    parts = [str(row.get("headline") or ""), str(row.get("abstract") or "")]
    tags = _parse_tags(row.get("tags"))
    if tags:
        parts.append(" ".join(str(t) for t in tags))
    return " ".join(p for p in parts if p)


def _memory_exists(store: VaultStore, memory_id: str) -> bool:
    if not isinstance(memory_id, str) or not memory_id:
        return False
    for vault in SCHEMAS:
        row = store.conn.execute(
            f"SELECT 1 FROM {vault}.memories WHERE id=?", (memory_id,)
        ).fetchone()
        if row is not None:
            return True
    return False


def _dot_sparse(q_nz: list[tuple[int, float]], vec: Any) -> float:
    total = 0.0
    for idx, val in q_nz:
        total += val * float(vec[idx])
    return total


def _dot_dense(qvec: list[float], blob: bytes) -> float:
    mv = memoryview(blob).cast("f")
    return float(sum(map(operator.mul, qvec, mv)))


def _dot_sparse_blob(q_nz: list[tuple[int, float]], blob: bytes) -> float:
    mv = memoryview(blob).cast("f")
    return _dot_sparse(q_nz, mv)


def _link_counts(store: VaultStore, ids: list[str]) -> dict[str, int]:
    counts = {mid: 0 for mid in ids}
    if not counts:
        return counts
    for chunk in _chunks(list(counts)):
        placeholders = ",".join("?" for _ in chunk)
        rows = store.conn.execute(
            "SELECT src_id, dst_id FROM graph.edges "
            f"WHERE active=1 AND (src_id IN ({placeholders}) OR dst_id IN ({placeholders}))",
            [*chunk, *chunk],
        ).fetchall()
        for row in rows:
            src, dst = row["src_id"], row["dst_id"]
            if src in counts:
                counts[src] += 1
            if dst in counts and dst != src:
                counts[dst] += 1
    return counts


def _recency(updated_at: Any, now_dt: datetime, half_life: float) -> float:
    if not updated_at:
        return 0.0
    try:
        ts = parse_iso(str(updated_at))
    except (ValueError, TypeError):
        return 0.0
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    age_days = (now_dt - ts).total_seconds() / 86400.0
    if age_days <= 0.0:
        return 1.0
    return float(0.5 ** (age_days / half_life))


def _row_included(vault: str, row: dict[str, Any], now_dt: datetime) -> bool:
    status = row.get("status")
    if vault == "long_term" and status == "superseded":
        return False
    if vault == "short_term" and status in ("archived", "promoted"):
        return False
    if vault == "temporary":
        if status == "expired":
            return False
        expires_at = row.get("expires_at")
        if expires_at:
            try:
                if parse_iso(str(expires_at)) <= now_dt:
                    return False
            except (ValueError, TypeError):
                pass
    return True


def _load_rows(
    store: VaultStore,
    vaults: list[str],
    *,
    tag_filter: list[str],
    project_filter: str | None,
    now_dt: datetime,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    rows_by_id: dict[str, dict[str, Any]] = {}
    vault_of: dict[str, str] = {}
    columns = (
        "id, type, headline, abstract, tags, project, importance, confidence, "
        "verification, status, updated_at, expires_at"
    )
    for vault in vaults:
        cur = store.conn.execute(f"SELECT {columns} FROM {vault}.memories")
        for raw_row in cur:
            row = dict(raw_row)
            if not _row_included(vault, row, now_dt):
                continue
            if tag_filter:
                row_tags = _parse_tags(row.get("tags"))
                if not all(t in row_tags for t in tag_filter):
                    continue
            if project_filter is not None and row.get("project") != project_filter:
                continue
            mid = row["id"]
            rows_by_id[mid] = row
            vault_of[mid] = vault
    return rows_by_id, vault_of


def search(
    store: VaultStore,
    query: str,
    *,
    vault_types: list[str] | None = None,
    tags: list[str] | None = None,
    project: str | None = None,
    limit: int | None = None,
    graph: bool = True,
    seeds: list[str] | None = None,
    update_stats: bool = True,
) -> dict[str, Any]:
    """Return {"query", "retrieval_mode", "graph", "results": [cards with score signals]}."""
    cfg = store.config

    def rget(key: str, default: Any) -> Any:
        return cfg.get("retrieval", key, default)

    top_k = _as_int(rget("top_k", 10), 10)
    if limit is None:
        limit_n = max(0, top_k)
    else:
        if isinstance(limit, bool):
            raise UsageError("limit must be an integer")
        limit_n = _as_int(limit, -1)
        if limit_n < 0:
            raise UsageError("limit must be a non-negative integer")

    if vault_types is None:
        selected = list(SCHEMAS)
    else:
        if isinstance(vault_types, str):
            vault_types = [vault_types]
        selected = []
        for v in vault_types:
            if v not in SCHEMAS:
                raise UsageError(f"unknown vault type: {v}")
            if v not in selected:
                selected.append(v)

    tag_filter: list[str] = []
    for tag in tags or []:
        norm = " ".join(str(tag).strip().lower().split())
        if norm and norm not in tag_filter:
            tag_filter.append(norm)

    project_filter: str | None = None
    if isinstance(project, str):
        project_filter = project.strip() or None
    elif project is not None:
        project_filter = str(project)

    dense_cfg = rget("dense_model", "BAAI/bge-small-en-v1.5")
    dense_model = str(dense_cfg) if dense_cfg else None
    sparse_dim = _as_int(rget("sparse_dimensions", 256), 256)
    if sparse_dim <= 0:
        sparse_dim = 256
    model_name, qvec = embed_text(query or "", dense_model=dense_model, dim=sparse_dim)
    is_dense = not model_name.startswith(SPARSE_PREFIX)
    retrieval_mode = "hybrid-dense" if is_dense else "hybrid-sparse"

    response: dict[str, Any] = {
        "query": query,
        "retrieval_mode": retrieval_mode,
        "graph": bool(graph),
        "results": [],
    }
    if limit_n == 0:
        return response

    now_dt = datetime.now(UTC)
    rows_by_id, vault_of = _load_rows(
        store,
        selected,
        tag_filter=tag_filter,
        project_filter=project_filter,
        now_dt=now_dt,
    )
    if not rows_by_id and not seeds:
        return response

    pool = max(50, min(500, limit_n * 10))

    # --- FTS recall ---
    fts_rank: dict[str, float] = {}
    for vault in selected:
        for hit in store.fts_search(vault, query or "", limit=pool):
            mid = hit["id"]
            if mid not in rows_by_id:
                continue
            rank = float(hit["rank"])
            prev = fts_rank.get(mid)
            if prev is None or rank < prev:
                fts_rank[mid] = rank
    fts_sorted = [
        mid for mid, _ in sorted(fts_rank.items(), key=lambda kv: (kv[1], kv[0]))
    ]

    # --- Vector recall ---
    expected_dim = len(qvec)
    q_nz = [] if is_dense else [(i, v) for i, v in enumerate(qvec) if v != 0.0]
    sims: dict[str, float] = {}
    stored_ids: set[str] = set()
    for vault in selected:
        cur = store.conn.execute(
            f"SELECT memory_id, model, dim, vector FROM {vault}.embeddings"
        )
        for er in cur:
            mid = er["memory_id"]
            if mid not in rows_by_id:
                continue
            blob = er["vector"]
            if (
                er["model"] != model_name
                or int(er["dim"]) != expected_dim
                or not isinstance(blob, (bytes, bytearray, memoryview))
                or len(blob) != expected_dim * 4
            ):
                continue
            stored_ids.add(mid)
            if sys.byteorder == "little":
                dot = (
                    _dot_sparse_blob(q_nz, blob)
                    if not is_dense
                    else _dot_dense(qvec, blob)
                )
            else:
                floats = list(struct.unpack(f"<{expected_dim}f", blob))
                dot = (
                    _dot_sparse(q_nz, floats)
                    if not is_dense
                    else float(sum(map(operator.mul, qvec, floats)))
                )
            if dot > 0.0:
                sims[mid] = dot

    pending: dict[str, list[tuple[str, str, int, bytes]]] = {}
    has_query_vector = is_dense or bool(q_nz)
    for mid, row in rows_by_id.items():
        if mid in stored_ids or not has_query_vector:
            continue
        text = _doc_text(row)
        if is_dense:
            vec = _dense_embed(text, model_name)
            if not vec or len(vec) != expected_dim:
                continue
            dot = float(sum(map(operator.mul, qvec, vec)))
            blob = struct.pack(f"<{len(vec)}f", *vec)
        else:
            vec = _sparse_embed(text, sparse_dim)
            dot = _dot_sparse(q_nz, vec)
            blob = struct.pack(f"<{len(vec)}f", *vec)
        if dot > 0.0:
            sims[mid] = dot
        if update_stats:
            pending.setdefault(vault_of[mid], []).append(
                (mid, model_name, len(vec), blob)
            )

    if pending:
        with store.transaction():
            for vault, items in pending.items():
                store.conn.executemany(
                    f"INSERT OR REPLACE INTO {vault}.embeddings"
                    "(memory_id, model, dim, vector) VALUES(?,?,?,?)",
                    items,
                )

    vector_sorted = [
        mid for mid, _ in sorted(sims.items(), key=lambda kv: (-kv[1], kv[0]))[:pool]
    ]

    # --- Reciprocal-rank fusion ---
    rrf: dict[str, float] = {}
    for rank, mid in enumerate(fts_sorted, start=1):
        rrf[mid] = rrf.get(mid, 0.0) + 1.0 / (RRF_K + rank)
    for rank, mid in enumerate(vector_sorted, start=1):
        rrf[mid] = rrf.get(mid, 0.0) + 1.0 / (RRF_K + rank)
    max_rrf = max(rrf.values()) if rrf else 0.0
    similarity = {
        mid: (score / max_rrf if max_rrf > 0 else 0.0) for mid, score in rrf.items()
    }
    hybrid_ids = sorted(rrf, key=lambda mid: (-rrf[mid], mid))

    # --- Bounded graph activation ---
    activation_norm: dict[str, float] = {}
    if graph:
        seed_scores: dict[str, float] = {}
        for mid in hybrid_ids[: max(1, limit_n)]:
            seed_scores[mid] = similarity[mid]
        for sid in seeds or []:
            if not isinstance(sid, str) or not sid:
                continue
            if sid not in rows_by_id and not _memory_exists(store, sid):
                continue
            seed_scores[sid] = max(seed_scores.get(sid, 0.0), 1.0)
        if seed_scores:
            act = activate(
                store,
                seed_scores,
                max_hops=_as_int(rget("graph_hops", 2), 2),
                decay=_as_float(rget("graph_hop_decay", 0.5), 0.5),
                max_nodes=_as_int(rget("graph_max_nodes", 50), 50),
            )
            max_act = max(act.values()) if act else 0.0
            if max_act > 0.0:
                activation_norm = {
                    mid: val / max_act for mid, val in act.items() if val > 0.0
                }

    # --- Weighted ranking ---
    w_sim = _as_float(rget("weight_similarity", 0.55), 0.55)
    w_act = _as_float(rget("weight_activation", 0.20), 0.20)
    w_rec = _as_float(rget("weight_recency", 0.10), 0.10)
    w_conf = _as_float(rget("weight_confidence", 0.10), 0.10)
    w_imp = _as_float(rget("weight_importance", 0.05), 0.05)
    half_life = _as_float(cfg.get("lifecycle", "recency_half_life_days", 7.0), 7.0)
    if half_life <= 0.0:
        half_life = 7.0

    candidate_ids = set(rrf)
    candidate_ids.update(mid for mid in activation_norm if mid in rows_by_id)

    scored: list[tuple[float, str, float, float, float]] = []
    for mid in candidate_ids:
        row = rows_by_id.get(mid)
        if row is None:
            continue
        sim = similarity.get(mid, 0.0)
        act_val = activation_norm.get(mid, 0.0)
        rec = _recency(row.get("updated_at"), now_dt, half_life)
        conf = _clamp01(row.get("confidence"))
        imp = _clamp01(row.get("importance"))
        score = (
            w_sim * sim + w_act * act_val + w_rec * rec + w_conf * conf + w_imp * imp
        )
        scored.append((score, mid, sim, act_val, rec))
    scored.sort(key=lambda item: (-item[0], item[1]))
    scored = scored[:limit_n]

    counts = _link_counts(store, [item[1] for item in scored])
    results: list[dict[str, Any]] = []
    for score, mid, sim, act_val, rec in scored:
        row = dict(rows_by_id[mid])
        row["tags"] = _parse_tags(row.get("tags"))
        card = card_from_memory(row, link_count=counts.get(mid, 0))
        card["score"] = round(score, 6)
        card["similarity"] = round(sim, 6)
        card["activation"] = round(act_val, 6)
        card["recency"] = round(rec, 6)
        results.append(card)

    if update_stats and results:
        accessed_at = now_iso()
        by_vault: dict[str, list[str]] = {}
        for card in results:
            by_vault.setdefault(vault_of[card["id"]], []).append(card["id"])
        with store.transaction():
            for vault, ids in by_vault.items():
                for chunk in _chunks(ids):
                    placeholders = ",".join("?" for _ in chunk)
                    store.conn.execute(
                        f"UPDATE {vault}.memories SET retrieval_count = retrieval_count + 1, "
                        f"last_accessed_at = ? WHERE id IN ({placeholders})",
                        [accessed_at, *chunk],
                    )

    response["results"] = results
    return response
