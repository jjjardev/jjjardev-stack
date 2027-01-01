"""SQLite vault engine for the five memory vaults and shared graph.

One in-memory coordinator connection attaches each vault file and graph.db,
so a logical memory unit can be written in one transaction across vaults.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import struct
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Self

from .config import Config
from .errors import DomainError
from .ids import vault_for_id

SCHEMAS = ("raw", "distilled", "short_term", "long_term", "temporary")

COMMON_COLUMNS = (
    "id",
    "type",
    "schema_version",
    "headline",
    "abstract",
    "body",
    "tags",
    "project",
    "importance",
    "confidence",
    "verification",
    "status",
    "created_at",
    "updated_at",
    "expires_at",
    "retrieval_count",
    "last_accessed_at",
    "pinned",
    "body_hash",
)

TYPE_TABLE = {
    "raw": "raw_captures",
    "distilled": "distilled_claims",
    "short_term": "short_term_meta",
    "long_term": "long_term_meta",
    "temporary": "temporary_meta",
}

TYPE_COLUMNS = {
    "raw": (
        "source_url",
        "final_url",
        "fetched_at",
        "http_status",
        "media_type",
        "content_hash",
        "size_bytes",
        "extraction_status",
        "extractor",
        "extracted_text",
        "chunk_manifest",
    ),
    "distilled": (
        "raw_id",
        "source_url",
        "quote",
        "quote_start",
        "quote_end",
        "audit_error",
        "audited_at",
    ),
    "short_term": ("promoted_to",),
    "long_term": ("kind", "supersedes_id"),
    "temporary": ("task_id",),
}

MEMORIES_DDL = """
CREATE TABLE IF NOT EXISTS {s}.memories (
  id TEXT PRIMARY KEY, type TEXT NOT NULL, schema_version INTEGER NOT NULL DEFAULT 1,
  headline TEXT NOT NULL, abstract TEXT NOT NULL, body TEXT NOT NULL,
  tags TEXT NOT NULL DEFAULT '[]', project TEXT,
  importance REAL NOT NULL, confidence REAL NOT NULL,
  verification TEXT NOT NULL, status TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, expires_at TEXT,
  retrieval_count INTEGER NOT NULL DEFAULT 0, last_accessed_at TEXT,
  pinned INTEGER NOT NULL DEFAULT 0, body_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS {s}.idx_memories_type_status ON memories(type, status);
CREATE VIRTUAL TABLE IF NOT EXISTS {s}.memories_fts USING fts5(
  id UNINDEXED, headline, abstract, body, tags
);
CREATE TABLE IF NOT EXISTS {s}.embeddings (
  memory_id TEXT PRIMARY KEY, model TEXT NOT NULL, dim INTEGER NOT NULL, vector BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS {s}.schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
TYPE_DDL = {
    "raw": """
CREATE TABLE IF NOT EXISTS {s}.raw_captures (
  memory_id TEXT PRIMARY KEY, source_url TEXT NOT NULL, final_url TEXT NOT NULL,
  fetched_at TEXT NOT NULL, http_status INTEGER, media_type TEXT,
  content_hash TEXT NOT NULL, size_bytes INTEGER NOT NULL,
  extraction_status TEXT NOT NULL, extractor TEXT, extracted_text TEXT,
  chunk_manifest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS {s}.chunks (
  digest TEXT PRIMARY KEY, size INTEGER NOT NULL, codec TEXT NOT NULL, data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS {s}.blob_manifests (
  raw_id TEXT PRIMARY KEY, total_size INTEGER NOT NULL, chunk_manifest TEXT NOT NULL
);
""",
    "distilled": """
CREATE TABLE IF NOT EXISTS {s}.distilled_claims (
  memory_id TEXT PRIMARY KEY, raw_id TEXT NOT NULL, source_url TEXT NOT NULL,
  quote TEXT NOT NULL, quote_start INTEGER NOT NULL, quote_end INTEGER NOT NULL,
  audit_error TEXT, audited_at TEXT
);
CREATE INDEX IF NOT EXISTS {s}.idx_distilled_raw ON distilled_claims(raw_id);
""",
    "short_term": """
CREATE TABLE IF NOT EXISTS {s}.short_term_meta (
  memory_id TEXT PRIMARY KEY, promoted_to TEXT
);
""",
    "long_term": """
CREATE TABLE IF NOT EXISTS {s}.long_term_meta (
  memory_id TEXT PRIMARY KEY, kind TEXT NOT NULL, supersedes_id TEXT
);
""",
    "temporary": """
CREATE TABLE IF NOT EXISTS {s}.temporary_meta (
  memory_id TEXT PRIMARY KEY, task_id TEXT
);
""",
}
GRAPH_DDL = """
CREATE TABLE IF NOT EXISTS graph.nodes (
  memory_id TEXT PRIMARY KEY, vault_type TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS graph.edges (
  id TEXT PRIMARY KEY, src_id TEXT NOT NULL, dst_id TEXT NOT NULL,
  relation TEXT NOT NULL, weight REAL NOT NULL, version INTEGER NOT NULL,
  active INTEGER NOT NULL, evidence_id TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS graph.idx_edges_src ON edges(src_id, active);
CREATE INDEX IF NOT EXISTS graph.idx_edges_dst ON edges(dst_id, active);
CREATE UNIQUE INDEX IF NOT EXISTS graph.idx_edges_version
  ON edges(src_id, relation, dst_id, version);
"""


def body_hash(body: str) -> str:
    return hashlib.blake2b(body.encode("utf-8"), digest_size=32).hexdigest()


def _rowdict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def _gear_table() -> list[int]:
    out: list[int] = []
    x = 0x9E3779B97F4A7C15
    for i in range(256):
        z = (x + i * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
        out.append(z)
    return out


_GEAR = _gear_table()


def chunk_bytes(
    data: bytes,
    *,
    min_size: int = 64 * 1024,
    target: int = 256 * 1024,
    max_size: int = 1024 * 1024,
) -> list[bytes]:
    """Content-defined chunking with a gear rolling hash (deterministic)."""
    if not data:
        return [b""]
    mask = (1 << 18) - 1  # average target 256 KiB
    chunks: list[bytes] = []
    start = 0
    h = 0
    n = len(data)
    i = 0
    while i < n:
        h = ((h << 1) + _GEAR[data[i]]) & 0xFFFFFFFFFFFFFFFF
        i += 1
        size = i - start
        if size >= min_size and ((h & mask) == 0 or size >= target) or size >= max_size:
            chunks.append(data[start:i])
            start = i
            h = 0
    if start < n:
        chunks.append(data[start:n])
    return chunks


class VaultStore:
    """Coordinated access to the five vault DBs plus graph.db."""

    def __init__(self, config: Config, *, create: bool = True):
        self.config = config
        self.root = Path(config.root)
        self.memory_dir = self.root / "memory"
        paths = {vault: self.memory_dir / vault / "vault.db" for vault in SCHEMAS}
        graph_path = self.memory_dir / "graph.db"
        if create:
            self.memory_dir.mkdir(parents=True, exist_ok=True)
            for vault in SCHEMAS:
                (self.memory_dir / vault).mkdir(parents=True, exist_ok=True)
        else:
            missing = [
                str(path)
                for path in [*paths.values(), graph_path]
                if not path.is_file()
            ]
            if missing:
                raise DomainError(f"missing vault file(s): {', '.join(missing)}")
        self.conn = sqlite3.connect(
            ":memory:", isolation_level=None, timeout=5.0, check_same_thread=False
        )
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA busy_timeout = 5000")
        for vault in SCHEMAS:
            path = paths[vault]
            self.conn.execute(f"ATTACH DATABASE ? AS {vault}", (str(path),))
            if create:
                self.conn.execute(f"PRAGMA {vault}.journal_mode = WAL")
            self.conn.execute(f"PRAGMA {vault}.synchronous = NORMAL")
        self.conn.execute("ATTACH DATABASE ? AS graph", (str(graph_path),))
        if create:
            self.conn.execute("PRAGMA graph.journal_mode = WAL")
        self.conn.execute("PRAGMA graph.synchronous = NORMAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self._tx_depth = 0
        if create:
            self._initialize_schema()
        else:
            self._verify_schema()

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        if self._tx_depth == 0:
            self.conn.execute("BEGIN IMMEDIATE")
        self._tx_depth += 1
        try:
            yield
        except Exception:
            self._tx_depth -= 1
            if self._tx_depth == 0:
                self.conn.execute("ROLLBACK")
            raise
        else:
            self._tx_depth -= 1
            if self._tx_depth == 0:
                self.conn.execute("COMMIT")

    def _exec_ddl(self, sql: str) -> None:
        for stmt in sql.split(";"):
            stmt = stmt.strip()
            if stmt:
                self.conn.execute(stmt)

    def _verify_schema(self) -> None:
        required = {
            "raw": {
                "memories",
                "memories_fts",
                "embeddings",
                "schema_meta",
                "raw_captures",
                "chunks",
                "blob_manifests",
            },
            "distilled": {
                "memories",
                "memories_fts",
                "embeddings",
                "schema_meta",
                "distilled_claims",
            },
            "short_term": {
                "memories",
                "memories_fts",
                "embeddings",
                "schema_meta",
                "short_term_meta",
            },
            "long_term": {
                "memories",
                "memories_fts",
                "embeddings",
                "schema_meta",
                "long_term_meta",
            },
            "temporary": {
                "memories",
                "memories_fts",
                "embeddings",
                "schema_meta",
                "temporary_meta",
            },
            "graph": {"nodes", "edges"},
        }
        for schema in (*SCHEMAS, "graph"):
            try:
                rows = self.conn.execute(
                    f"SELECT name FROM {schema}.sqlite_master WHERE type IN ('table','view')"
                ).fetchall()
            except sqlite3.DatabaseError as exc:
                raise DomainError(f"unreadable {schema} vault: {exc}") from exc
            names = {r["name"] for r in rows}
            missing = sorted(required[schema] - names)
            if missing:
                raise DomainError(
                    f"{schema}: missing schema objects: {', '.join(missing)}"
                )
            if schema in SCHEMAS:
                row = self.conn.execute(
                    f"SELECT value FROM {schema}.schema_meta WHERE key='schema_version'"
                ).fetchone()
                if row is None or str(row["value"]) != "1":
                    raise DomainError(
                        f"{schema}: unsupported or missing schema_version"
                    )

    def _initialize_schema(self) -> None:
        with self.transaction():
            for vault in SCHEMAS:
                self._exec_ddl(MEMORIES_DDL.format(s=vault))
                self._exec_ddl(TYPE_DDL[vault].format(s=vault))
                self.conn.execute(
                    f"INSERT OR IGNORE INTO {vault}.schema_meta(key,value) VALUES('schema_version','1')"
                )
            self._exec_ddl(GRAPH_DDL)

    # ---------- low-level memory CRUD ----------

    def insert_memory(
        self, vault: str, row: dict[str, Any], type_row: dict[str, Any] | None = None
    ) -> None:
        if vault not in SCHEMAS:
            raise ValueError(f"unknown vault {vault}")
        cols = COMMON_COLUMNS
        values = []
        for col in cols:
            val = row.get(col)
            if col == "tags":
                val = json.dumps(list(val or []), ensure_ascii=False)
            elif col == "body_hash":
                val = val or body_hash(row.get("body", ""))
            elif col == "schema_version":
                val = val or 1
            elif col == "pinned":
                val = int(bool(val))
            elif col == "retrieval_count":
                val = int(val or 0)
            values.append(val)
        placeholders = ",".join("?" for _ in cols)
        with self.transaction():
            self.conn.execute(
                f"INSERT INTO {vault}.memories({','.join(cols)}) VALUES({placeholders})",
                values,
            )
            if type_row:
                tcols = list(type_row.keys())
                self.conn.execute(
                    f"INSERT INTO {vault}.{TYPE_TABLE[vault]}(memory_id,{','.join(tcols)}) "
                    f"VALUES(?,{','.join('?' for _ in tcols)})",
                    [row["id"], *[type_row[c] for c in tcols]],
                )
            self._fts_insert(vault, row)

    def _fts_insert(self, vault: str, row: dict[str, Any]) -> None:
        tags = row.get("tags")
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except json.JSONDecodeError:
                tags = []
        self.conn.execute(f"DELETE FROM {vault}.memories_fts WHERE id=?", (row["id"],))
        self.conn.execute(
            f"INSERT INTO {vault}.memories_fts(id, headline, abstract, body, tags) VALUES(?,?,?,?,?)",
            (
                row["id"],
                row.get("headline", ""),
                row.get("abstract", ""),
                row.get("body", ""),
                " ".join(tags or []),
            ),
        )

    def update_memory(
        self,
        vault: str,
        memory_id: str,
        fields: dict[str, Any],
        type_fields: dict[str, Any] | None = None,
    ) -> None:
        allowed = [c for c in fields if c in COMMON_COLUMNS and c not in {"id", "type"}]
        with self.transaction():
            if allowed:
                vals = []
                for c in allowed:
                    v = fields[c]
                    if c == "tags":
                        v = json.dumps(list(v or []), ensure_ascii=False)
                    elif c == "pinned":
                        v = int(bool(v))
                    vals.append(v)
                sets = ", ".join(f"{c}=?" for c in allowed)
                self.conn.execute(
                    f"UPDATE {vault}.memories SET {sets} WHERE id=?", [*vals, memory_id]
                )
            if type_fields:
                tcols = list(type_fields.keys())
                if tcols:
                    sets = ", ".join(f"{c}=?" for c in tcols)
                    self.conn.execute(
                        f"UPDATE {vault}.{TYPE_TABLE[vault]} SET {sets} WHERE memory_id=?",
                        [*[type_fields[c] for c in tcols], memory_id],
                    )
            if allowed and any(
                c in {"headline", "abstract", "body", "tags"} for c in allowed
            ):
                self.conn.execute(
                    f"DELETE FROM {vault}.embeddings WHERE memory_id=?", (memory_id,)
                )
            row = self.get_memory(vault, memory_id, include_extracted=False)
            if row:
                self._fts_insert(vault, row)

    def delete_memory(self, vault: str, memory_id: str) -> None:
        with self.transaction():
            self.conn.execute(
                f"DELETE FROM {vault}.memories_fts WHERE id=?", (memory_id,)
            )
            self.conn.execute(
                f"DELETE FROM {vault}.embeddings WHERE memory_id=?", (memory_id,)
            )
            self.conn.execute(
                f"DELETE FROM {vault}.{TYPE_TABLE[vault]} WHERE memory_id=?",
                (memory_id,),
            )
            if vault == "raw":
                self.conn.execute(
                    "DELETE FROM raw.blob_manifests WHERE raw_id=?", (memory_id,)
                )
            self.conn.execute(f"DELETE FROM {vault}.memories WHERE id=?", (memory_id,))

    def get_memory(
        self, vault: str, memory_id: str, *, include_extracted: bool = True
    ) -> dict | None:
        row = self.conn.execute(
            f"SELECT * FROM {vault}.memories WHERE id=?", (memory_id,)
        ).fetchone()
        if row is None:
            return None
        out = dict(row)
        try:
            out["tags"] = json.loads(out.get("tags") or "[]")
        except json.JSONDecodeError:
            out["tags"] = []
        trow = self.conn.execute(
            f"SELECT * FROM {vault}.{TYPE_TABLE[vault]} WHERE memory_id=?", (memory_id,)
        ).fetchone()
        if trow is not None:
            trec = dict(trow)
            trec.pop("memory_id", None)
            if not include_extracted and vault == "raw":
                trec.pop("extracted_text", None)
            out.update(trec)
        return out

    def get_memory_any(
        self, memory_id: str, *, include_extracted: bool = True
    ) -> tuple[str, dict] | None:
        try:
            vault = vault_for_id(memory_id)
        except ValueError:
            return None
        rec = self.get_memory(vault, memory_id, include_extracted=include_extracted)
        return (vault, rec) if rec else None

    def list_memories(self, vault: str, *, status: str | None = None) -> list[dict]:
        if status:
            rows = self.conn.execute(
                f"SELECT id FROM {vault}.memories WHERE status=? ORDER BY created_at, id",
                (status,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                f"SELECT id FROM {vault}.memories ORDER BY created_at, id"
            ).fetchall()
        return [
            m
            for m in (
                self.get_memory(vault, r["id"], include_extracted=False) for r in rows
            )
            if m
        ]

    def all_memory_ids(self) -> list[str]:
        out: list[str] = []
        for vault in SCHEMAS:
            out.extend(
                r["id"]
                for r in self.conn.execute(
                    f"SELECT id FROM {vault}.memories"
                ).fetchall()
            )
        return out

    def fts_search(self, vault: str, query: str, limit: int = 50) -> list[dict]:
        import re

        terms = re.findall(r"\w+", query or "", flags=re.UNICODE)
        if not terms:
            return []
        match = " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)
        try:
            rows = self.conn.execute(
                f"SELECT id, bm25(memories_fts) AS rank FROM {vault}.memories_fts "
                f"WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
                (match, limit),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        return [{"id": r["id"], "rank": float(r["rank"])} for r in rows]

    # ---------- embeddings ----------

    def set_embedding(
        self, vault: str, memory_id: str, model: str, vector: list[float]
    ) -> None:
        blob = struct.pack(f"<{len(vector)}f", *[float(x) for x in vector])
        with self.transaction():
            self.conn.execute(
                f"INSERT OR REPLACE INTO {vault}.embeddings(memory_id,model,dim,vector) VALUES(?,?,?,?)",
                (memory_id, model, len(vector), blob),
            )

    def get_embedding(
        self, vault: str, memory_id: str
    ) -> tuple[str, list[float]] | None:
        row = self.conn.execute(
            f"SELECT model, dim, vector FROM {vault}.embeddings WHERE memory_id=?",
            (memory_id,),
        ).fetchone()
        if row is None:
            return None
        dim = int(row["dim"])
        return row["model"], list(struct.unpack(f"<{dim}f", row["vector"]))

    # ---------- raw chunk storage ----------

    def store_raw_payload(self, raw_id: str, data: bytes) -> dict:
        chunks = chunk_bytes(data)
        manifest: list[dict] = []
        with self.transaction():
            for chunk in chunks:
                digest = hashlib.blake2b(chunk, digest_size=32).hexdigest()
                compressed = zlib.compress(chunk, 1)
                if len(compressed) < len(chunk):
                    codec, stored = "zlib", compressed
                else:
                    codec, stored = "raw", chunk
                self.conn.execute(
                    "INSERT OR IGNORE INTO raw.chunks(digest,size,codec,data) VALUES(?,?,?,?)",
                    (digest, len(chunk), codec, sqlite3.Binary(stored)),
                )
                manifest.append({"digest": digest, "size": len(chunk)})
            manifest_json = json.dumps(manifest)
            self.conn.execute(
                "INSERT OR REPLACE INTO raw.blob_manifests(raw_id,total_size,chunk_manifest) VALUES(?,?,?)",
                (raw_id, len(data), manifest_json),
            )
        return {
            "content_hash": hashlib.blake2b(data, digest_size=32).hexdigest(),
            "size_bytes": len(data),
            "chunk_manifest": manifest_json,
        }

    def load_raw_payload(self, raw_id: str) -> bytes:
        row = self.conn.execute(
            "SELECT total_size, chunk_manifest FROM raw.blob_manifests WHERE raw_id=?",
            (raw_id,),
        ).fetchone()
        if row is None:
            raise DomainError(f"raw payload manifest missing for {raw_id}")
        try:
            manifest = json.loads(row["chunk_manifest"])
        except (json.JSONDecodeError, TypeError) as exc:
            raise DomainError(f"corrupt raw manifest for {raw_id}") from exc
        if not isinstance(manifest, list) or not all(
            isinstance(e, dict)
            and isinstance(e.get("digest"), str)
            and isinstance(e.get("size"), int)
            for e in manifest
        ):
            raise DomainError(f"corrupt raw manifest structure for {raw_id}")
        out = bytearray()
        for entry in manifest:
            crow = self.conn.execute(
                "SELECT data, codec, size FROM raw.chunks WHERE digest=?",
                (entry["digest"],),
            ).fetchone()
            if crow is None:
                raise DomainError(f"missing chunk {entry['digest']} for {raw_id}")
            raw = crow["data"]
            try:
                chunk = zlib.decompress(raw) if crow["codec"] == "zlib" else bytes(raw)
            except zlib.error as exc:
                raise DomainError(f"corrupt chunk {entry['digest']}") from exc
            actual = hashlib.blake2b(chunk, digest_size=32).hexdigest()
            if actual != entry["digest"]:
                raise DomainError(f"chunk digest mismatch for {entry['digest']}")
            out.extend(chunk)
        if len(out) != int(row["total_size"]):
            raise DomainError(f"raw payload size mismatch for {raw_id}")
        return bytes(out)

    # ---------- integrity ----------

    def check_storage(self) -> list[str]:
        defects: list[str] = []
        for schema in (*SCHEMAS, "graph"):
            try:
                res = self.conn.execute(f"PRAGMA {schema}.integrity_check").fetchall()
                if any(r[0] != "ok" for r in res):
                    defects.append(f"{schema}: sqlite integrity_check failed")
            except sqlite3.Error as exc:
                defects.append(f"{schema}: integrity check error: {exc}")
        for vault in SCHEMAS:
            mem_rows: dict[str, dict] = {}
            try:
                mem_rows = {
                    r["id"]: r
                    for r in self.conn.execute(
                        f"SELECT id, headline, abstract, body, tags FROM {vault}.memories"
                    ).fetchall()
                }
                fts_rows = {
                    r["id"]: r
                    for r in self.conn.execute(
                        f"SELECT id, headline, abstract, body, tags FROM {vault}.memories_fts"
                    ).fetchall()
                }
                if set(mem_rows) != set(fts_rows):
                    defects.append(f"{vault}: fts row set differs from memories")
                for mid, mem in mem_rows.items():
                    frow = fts_rows.get(mid)
                    if not frow:
                        continue
                    try:
                        tags = " ".join(json.loads(mem["tags"] or "[]"))
                    except json.JSONDecodeError:
                        tags = ""
                    expected = (
                        mem["headline"] or "",
                        mem["abstract"] or "",
                        mem["body"] or "",
                        tags,
                    )
                    actual = (
                        frow["headline"] or "",
                        frow["abstract"] or "",
                        frow["body"] or "",
                        frow["tags"] or "",
                    )
                    if expected != actual:
                        defects.append(f"{vault}: fts content mismatch for {mid}")
            except sqlite3.Error as exc:
                defects.append(f"{vault}: fts check error: {exc}")
            try:
                for erow in self.conn.execute(
                    f"SELECT memory_id, model, dim, vector FROM {vault}.embeddings"
                ).fetchall():
                    mid = erow["memory_id"]
                    if mid not in mem_rows:
                        defects.append(f"{vault}: embedding orphan for {mid}")
                    elif (
                        not erow["model"]
                        or int(erow["dim"]) <= 0
                        or len(erow["vector"] or b"") != 4 * int(erow["dim"])
                    ):
                        defects.append(f"{vault}: invalid embedding for {mid}")
            except sqlite3.Error as exc:
                defects.append(f"{vault}: embedding check error: {exc}")
        try:
            captures = {
                r["memory_id"]: r
                for r in self.conn.execute(
                    "SELECT memory_id, content_hash, size_bytes, chunk_manifest FROM raw.raw_captures"
                ).fetchall()
            }
            manifests = {
                r["raw_id"]: r
                for r in self.conn.execute(
                    "SELECT raw_id, total_size, chunk_manifest FROM raw.blob_manifests"
                ).fetchall()
            }
            for raw_id, cap in captures.items():
                man = manifests.get(raw_id)
                if man is None:
                    defects.append(f"raw: missing blob manifest for {raw_id}")
                    continue
                if cap["chunk_manifest"] != man["chunk_manifest"]:
                    defects.append(f"raw: chunk manifest mismatch for {raw_id}")
                try:
                    payload = self.load_raw_payload(raw_id)
                except (DomainError, KeyError, TypeError) as exc:
                    defects.append(f"raw: corrupt payload for {raw_id}: {exc}")
                    continue
                if len(payload) != int(cap["size_bytes"]):
                    defects.append(f"raw: size mismatch for {raw_id}")
                actual_hash = hashlib.blake2b(payload, digest_size=32).hexdigest()
                if actual_hash != cap["content_hash"]:
                    defects.append(f"raw: whole-content hash mismatch for {raw_id}")
            for raw_id in set(manifests) - set(captures):
                defects.append(f"raw: orphan blob manifest for {raw_id}")
        except sqlite3.Error as exc:
            defects.append(f"raw chunk check error: {exc}")
        try:
            rows = self.conn.execute(
                "SELECT e.id, e.src_id, e.dst_id FROM graph.edges e WHERE e.active=1"
            ).fetchall()
            existing = set(self.all_memory_ids())
            for r in rows:
                if r["src_id"] not in existing or r["dst_id"] not in existing:
                    defects.append(f"graph: active edge {r['id']} has missing endpoint")
            for node in self.conn.execute(
                "SELECT memory_id FROM graph.nodes"
            ).fetchall():
                if node["memory_id"] not in existing:
                    defects.append(
                        f"graph: node {node['memory_id']} has missing memory"
                    )
        except sqlite3.Error as exc:
            defects.append(f"graph check error: {exc}")
        return defects
