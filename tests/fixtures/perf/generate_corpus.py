#!/usr/bin/env python3
"""Deterministic performance fixture generator (PT-1; seed 1337).

Usage: PYTHONPATH=src python3 tests/fixtures/perf/generate_corpus.py WORKSPACE [--cards 10000] [--edges 50000]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from jjjardev_stack.config import DEFAULTS, Config, default_toml
from jjjardev_stack.ids import new_id
from jjjardev_stack.models import now_iso
from jjjardev_stack.retrieval import embed_text
from jjjardev_stack.vaults import VaultStore, body_hash


def _card_text(j: int) -> tuple[str, str, str]:
    body = f"topic {j} synthetic memory {j * 3} evidence context record graph vault {j}"
    headline = f"Topic {j} synthetic memory {j * 3}"[:96]
    abstract = f"Synthetic memory record topic {j} for deterministic retrieval benchmarking with stable terms."[
        :260
    ]
    return headline, abstract, body


def generate(
    workspace: Path, cards: int = 10000, edges: int = 50000, seed: int = 1337
) -> dict:
    random.seed(seed)
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "state" / "reports").mkdir(parents=True, exist_ok=True)
    (workspace / "artifacts").mkdir(parents=True, exist_ok=True)
    if not (workspace / "jds.toml").exists():
        (workspace / "jds.toml").write_text(default_toml(), encoding="utf-8")
    if not (workspace / "HANDOFF.json").exists():
        (workspace / "HANDOFF.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "task": "Perf fixture",
                    "memories": [],
                    "updated_at": now_iso(),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    if not (workspace / "state" / "audit.jsonl").exists():
        (workspace / "state" / "audit.jsonl").write_text("", encoding="utf-8")
    config = Config(
        root=workspace.resolve(),
        config_path=workspace.resolve() / "jds.toml",
        values=json.loads(json.dumps(DEFAULTS)),
    )
    store = VaultStore(config)
    created = now_iso()
    per_type = max(1, cards // 5)
    ids: list[str] = []
    raw_ids: list[str] = []
    try:
        with store.transaction():
            for idx in range(per_type):
                j = idx + 1
                headline, abstract, body = _card_text(j)
                model, vector = embed_text(body)
                for offset, vault in enumerate(
                    ("raw", "distilled", "short_term", "long_term", "temporary")
                ):
                    if len(ids) >= cards >= 5:
                        break
                    prefix = {
                        "raw": "raw_",
                        "distilled": "dist_",
                        "short_term": "st_",
                        "long_term": "lt_",
                        "temporary": "tmp_",
                    }[vault]
                    mid = new_id(prefix)
                    ids.append(mid)
                    tags = ["synthetic", f"type-{vault}"]
                    base = {
                        "id": mid,
                        "type": vault,
                        "schema_version": 1,
                        "headline": headline,
                        "abstract": abstract,
                        "body": body,
                        "tags": tags,
                        "project": "perf-fixture",
                        "importance": 0.5,
                        "confidence": 0.5,
                        "verification": "not_applicable",
                        "status": "active",
                        "created_at": created,
                        "updated_at": created,
                        "expires_at": None,
                        "retrieval_count": 0,
                        "last_accessed_at": None,
                        "pinned": 0,
                        "body_hash": body_hash(body),
                    }
                    if vault == "raw":
                        raw_ids.append(mid)
                        payload = body.encode("utf-8")
                        stored = store.store_raw_payload(mid, payload)
                        type_row = {
                            "source_url": f"https://example.invalid/source/{j}",
                            "final_url": f"https://example.invalid/source/{j}",
                            "fetched_at": created,
                            "http_status": 200,
                            "media_type": "text/plain",
                            "content_hash": stored["content_hash"],
                            "size_bytes": stored["size_bytes"],
                            "extraction_status": "extracted",
                            "extractor": "fixture",
                            "extracted_text": body,
                            "chunk_manifest": stored["chunk_manifest"],
                        }
                        store.insert_memory(vault, base, type_row)
                    elif vault == "distilled":
                        raw_id = (
                            raw_ids[(idx) % len(raw_ids)] if raw_ids else "raw_missing"
                        )
                        base["verification"] = "verified"
                        type_row = {
                            "raw_id": raw_id,
                            "source_url": f"https://example.invalid/source/{j}",
                            "quote": body[:60],
                            "quote_start": 0,
                            "quote_end": len(body[:60]),
                            "audit_error": None,
                            "audited_at": created,
                        }
                        store.insert_memory(vault, base, type_row)
                    elif vault == "short_term":
                        base["verification"] = "asserted"
                        store.insert_memory(vault, base, {"promoted_to": None})
                    elif vault == "long_term":
                        base["verification"] = "verified"
                        store.insert_memory(
                            vault,
                            base,
                            {"kind": "research_fact", "supersedes_id": None},
                        )
                    else:
                        base["expires_at"] = "2099-01-01T00:00:00Z"
                        store.insert_memory(vault, base, {"task_id": "perf"})
                    store.set_embedding(vault, mid, model, vector)
        # graph nodes and edges
        nodes = [
            (
                mid,
                "raw"
                if mid.startswith("raw_")
                else "distilled"
                if mid.startswith("dist_")
                else "short_term"
                if mid.startswith("st_")
                else "long_term"
                if mid.startswith("lt_")
                else "temporary",
                created,
            )
            for mid in ids
        ]
        edge_rows = []
        relations = ["mentions", "about", "supports", "refines", "part_of"]
        for k in range(edges):
            layer = k // len(ids)
            src = ids[k % len(ids)]
            dst = ids[(k + layer + 8) % len(ids)]
            if src == dst:
                dst = ids[(k + layer + 9) % len(ids)]
            edge_rows.append(
                (
                    new_id("edge_"),
                    src,
                    dst,
                    relations[layer % len(relations)],
                    0.5,
                    1,
                    1,
                    None,
                    created,
                    created,
                )
            )
        with store.transaction():
            store.conn.executemany(
                "INSERT OR IGNORE INTO graph.nodes(memory_id,vault_type,created_at) VALUES(?,?,?)",
                nodes,
            )
            store.conn.executemany(
                "INSERT INTO graph.edges(id,src_id,dst_id,relation,weight,version,active,evidence_id,"
                "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                edge_rows,
            )
    finally:
        store.close()
    return {
        "workspace": str(workspace),
        "cards": len(ids),
        "edges": edges,
        "seed": seed,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("workspace")
    ap.add_argument("--cards", type=int, default=10000)
    ap.add_argument("--edges", type=int, default=50000)
    args = ap.parse_args()
    result = generate(Path(args.workspace), args.cards, args.edges)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
