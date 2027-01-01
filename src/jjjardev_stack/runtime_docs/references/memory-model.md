# Memory model

This file summarizes sections 2 and 3 of the frozen specification for the memory subsystem: vaults, identifiers, records, cards and limits, creation defaults, lifecycle, graph, and retrieval.

## Five vaults and identifiers

There is one global five-vault set. `project` and `tags` are metadata that scope filtering and ranking, not hard isolation. Each type has its own SQLite vault at `memory/TYPE/vault.db` with its own schema version and FTS5 index; graph state lives in `memory/graph.db`.

| Type | Vault file | ID prefix | Extra fields |
|---|---|---|---|
| Raw snapshot | `memory/raw/vault.db` | `raw_` | `source_url`, `final_url`, `fetched_at`, `http_status`, `media_type`, `content_hash`, `size_bytes`, `extraction_status` (`extracted`, `no_text`, `unsupported`), `extractor`, `extracted_text`, `chunk_manifest` |
| Distilled claim | `memory/distilled/vault.db` | `dist_` | `raw_id`, `source_url`, `quote`, `quote_start`, `quote_end`, `audit_error`, `audited_at` |
| Short-term memory | `memory/short_term/vault.db` | `st_` | `promoted_to` (long-term ID or NULL) |
| Long-term memory | `memory/long_term/vault.db` | `lt_` | `kind` (`research_fact` or `personal_memory`), `supersedes_id` (or NULL) |
| Temporary memory | `memory/temporary/vault.db` | `tmp_` | `task_id` (optional) |

Other prefixed identifiers: graph edge `edge_`, artifact `art_`, artifact run `run_`, run report `rep_`.

Every identifier is immutable and globally unique. The prefix is mandatory and visible in every output. The suffix is a 26-character Crockford base32 time-sortable value. IDs never change on supersession, promotion, or export/restore; a successor gets a new ID plus a relationship edge.

## Common memory record

Each vault's `memories` table carries these columns:

| Column | Type | Rule |
|---|---|---|
| `id` | TEXT PK | Prefixed identifier |
| `type` | TEXT | `raw`, `distilled`, `short_term`, `long_term`, `temporary` |
| `schema_version` | INTEGER | Vault schema version |
| `headline` | TEXT | At most 12 whitespace-delimited words and at most 96 characters |
| `abstract` | TEXT | At most 40 whitespace-delimited words and at most 260 characters |
| `body` | TEXT | Full content; never included in a card |
| `tags` | JSON array | At most 6 normalized lowercase strings, each at most 24 characters |
| `project` | TEXT NULL | Optional context scope tag of at most 40 characters |
| `importance` | REAL | 0.0 to 1.0 |
| `confidence` | REAL | 0.0 to 1.0 |
| `verification` | TEXT | `verified`, `unverified`, `failed`, `asserted`, `not_applicable` |
| `status` | TEXT | `active`, `superseded`, `archived`, `promoted`, `expired` |
| `created_at` | TEXT | UTC ISO 8601 |
| `updated_at` | TEXT | UTC ISO 8601 |
| `expires_at` | TEXT NULL | Required for temporary memory |
| `retrieval_count` | INTEGER | Default 0; incremented when returned by search |
| `last_accessed_at` | TEXT NULL | Updated when returned by search |
| `pinned` | INTEGER | 0 or 1; applies to short-term memory |
| `body_hash` | TEXT | BLAKE2b-256 hex of UTF-8 body |

Writes that exceed any card limit are rejected with exit 2 and store nothing (3.2.5, D63).

## Memory card

A memory card is the only search and list output by default. It contains exactly:

`id`, `type`, `headline`, `abstract`, `tags`, `project`, `importance`, `confidence`, `verification`, `status`, `updated_at`, `expires_at` when set, and `link_count`.

A list or search card never contains `body` or `source_urls`. `jds memory show ID` returns the card plus type-specific metadata for that single record (for example raw provenance fields or claim quote fields); the full body is returned only on an explicit request: `jds memory show ID --body`, `jds resume --open N`, or `jds artifact open`. Cards present headline first, then abstract, then compact metadata.

`jds memory list` defaults to the same visibility as default search: only active records. Promoted and archived short-term records and superseded long-term records stay retained but are hidden unless `--all` is passed; `--limit N` / `--offset N` paginate the filtered, sorted results; `--stale-days N` filters to active asserted cards whose `updated_at` is older than N days for freshness review. `jds memory show ID` includes `promoted_to` for promoted short-term records.

## Vault-specific policies

| Vault | Policy |
|---|---|
| `raw` | Immutable after capture. Records source URL, final URL, fetch time, HTTP status, media type, content hash, size, extraction status, extractor, extracted text, and chunk manifest. `jds memory update` refuses raw records with exit 1. |
| `distilled` | Atomic claim-level memory. Claim text lives in `body`. `verification` is the single canonical state (`verified`, `unverified`, `failed`). Every claim anchors to one raw snapshot through `raw_id` and a verbatim quote with normalized-text character offsets. |
| `short_term` | Active cross-session memory. Decays in ranking and is promoted or archived by `jds consolidate`. |
| `long_term` | `kind` is `research_fact` or `personal_memory`. `research_fact` needs verified claim evidence; `personal_memory` is asserted and is not research evidence. Changes go through supersession, not field mutation. |
| `temporary` | Task-local scratch with mandatory `expires_at` (default 24 hours after creation, `--ttl-hours N` overrides) and no authority. Excluded from default search after expiry and physically removed by `jds cleanup`. |

## Creation defaults and inheritance

Defaults are deterministic unless an explicit CLI flag overrides them for that field. Verification is never CLI-overridable.

| Operation | `importance` | `confidence` | `verification` | `status` | `tags` / `project` |
|---|---|---|---|---|---|
| `ingest` or `research` raw snapshot | 0.5 | 0.5 | `not_applicable` | `active` | empty list / null |
| `claim add` distilled claim | 0.5 | 0.5 | `verified` on passing checks, else `unverified` | `active` | empty list / null |
| `memory add short_term` | 0.5 | 0.5 | `asserted` | `active` | empty list / null |
| `memory add temporary` | 0.2 | 0.2 | `not_applicable` | `active` | empty list / null |
| `memory add long_term --from-claim` | 0.5 | 0.5 | `verified` | `active` | empty list / null |
| Consolidation to `personal_memory` | copy short-term | copy short-term | `asserted` | `active` on long-term; short-term becomes `promoted` | copy short-term tags and project |
| `memory supersede` | copy old unless `--importance` overrides | copy old unless `--confidence` overrides | derived from evidence for `research_fact`; `asserted` for `personal_memory` | `active` on successor; old becomes `superseded` | old tags replaced by `--tag` when supplied; project overridden by `--project` |

## Raw capture and chunk store

Raw payloads use content-defined chunking with a 64 KiB minimum, 256 KiB target, and 1 MiB maximum. Each chunk digest is BLAKE2b-256 over the chunk bytes. The raw vault stores:

- `chunks(digest PK, size, codec, data)`
- `blob_manifests(raw_id, total_size, ordered_chunk_digests)`

Identical chunks are stored once per raw vault, and identical content is not stored twice in the raw vault. Integrity verification reconstructs each raw payload from its manifest and compares both chunk digests and the whole-content hash. A fetched raw snapshot is stored before optional parsing, so claim verification never depends on network access.

## Lifecycle rules

### Temporary memory

- Mandatory `expires_at`; default 24 hours after creation, configurable per write with `--ttl-hours N` and in config with `temporary_ttl_hours`.
- Expired temporary memory is excluded from default search and is physically removed by `jds cleanup`.
- `jds memory update` may mutate temporary records (headline, abstract, body, importance; `--pinned` applies to short-term memory).

### Short-term memory

- Active cross-session memory. Returning a short-term memory in `jds search` increments `retrieval_count` and updates `last_accessed_at`.
- `jds consolidate` promotes an active short-term memory when any of these holds:
  - `retrieval_count` is at least 3 (`short_term_promote_access_count`);
  - `importance` is at least 0.7 (`short_term_promote_importance`);
  - it is pinned.
- Promotion creates a long-term memory with `kind` `personal_memory`, copies tags, project, importance, and confidence, sets `verification` `asserted`, adds a `derived_from` edge, sets `promoted_to` on the short-term record, and marks the short-term record `promoted`.
- `jds consolidate` archives active unpinned short-term memory whose most recent access time, or creation time when never accessed (`COALESCE(last_accessed_at, created_at)`), is older than 30 days (`short_term_archive_days`).
- Archived and promoted short-term records are excluded from default search; direct `show` by ID remains available.
- `jds consolidate --dry-run` reports planned promotions and archives without changing any record.

### Long-term memory and supersession

- `research_fact` is created only through `jds memory add long_term --from-claim ID...` with at least one distilled claim whose canonical `verification` is `verified`. Missing, unverified, or failed claims exit 1 and create nothing. `derived_from` edges are added to every cited claim.
- `personal_memory` is created only by consolidation or by superseding an existing `personal_memory`. It is marked `verification` `asserted`, cannot serve as research evidence for another long-term research fact, and rejects `--from-claim` with exit 2.
- `jds memory supersede OLD_ID` creates a new long-term record inheriting the prior `kind`, with a new ID. It adds `supersedes` and `superseded_by` edges, keeps the old record with status `superseded`, and excludes superseded records from default search.
- Supersession overrides: `--tag` replaces inherited tags; `--project`, `--importance`, and `--confidence` override their inherited values; verification is never CLI-overridable and is derived from evidence for `research_fact` or stays `asserted` for `personal_memory`. A `research_fact` successor must satisfy the research-fact evidence rules.
- Contradictions are stored as explicit `contradicts` edges. The system never auto-resolves a contradiction or hides an active conflicting record without a supersession decision.
- Decay affects ranking only, with a 7-day half-life by default. Long-term memories are never auto-deleted by decay; only explicit deletion removes them.

### Explicit deletion

`jds memory delete ID --yes` removes the record and its incident active edges in one commit, appends a tombstone audit record, and leaves inactive historical edges exempt from integrity checks. Long-term records are removed only this way. Explicit deletion is the only way a memory record is removed.

### Mutation rules

`jds memory update ID` mutates only short-term and temporary records; raw, distilled, and long-term records reject field mutation with exit 1. Long-term changes go through supersession. Card fields and body update independently: changing `--headline` or `--abstract` does not regenerate `body`. Pass a matching `--body` in the same update; the CLI emits a stderr warning when card text changes without `--body` (or `--body` changes without card text) so cards and bodies do not silently drift.

`jds memory confirm ID` refreshes `updated_at` on an active `short_term` or `long_term` `personal_memory` record without rewriting content and appends a `memory.confirm` audit record; it exits 1 for `raw`, `distilled`, `research_fact`, inactive, or missing records. Use it to mark an asserted card reviewed; long-term facts otherwise change by supersession.

## Graph

`memory/graph.db` holds nodes and edges across all five vaults:

- `nodes(memory_id PK, vault_type, created_at)`
- `edges(id PK, src_id, dst_id, relation, weight REAL 0..1, version INTEGER, active INTEGER, evidence_id TEXT NULL, created_at, updated_at)`

Relation types: `derived_from`, `supports`, `contradicts`, `refines`, `part_of`, `about`, `temporal_next`, `mentions`, `supersedes`, `superseded_by`.

Rules:

- Edges are typed, weighted from 0.0 to 1.0, versioned, and allowed across vaults.
- For a given `(src_id, relation, dst_id)`, the active edge is the highest version. Earlier versions remain stored with `active = 0` and may reference deleted memories.
- Both endpoints must exist when an edge is written. `jds link` exits 1 when either endpoint is missing.
- `jds links ID` returns active edge records with relation, weight, version, and endpoint IDs in both directions; `link_count` counts all active incident edges.
- `jds unlink EDGE_ID` sets `active=0` on the current active edge, exits 1 for an unknown or inactive ID, excludes deactivated edges from `jds links` and `link_count`, and appends an audit record. Relinking the same tuple creates the next version.
- Endpoint existence is enforced for active edges only. `jds check` validates active edge endpoints and exempts inactive history.

## Retrieval and ranking

- Search is hybrid: FTS5 recall plus vector recall, fused by reciprocal-rank fusion or an equivalent documented rank fusion. Under `--json`, search reports the active retrieval mode.
- When the optional dense extra is installed, the default embedding model is `BAAI/bge-small-en-v1.5`. When it is absent, retrieval uses 256-dimension FNV-1a sparse-hash vectors so hybrid search still operates.
- Default search excludes temporary memories past `expires_at`, `superseded` long-term records, `archived` short-term records, and `promoted` short-term records. Direct `show` by ID remains available for retained records.
- Search results are memory cards without bodies and include `id`, `type`, score signals, and verification state.
- Optional `--seed ID` context seeds add to the query seed; `--type`, `--tag`, and `--project` filter; `--limit N` bounds results; `--graph on` or `--graph off` controls graph activation.
- Graph activation is bounded by default to 2 hops, 0.5 decay per hop, and at most 50 expanded nodes. All three limits are configurable (`graph_hops`, `graph_hop_decay`, `graph_max_nodes`).
- Final ranking combines normalized similarity, graph activation, recency, confidence, and importance with these default weights:

| Signal | Default weight |
|---|---|
| Similarity | 0.55 |
| Graph activation | 0.20 |
| Recency | 0.10 |
| Confidence | 0.10 |
| Importance | 0.05 |

- `jds search QUERY --graph off` returns the non-graph hybrid ranking and is the baseline used to measure graph-activation lift.
- Search and retrieval never load artifact file bodies and never index artifact bodies into memory FTS. Artifacts are not memories.

## Storage, consistency, and integrity

- Each vault is a separate SQLite database in WAL mode with `synchronous=NORMAL` and a 5-second busy timeout. The graph database is separate and is reached only through explicit links or consolidation.
- A memory write that spans a vault and the graph uses a coordinator-owned commit intent: records are staged, a single commit record becomes authoritative, and readers show only committed records. Recovery on the next open completes or discards any intent without leaving a visible half-record. A partial write or crash exposes either the complete committed unit or none.
- After a SQLite lock outlives the busy timeout, the command exits 1 with a retry instruction and the database remains consistent.
- `jds check` verifies SQLite integrity, chunk hashes and raw reconstruction, FTS and vector consistency, active graph edge endpoints, artifact manifest file hashes, and handoff references. It exits 0 when clean and 1 when any defect exists, naming the failing ID. A corrupt chunk, manifest, or vault makes writes to the affected vault refuse with exit 1; there is no silent repair.
- Each vault has its own schema version and schema migration path.

## Config knobs for memory and retrieval

`jds.toml` defaults (see `cli.md` for the full file):

```toml
[retrieval]
sparse_dimensions = 256
top_k = 10
graph_hops = 2
graph_hop_decay = 0.5
graph_max_nodes = 50
weight_similarity = 0.55
weight_activation = 0.20
weight_recency = 0.10
weight_confidence = 0.10
weight_importance = 0.05

[lifecycle]
temporary_ttl_hours = 24
short_term_promote_access_count = 3
short_term_promote_importance = 0.7
short_term_archive_days = 30
recency_half_life_days = 7
```

## Performance and context targets

- PT-1: on the reference host with the deterministic 10,000-card, 50,000-edge fixture and no dense extra, warm `jds search QUERY --json` p95 latency is under 500 ms after five warm-up runs.
- PT-5: `jds check` completes the same fixture within 60 seconds.
- PT-3: every stored card respects the headline and abstract limits above.
