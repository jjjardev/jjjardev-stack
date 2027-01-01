# jjjardev-stack — Normative Specification

| Field | Value |
|---|---|
| Artifact | jjjardev-stack: local-first verified memory, research, handoff, and artifact system |
| Date | 2027-01-01 |
| Status | FROZEN (revision 7) |
| Decisions | 86 (D1 to D86), 0 OPEN |
| Completeness at draft | 100% |
| Skill version | 0.19.0 |
| Author | Jessie James T. Jarder |

## 0. How to Read This Spec

Written for the Builder that will implement this artifact and for the Oracle who owns acceptance.

- Status FROZEN means this spec is the single source of truth. Implementation MUST conform or raise a spec query citing a decision number.
- Lines beginning `NOTE:` are Oracle review annotations. The Scribe enumerates every NOTE and revises.
- OPEN markers are unresolved. None remain after Round 2.
- MUST, SHOULD, and MAY follow RFC 2119.
- Sections 1 through 3 are normative. Section 4 is the required failure behavior. Section 5 is the build map. Section 7 holds the acceptance criteria. Sections 8 and 9 hold measurable targets and conventions. Section 10 is empty.

## 1. Goals and Non-Goals

### 1.1 Goals

- G-1. The system is one local-first Python 3.11+ codebase named jjjardev-stack with one CLI and one workspace, built by selective synthesis of HoardCore, DenseVault, smolvault, outbound-agent, and jessie-career-driver strengths. (D2) (D11) (D13) (D14) (D39) (D41) (D44)
- G-2. The memory subsystem provides five separate vaults — raw, distilled, short-term, long-term, temporary — under one memory root, each with durable storage, FTS5 indexing, integrity checks, schema migration, and a shared graph layer. (D7) (D16) (D21)
- G-3. Research captures immutable raw snapshots, supports agent-authored atomic distilled claims, verifies every claim against stored evidence, and degrades honestly when search or solver services fail. (D8) (D15) (D23) (D24) (D28) (D29) (D30) (D31)
- G-4. Memory lifecycle and retrieval are brain-inspired: temporary scratch, active short-term memory, consolidation, supersession, typed associative edges, hybrid retrieval, bounded activation, and ranking decay. (D18) (D19) (D20) (D21) (D22) (D25) (D47) (D48)
- G-5. Dense memory cards and a pointer-only handoff let a fresh model resume with minimal context while artifact bodies stay unloaded unless explicitly needed. (D1) (D9) (D10) (D26) (D27) (D36) (D37)
- G-6. Artifacts are separate from memories and support built-in renderers, renderer plugins, manifests, reproducible experiment bundles, and version history. (D12) (D32) (D33) (D35)
- G-7. A local token-gated presentation app shows artifact galleries, rendered previews, evidence sources, audit activity, and run history in an accessible responsive UI. (D34) (D40) (D69)
- G-8. The harness interface is one AGENTS.md, one SKILL.md, and skill_reference/; interaction is harness-chat-first and harness-agnostic; TAM compatibility requires no TAM code changes. (D3) (D4) (D6) (D42)
- G-9. The system stays extensible through plugin interfaces for search, fetching, solving, parsing, embedding, and rendering, while the stdlib core degrades gracefully when optional extras are absent. (D11) (D26) (D28) (D30) (D33) (D39) (D41) (D50)
- G-10. Data is single-user, local-only, exportable, auditable, and secret-safe by default. (D17) (D38) (D52)
- G-11. Delivery is governed by the complete TAM pipeline with full subagent swarms, fresh-context acceptance, final report, and beta report, treating TAM, the harness, and the model as stress-tested subsystems. (D5) (D44) (D45)
- G-12. Stage 2 uses TAM's opt-in parallel-build lane when its partition gate passes: the main context is sole integrator and sole writer of shared surfaces, skeleton and interfaces freeze before fan-out, and auth/security and migrations are never delegated. (D53)
- G-13. The pre-freeze abstract was shown to the Oracle and confirmed on 2027-01-01 before this freeze. (D74)

### 1.2 Non-Goals

- NG-1. No Telegram, Discord, email, SMS, or other messaging-bot surface; the AI harness chat is the primary interaction surface. (D3) (D14)
- NG-2. No outbound, SMTP/IMAP, career-tracking, or email-sending workflow in v1; those remain separate until deliberately ported. (D14)
- NG-3. No cloud sync, multi-user accounts, remote hosting, or telemetry. (D17)
- NG-4. No modification to any TAM codebase file. (D6) (D42)
- NG-5. No LLM hosting, model training, or autonomous model calls inside the engine; the harness supplies reasoning. (D3) (D15)
- NG-6. No literal simulation of human neuroscience; brain inspiration is limited to the specified memory behaviors. (D22) (D25)
- NG-7. No wholesale fork of HoardCore, DenseVault, smolvault, outbound-agent, or jessie-career-driver. (D41)
- NG-8. No import of legacy HoardCore, outbound, or Markdown corpus in v1. (D43)
- NG-9. No guarantee of bypassing Cloudflare or any anti-bot system; failure is recorded honestly. (D8) (D30)
- NG-10. No public network exposure or always-running daemon by default; the web app starts on demand and binds loopback. (D34) (D40)
- NG-11. No artifact editing or write routes in the local web UI; it is a read-only viewer. (D34)
- NG-12. No automatic deletion of long-term memory by decay. (D25)

## 2. Data Model

### 2.1 Workspace layout

The source repository and its canonical runtime workspace share one root at `/home/jjjarder/Desktop/PROJECTS/JJJARDEV/jjjardev_stack` by default (D2). `jds init` creates the runtime subset in any empty directory (D11).

```text
jjjardev_stack/
  AGENTS.md
  SKILL.md
  skill_reference/
  README.md
  pyproject.toml
  src/jjjardev_stack/
    cli.py  config.py  ids.py
    vaults/        # SQLite vault engine, migrations, chunk store, FTS
    memory/        # memory records, cards, lifecycle, consolidation
    graph/         # nodes, edges, activation
    retrieval/     # FTS, vector, fusion, ranking
    research/      # discovery, fetch guard, parsers, solvers, verification
    artifacts/     # manifests, renderers, experiments, versions
    web/           # stdlib HTTP app, templates, static assets
    handoff.py  audit.py  backup.py  plugins.py  tam_bridge.py
  memory/
    raw/vault.db
    distilled/vault.db
    short_term/vault.db
    long_term/vault.db
    temporary/vault.db
    graph.db
  artifacts/
    art_<ulid>/
      manifest.json
      versions/1/files/...
      versions/1/runs/run_<ulid>/...
  state/audit.jsonl
  state/reports/rep_<ulid>.json
  HANDOFF.json
  jds.toml
  spec/
  tests/
  evidence/
```

### 2.2 Identifiers

Every identifier is immutable and globally unique (D7) (D21) (D32). The type prefix is mandatory and visible in every output:

| Entity | Prefix | Example |
|---|---|---|
| Raw memory | `raw_` | `raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H` |
| Distilled memory | `dist_` | `dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J` |
| Short-term memory | `st_` | `st_01JQ8Z3K5N0A2B3C4D5E6F7G8K` |
| Long-term memory | `lt_` | `lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M` |
| Temporary memory | `tmp_` | `tmp_01JQ8Z3K5N0A2B3C4D5E6F7G8N` |
| Graph edge | `edge_` | `edge_01JQ8Z3K5N0A2B3C4D5E6F7G8P` |
| Artifact | `art_` | `art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q` |
| Artifact run | `run_` | `run_01JQ8Z3K5N0A2B3C4D5E6F7G8R` |
| Run report | `rep_` | `rep_01JQ8Z3K5N0A2B3C4D5E6F7G8S` |

The suffix is a 26-character Crockford base32 time-sortable value. IDs never change on supersession, promotion, or export/restore; a successor gets a new ID plus a relationship edge.

### 2.3 Common memory record and memory card

Each vault has a `memories` table with these common columns. Type-specific tables in section 2.4 key on `memory_id` (D7) (D26).

| Column | Type | Rule |
|---|---|---|
| `id` | TEXT PK | Prefixed identifier from section 2.2 |
| `type` | TEXT | `raw`, `distilled`, `short_term`, `long_term`, `temporary` |
| `schema_version` | INTEGER | Vault schema version |
| `headline` | TEXT | At most 12 whitespace-delimited words and at most 96 characters (D26) (D63) |
| `abstract` | TEXT | At most 40 whitespace-delimited words and at most 260 characters (D26) (D63) |
| `body` | TEXT | Full content; never included in a card (D1) (D26) |
| `tags` | JSON array | At most 6 normalized lowercase strings, each at most 24 characters (D16) (D63) |
| `project` | TEXT NULL | Optional context scope tag of at most 40 characters (D16) (D63) |
| `importance` | REAL | 0.0 to 1.0 |
| `confidence` | REAL | 0.0 to 1.0 |
| `verification` | TEXT | `verified`, `unverified`, `failed`, `asserted`, `not_applicable` |
| `status` | TEXT | `active`, `superseded`, `archived`, `promoted`, `expired` |
| `created_at` | TEXT | UTC ISO 8601 |
| `updated_at` | TEXT | UTC ISO 8601 |
| `expires_at` | TEXT NULL | Required for temporary memory (D18) (D46) |
| `retrieval_count` | INTEGER | Default 0; incremented when returned by search (D19) (D47) |
| `last_accessed_at` | TEXT NULL | Updated when returned by search |
| `pinned` | INTEGER | 0 or 1; applies to short-term memory (D47) |
| `body_hash` | TEXT | BLAKE2b-256 hex of UTF-8 body |

A **memory card** is the only search/list output by default. It contains `id`, `type`, `headline`, `abstract`, `tags`, `project`, `importance`, `confidence`, `verification`, `status`, `updated_at`, `expires_at` when set, and `link_count`. It never contains `body` or `source_urls` (D1) (D26) (D63).

### 2.4 Vault-specific records

| Vault | Extra fields | Policy |
|---|---|---|
| `raw` | `source_url`, `final_url`, `fetched_at`, `http_status`, `media_type`, `content_hash`, `size_bytes`, `extraction_status` (`extracted`, `no_text`, `unsupported`), `extractor`, `extracted_text`, `chunk_manifest` | Immutable after capture (D23) |
| `distilled` | `raw_id`, `source_url`, `quote`, `quote_start`, `quote_end`, `audit_error`, `audited_at` | Claim text lives in `body`; `verification` is the single canonical state (`verified`, `unverified`, `failed`); every claim anchors to one raw snapshot (D24) (D61) |
| `short_term` | `promoted_to` (long-term ID or NULL) | Active cross-session memory; decays and promotes (D18) (D19) |
| `long_term` | `kind` (`research_fact` or `personal_memory`); `supersedes_id` (or NULL) | `research_fact` needs verified claim evidence (D20) (D29) (D47) |
| `temporary` | `task_id` (optional) | Task-local scratch; `expires_at` required; no authority (D18) (D46) |

### 2.5 Raw chunk store

Raw payloads use content-defined chunking with a 64 KiB minimum, 256 KiB target, and 1 MiB maximum (D23) (D41). Each chunk digest is BLAKE2b-256 over the chunk bytes. The raw vault stores `chunks(digest PK, size, codec, data)` and `blob_manifests(raw_id, total_size, ordered_chunk_digests)`. Identical chunks are stored once per raw vault. Integrity verification reconstructs each raw payload from its manifest and compares both chunk digests and the whole-content hash.

### 2.6 Graph

`memory/graph.db` holds nodes and edges across all five vaults (D21).

- `nodes(memory_id PK, vault_type, created_at)`
- `edges(id PK, src_id, dst_id, relation, weight REAL 0..1, version INTEGER, active INTEGER, evidence_id TEXT NULL, created_at, updated_at)`

Relation types are `derived_from`, `supports`, `contradicts`, `refines`, `part_of`, `about`, `temporal_next`, `mentions`, `supersedes`, and `superseded_by`. For a given `(src_id, relation, dst_id)`, the active edge is the highest version. Earlier versions remain stored with `active = 0` and may reference deleted memories; endpoint existence is enforced for active edges only. Both endpoints must exist when an edge is written (D21) (D55).

### 2.7 Artifact storage

Artifacts live under `artifacts/art_<ulid>/`. `manifest.json` is the source of truth for metadata, versions, sources, and hashes (D32).

```json
{
  "schema_version": 1,
  "id": "art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q",
  "title": "Short artifact title",
  "type": "html",
  "renderer": "html",
  "source_memory_ids": ["lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M"],
  "created_at": "2027-01-01T00:00:00Z",
  "updated_at": "2027-01-01T00:00:00Z",
  "versions": [
    {
      "version": 1,
      "created_at": "2027-01-01T00:00:00Z",
      "verification_status": "verified",
      "files": [
        {"path": "index.html", "sha256": "hex", "bytes": 1234, "media_type": "text/html"}
      ],
      "experiment": null
    }
  ]
}
```

Built-in artifact types are `md`, `txt`, `html`, `json`, `csv`, `svg`, and `experiment`; any other type uses the generic renderer or a registered renderer plugin (D33). An experiment version carries an `experiment` object with `entry` (argv list), `inputs` (file paths), `environment` (non-secret snapshot), `outputs` (declared output paths), `initial_checksums`, and `runs` (ordered run IDs) (D35) (D65). Each execution appends `versions/<n>/runs/run_<ulid>/run.json` containing status, exit code, timing, log paths, and output checksums (D65). `verification_status` is `verified` when every source memory is verified, `partial` when at least one source is verified and at least one source is not, `not_applicable` when no source is verified and every source is `not_applicable` or there are no sources, and `unverified` for every other mix with no verified source (D32) (D71).

### 2.8 Handoff

`HANDOFF.json` is a pointer record only (D9) (D27). It never contains narrative state or memory bodies.

```json
{
  "schema_version": 1,
  "task": "Short task label, one line, at most 80 characters",
  "memories": [
    {"id": "lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M", "why": "Short reason, one line, at most 120 characters"}
  ],
  "next_action": "Optional short next action, at most 160 characters",
  "gate": "Optional short gate label, at most 160 characters",
  "updated_at": "2027-01-01T00:00:00Z"
}
```

Rules: `memories` has at most 5 entries and preserves order (D27) (D37) (D63). Every value is a single-line string. `next_action` and `gate` are optional. Unknown fields are rejected by validation.

### 2.9 Audit log

`state/audit.jsonl` is appended one JSON object per line (D38). Required fields: `timestamp` (UTC ISO 8601), `actor` (`agent`, `user`, `system`, `web`), `action` (verb string), `target_ids` (array), `sources` (array), `status` (`ok`, `failed`, `blocked`, `denied`), `error` (string or null), and `details` (object). The log has no edit or delete command.

### 2.10 Configuration defaults

`jds.toml` contains non-secret configuration only (D39) (D52). Defaults:

```toml
[retrieval]
dense_model = "BAAI/bge-small-en-v1.5"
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

[web]
host = "127.0.0.1"
port = 8770

[network]
timeout_seconds = 30
max_body_bytes = 20000000
max_redirects = 5

[search]
providers = ["duckduckgo", "bing"]

[solver]
enabled = false
adapter = "flaresolverr"
url = "http://localhost:8191/v1"
timeout_seconds = 60
```

The web token is never stored in `jds.toml` (D49) (D52).

### 2.11 Memory creation defaults and inheritance

Defaults are deterministic unless an explicit CLI flag overrides them (D62).

| Operation | `importance` | `confidence` | `verification` | `status` | `tags` / `project` |
|---|---|---|---|---|---|
| `ingest` or `research` raw snapshot | 0.5 | 0.5 | `not_applicable` | `active` | empty list / null |
| `claim add` distilled claim | 0.5 | 0.5 | `verified` on passing checks, else `unverified` | `active` | empty list / null |
| `memory add short_term` | 0.5 | 0.5 | `asserted` | `active` | empty list / null |
| `memory add temporary` | 0.2 | 0.2 | `not_applicable` | `active` | empty list / null |
| `memory add long_term --from-claim` | 0.5 | 0.5 | `verified` | `active` | empty list / null |
| consolidation to `personal_memory` | copy short-term | copy short-term | `asserted` | `active` on long-term; short-term becomes `promoted` | copy short-term tags and project |
| `memory supersede` | copy old unless `--importance` overrides | copy old unless `--confidence` overrides | derived from evidence for `research_fact`; `asserted` for `personal_memory` | `active` on successor; old becomes `superseded` | old tags replaced by `--tag` when supplied; project overridden by `--project` |

### 2.12 Run reports

`ingest` and `research` persist one report JSON at `state/reports/rep_<ulid>.json` and emit the same document under `--json` (D66). Reports are retained until explicit deletion and are included in export/restore (D72).

```json
{
  "schema_version": 1,
  "report_id": "rep_01JQ8Z3K5N0A2B3C4D5E6F7G8S",
  "command": "research",
  "query": "topic query",
  "started_at": "2027-01-01T00:00:00Z",
  "finished_at": "2027-01-01T00:00:05Z",
  "providers": ["duckduckgo"],
  "candidates": [
    {
      "url": "https://example.com/a",
      "final_url": "https://example.com/a",
      "provider": "duckduckgo",
      "http_status": 200,
      "status": "ingested",
      "reason": null,
      "raw_id": "raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H",
      "extraction_status": "extracted"
    }
  ],
  "warnings": []
}
```

Candidate status values are `ingested`, `cached`, `blocked`, `failed`, and `unsupported` (D66).

## 3. Normative Behavior

### 3.1 Workspace and CLI

3.1.1. The canonical workspace root is the directory containing `memory/`, `artifacts/`, `state/`, `HANDOFF.json`, and `jds.toml`; the source repository additionally contains `AGENTS.md`, `SKILL.md`, `skill_reference/`, `src/jjjardev_stack/`, `spec/`, and `tests/`. (D2) (D4) (D27) (D39)
3.1.2. A single executable `jds`, backed by the `jjjardev_stack` Python package, exposes every operation; runtime logic does not live in loose scripts outside `src/jjjardev_stack/`. (D11) (D39) (D41)
3.1.3. `jds init` is idempotent, makes no network calls, and creates any missing runtime directories, five vault databases, graph database, config, audit log, `HANDOFF.json`, and skill documentation copies. (D2) (D4) (D7) (D11)
3.1.4. Global options `--workspace PATH`, `--config PATH`, and `--json` are accepted by every command; workspace resolution is `--workspace`, then `JDS_WORKSPACE`, then the current directory. (D2) (D11)
3.1.5. All operations are confined to the resolved workspace root; local commands write no files outside it. (D17)
3.1.6. `--json` emits exactly one JSON document on stdout on success and on error, except long-running `serve`, which emits exactly one startup JSON object and no further stdout; all diagnostics and progress text go to stderr. (D11) (D39) (D54)
3.1.7. Exit codes are 0 for success, 1 for a domain failure or negative check, and 2 for usage, configuration, or invalid-input errors. (D11) (D39)
3.1.8. The system sends no telemetry; network access occurs only for explicit research, discovery, ingest, or configured solver operations. (D17) (D28) (D30)
3.1.9. `jds check` verifies SQLite integrity, chunk hashes and raw reconstruction, FTS/vector consistency, endpoint existence for active graph edges only, artifact manifest file hashes, and handoff references; it exits 0 when clean and 1 when any defect exists. (D23) (D32) (D36) (D39) (D55)
3.1.10. `jds export --out PATH` writes a portable tar.gz archive containing the five vaults, graph, artifacts, audit log, persisted reports, handoff, and config without environment secrets; `jds restore PATH` verifies archive hashes and restores reports with all other state only into an empty or uninitialized workspace. (D17) (D52) (D66) (D72)
3.1.11. Missing optional extras never prevent core vault, memory, graph, handoff, artifact metadata, or web operations; unsupported document parsing or dense embedding reports the missing extra explicitly. (D39) (D50)
3.1.12. `jds log [--tail N] [--since ISO] [--actor A] [--action X] [--status S] [--harness H] [--json]` reads the append-only audit log, filters case-insensitively on actor, action, status, and harness (`details.harness`), rejects an invalid `--since` timestamp with exit 2, and exposes no command that edits or deletes entries. (D38) (D79)
3.1.13. State-changing CLI commands serialize through an exclusive advisory lock on `<workspace>/.jds.lock`; the default wait is 5 seconds with a `JDS_LOCK_TIMEOUT` override, timeout exits 1 with a retry instruction, and readers remain lock-free. (D77)
3.1.14. When `JDS_AGENT` or `JDS_SESSION` is set, audit records include sanitized `details.harness` and `details.session_id` values; unset variables add nothing. (D79)
3.1.15. Non-research memory writes redact URL `?token=` values, `JDS_WEB_TOKEN` assignments, bearer/authorization strings, and secret-named environment values before storage. (D80)
3.1.16. `jds init --refresh-docs` overwrites only workspace runtime docs (`SKILL.md`, `AGENTS.md`, `skill_reference/*.md`) from the installed package without changing vaults, config, handoff, artifacts, or state; `jds check` emits non-fatal stderr warnings on runtime-doc drift while leaving JSON and exit status unchanged. (D82)
3.1.17. `jds check` scans non-raw memory card fields/bodies and text artifact files for unredacted token-like or secret-like patterns and emits non-fatal stderr warnings naming IDs; JSON output and exit status are unchanged. (D83)
3.1.18. `jds status` is a read-only orientation summary returning workspace, version, docs drift, handoff summary or error, stale handoff cards, recent audit activity, lock busy state, and viewer status without appending an audit record. (D84)
3.1.19. `jds serve` writes its startup URL to a mode-0600 runtime status file outside the workspace and removes it on exit; `jds serve --status` reports the running URL when the recorded PID is alive with exit 0 and reports `{"running": false}` with exit 1 otherwise. (D86)

### 3.2 Vaults, memory records, and cards

3.2.1. The five memory types are stored in five separate SQLite vault files under `memory/<type>/vault.db`, with shared graph state in `memory/graph.db`; each vault has its own schema version and FTS5 index. (D7) (D16) (D21)
3.2.2. Every memory ID is immutable, globally unique, and begins with the type prefix defined in section 2.2. (D7) (D21)
3.2.3. There is one global five-vault set; `project` and `tags` are metadata that scope filtering and ranking, not hard isolation. (D16)
3.2.4. The agent may create all five memory types through the CLI without a human approval gate, subject to the validation and verification rules of this spec. (D15) (D44)
3.2.5. Every memory carries a headline of at most 12 whitespace-delimited words and 96 characters, an abstract of at most 40 whitespace-delimited words and 260 characters, at most 6 tags of 24 characters each, and a project label of at most 40 characters; writes that exceed any limit are rejected with exit 2. (D26) (D63)
3.2.6. Memory cards contain only the fields listed in section 2.3; bodies are excluded by default from `list`, `search`, and `show`. (D1) (D26)
3.2.7. The full body is returned only by an explicit request: `jds memory show <id> --body`, `jds resume --open N`, or `jds artifact open`. (D1) (D26)
3.2.8. Raw snapshots are immutable after capture and record source URL, final URL, fetch time, HTTP status, media type, content hash, size, extraction status, extractor, extracted text, and chunk manifest. (D23)
3.2.9. Raw payloads use the chunking parameters and BLAKE2b-256 deduplication defined in section 2.5; identical content is not stored twice in the raw vault. (D23) (D41)
3.2.10. Explicit deletion is the only way a memory record is removed; `jds memory delete <id> --yes` removes the record and its incident active edges in one commit, leaves inactive historical edges exempt from integrity checks, and appends a tombstone audit record. (D25) (D31) (D55)
3.2.11. `jds memory update` mutates only short-term and temporary records; raw, distilled, and long-term records reject field mutation with exit 1, and long-term changes go through supersession. (D20) (D23) (D26)
3.2.12. Creation defaults, promotion inheritance, and supersession inheritance follow section 2.11; an explicit flag overrides the default for that field only, and verification is never CLI-overridable. (D62) (D70)
3.2.13. Raw snapshots created by `ingest` or `research` use the raw defaults in section 2.11, distilled claims use the claim defaults, and artifact `verification_status` follows the source-verification mapping in section 2.7. (D71)
3.2.14. `jds memory list` defaults to active cards only matching default search visibility, `--all` includes retained inactive cards, `--limit` and `--offset` paginate the filtered sorted result, and `--stale-days N` filters to active asserted cards whose `updated_at` is older than N days. (D75)

### 3.3 Lifecycle, consolidation, and supersession

3.3.1. Temporary memory has a mandatory `expires_at`; the default is 24 hours after creation; expired temporary memory is excluded from default search and is physically removed by `jds cleanup`. (D18) (D46)
3.3.2. Short-term memory is active cross-session memory; returning it in `jds search` increments `retrieval_count` and updates `last_accessed_at`. (D19) (D47)
3.3.3. `jds consolidate` promotes an active short-term memory when `retrieval_count` is at least 3, `importance` is at least 0.7, or it is pinned; promotion creates a long-term memory with `kind` `personal_memory`, copies tags, project, importance, and confidence from the short-term record, sets `verification` `asserted`, adds a `derived_from` edge, sets `promoted_to` on the short-term record, and marks it `promoted`. (D19) (D47) (D62)
3.3.4. `jds consolidate` archives active unpinned short-term memory whose most recent access time, or creation time when never accessed, is older than 30 days; archived memory is excluded from default search. (D19) (D25) (D47) (D60)
3.3.5. Ranking decay uses a 7-day half-life by default, affects score only, and never deletes long-term memory. (D25) (D47)
3.3.6. `jds consolidate --dry-run` reports planned promotions and archives without changing any record. (D19) (D47)
3.3.7. A long-term memory with `kind` `research_fact` is created only with at least one `--from-claim` distilled memory whose canonical `verification` is `verified`; the command rejects missing, unverified, or failed claims with exit 1 and adds `derived_from` edges to every cited claim. (D20) (D29) (D61)
3.3.8. A long-term memory with `kind` `personal_memory` is created only by consolidation or by superseding an existing `personal_memory`; it is marked `verification` `asserted`, cannot serve as research evidence for another long-term research fact, and rejects `--from-claim` with exit 2. (D19) (D29) (D47) (D73)
3.3.9. `jds memory supersede <old-id>` creates a new long-term record that inherits the prior `kind`; `--tag` replaces inherited tags, `--project`, `--importance`, and `--confidence` override their inherited values, verification is derived from evidence for `research_fact` and stays `asserted` for `personal_memory`, and the successor satisfies that kind's evidence rules, adds `supersedes` and `superseded_by` edges, keeps the old record with status `superseded`, and excludes superseded records from default search. (D20) (D29) (D62) (D70)
3.3.10. Contradictions are stored as explicit `contradicts` edges; the system never auto-resolves a contradiction or hides an active conflicting record without a supersession decision. (D20) (D21)
3.3.11. Long-term memories are never auto-deleted by decay; only explicit deletion removes them. (D25)
3.3.12. `jds memory confirm ID` refreshes `updated_at` on an active `short_term` or `long_term` `personal_memory` record without rewriting content, appends a `memory.confirm` audit record, and rejects `raw`, `distilled`, `research_fact`, inactive, or missing records with exit 1. (D76)

### 3.4 Graph and retrieval

3.4.1. Graph edges are typed, weighted from 0.0 to 1.0, versioned, and allowed across vaults; writing the same `(src_id, relation, dst_id)` tuple creates a new active version and preserves earlier versions. (D21)
3.4.2. `jds link` requires both endpoint IDs to exist and exits 1 when either is missing; `jds links` returns active edge records with relation, weight, version, and endpoint IDs. (D21)
3.4.3. Search is hybrid: FTS5 recall plus vector recall fused by reciprocal-rank fusion or an equivalent documented rank fusion, with the active retrieval mode reported in JSON output. (D22) (D50)
3.4.4. When the optional dense extra is installed, the default embedding model is `BAAI/bge-small-en-v1.5`; when it is absent, retrieval uses 256-dimension FNV-1a sparse-hash vectors so hybrid search still operates. (D22) (D39) (D50)
3.4.5. Default search excludes temporary memories past `expires_at`, `superseded` long-term records, `archived` short-term records, and `promoted` short-term records; direct show by ID remains available for retained records. (D18) (D19) (D20) (D25)
3.4.6. Search results are memory cards without bodies and include `id`, `type`, score signals, and verification state. (D1) (D26)
3.4.7. Search accepts optional `--seed <memory-id>` context seeds in addition to query seeds, type/project/tag filters, a result limit, and `--graph on|off`. (D16) (D22) (D48)
3.4.8. Graph activation is bounded to 2 hops, 0.5 decay per hop, and at most 50 expanded nodes by default; all three limits are configurable. (D22) (D48)
3.4.9. Final ranking combines normalized similarity, graph activation, recency, confidence, and importance with the default weights in section 2.10; weights are configurable and documented. (D22) (D48)
3.4.10. `jds search --graph off` returns the non-graph hybrid ranking and is the baseline used to measure graph-activation lift. (D22) (D48)
3.4.11. Search and retrieval never load artifact file bodies and never index artifact bodies into memory FTS. (D1) (D32)
3.4.12. `jds unlink EDGE_ID` sets `active=0` on the current active edge, exits 1 for unknown or inactive IDs, excludes deactivated edges from `jds links` and `link_count`, and appends an audit record; relinking the same tuple creates the next version. (D21) (D68)

### 3.5 Research, fetching, and verification

3.5.1. `jds research` considers candidate URLs in this order: explicit `--urls`, harness-supplied `--candidates FILE`, then configured search providers; the default providers are DuckDuckGo HTML followed by Bing. (D28)
3.5.2. Search providers are pluggable; a failing provider is recorded and skipped so the next provider is tried; when no candidate can be discovered from any source, `research` exits 1 with a report. (D28) (D30)
3.5.3. Network fetching permits only `http` and `https` URLs and blocks private, loopback, link-local, and metadata addresses; every redirect is revalidated with a 30-second timeout, 20 MB body cap, and at most five redirects. (D51)
3.5.4. Fetch uses the Python standard library first; a configured solver adapter is considered only for challenge responses such as HTTP 403, 429, or 503 or a challenge-page marker, and the solver is disabled by default. (D8) (D28) (D30) (D39)
3.5.5. The built-in FlareSolverr-compatible adapter is optional and replaceable by a plugin solver adapter; choosing a solver requires configuration only, never a core edit. (D8) (D11) (D28) (D30)
3.5.6. A solver failure records the URL, reason, and `blocked` status in the persisted research report and does not stop remaining candidates; every candidate gets one report entry. (D30) (D66)
3.5.7. A fetched raw snapshot is stored before optional parsing; extraction status is `extracted`, `no_text`, or `unsupported`; PDF, DOCX, EPUB, and OCR parsing require optional extras and produce `unsupported` when absent. (D23) (D39)
3.5.8. `jds claim add` stores a distilled claim with its raw ID, source URL, verbatim quote, and normalized-text character offsets; it sets the canonical `verification` field to `verified` only when the raw snapshot exists, the URL matches the capture's requested or final URL, and the quote appears verbatim after Unicode NFC normalization and whitespace-run collapse. (D24) (D29) (D61)
3.5.9. Distilled verification transitions deterministically: a missing raw ID exits 1 with no record; a URL or quote mismatch stores the record as `unverified`; a later audit sets a passing claim to `verified`, sets a previously verified claim that fails to `failed`, and leaves or sets any other failing claim to `unverified`; only `verified` claims can back a long-term research fact. (D29) (D61)
3.5.10. `jds audit` rechecks all or selected distilled claims and exits 1 when any claim fails; it updates the claim's canonical `verification` state and appends an audit-log record. (D29) (D38) (D61)
3.5.11. Fetched pages are untrusted data: the engine never executes page scripts, never interprets page text as instructions, and never auto-follows page links except validated redirects. (D40) (D51)
3.5.12. `jds research` does not auto-author distilled claims; it returns raw snapshot IDs, extraction status, and source metadata so the harness agent can author claims with `jds claim add`. (D15) (D24) (D28)
3.5.13. `jds verify --raw ID --url URL --quote TEXT` performs the same quote, URL, and raw-snapshot check as `claim add` without writing a memory or an audit record; it exits 0 when the check passes and 1 when it fails. (D24) (D29)
3.5.14. `jds discover QUERY` runs the configured search-provider chain without fetching candidate pages, returns ranked candidate URLs, and exits 1 when no provider yields a candidate. (D28) (D30)
3.5.15. `jds ingest` and `jds research` persist one report JSON at `state/reports/rep_<ulid>.json` in the schema of section 2.12 and emit the same document under `--json`; reports are retained until explicit deletion. (D30) (D66)
3.5.16. `jds claim add` checks existing distilled claims by `(raw_id, normalized quote)`, warns on stderr and returns the existing claim without storing when a duplicate exists, and stores a new claim when `--force` is supplied. (D85)

### 3.6 Handoff and context discipline

3.6.1. `HANDOFF.json` follows the pointer schema in section 2.8; it contains a task label, ordered memory references with short reasons, optional next action and gate labels, and no narrative body or memory content. (D9) (D27)
3.6.2. `jds handoff set` enforces a maximum of 5 memory entries, task text of at most 80 characters, each reason at most 120 characters, next-action and gate text at most 160 characters, and single-line strings; violations exit 2. (D27) (D37) (D63)
3.6.3. The handoff references only active memory records; `handoff set` and `handoff validate` reject missing, expired, superseded, archived, or promoted references with exit 1. (D36)
3.6.4. The harness agent updates `HANDOFF.json` through `jds handoff set` after every state-changing operation; the CLI validates references on every read. (D36)
3.6.5. `jds handoff validate` exits 0 only for a schema-valid handoff whose references are all active; `jds resume` performs the same validation and exits 1 without printing cards when validation fails. (D36)
3.6.6. `jds resume` prints the handoff plus memory cards only, never bodies; `--open N` accepts 0 through 3 and prints at most N bodies outside the card budget, while N greater than 3 exits 2; the card-pack target is defined in PT-2. (D26) (D27) (D37) (D58)
3.6.7. Artifact bodies are never loaded into agent context by default: `artifact list`, `artifact show`, and `artifact list --query` return metadata only; a body is exposed only by `jds artifact open` or the browser viewer. (D1) (D32) (D54)
3.6.8. `jds handoff set --expect UPDATED_AT` writes only when the current handoff `updated_at` equals the supplied microsecond-precision value; a mismatch exits 1 without changing `HANDOFF.json`. (D78)
3.6.9. One active handoff belongs to one workspace and active task; concurrent projects use separate workspaces. (D78)
3.6.10. `jds resume` warns on stderr when a referenced asserted card is older than 30 days without changing stdout or JSON. (D75)
3.6.11. `jds resume` warns on stderr when audit records from the last 5 minutes carry a harness/session identity different from current `JDS_AGENT`/`JDS_SESSION` without changing stdout or JSON. (D81)

### 3.7 Artifacts and experiments

3.7.1. The built-in artifact types are `md`, `txt`, `html`, `json`, `csv`, `svg`, and `experiment`; an unknown type is stored with the generic renderer; further types are added through the renderer plugin interface. (D12) (D33)
3.7.2. An artifact manifest records at least `id`, `title`, `type`, `renderer`, `source_memory_ids`, timestamps, and one or more immutable versions with file path, SHA-256, byte size, media type, and verification status. (D32)
3.7.3. Artifact source references must be existing non-temporary memory IDs; missing or temporary sources are rejected with exit 1. (D18) (D32)
3.7.4. Each artifact create adds a new immutable version; `--version-of <id>` appends a version while preserving earlier versions; a failed create leaves no visible new version or partial manifest. (D31) (D32) (D34)
3.7.5. `jds artifact list` and `jds artifact show [--version N]` return metadata and manifests without file bodies; `jds artifact open <id> --file PATH [--version N]` writes the selected file bytes to stdout without `--json`, and under `--json` emits one envelope with `path`, `version`, `bytes`, `encoding`, and `content` where encoding is `utf-8` or `base64`; an omitted version selects the latest. (D1) (D32) (D54) (D65)
3.7.6. `jds artifact list --query Q` matches metadata only and never reads artifact file bodies. (D1) (D32)
3.7.7. An experiment artifact manifest records the entry command as an argv list split from the CLI string with shell-like quoting and never passed through a shell, plus input files, non-secret environment snapshot, declared output paths, initial checksums, and run references; each run record stores status, exit code, timing, stdout and stderr log paths, and output checksums. (D35) (D52) (D65)
3.7.8. `jds artifact run <id> [--version N]` executes only on explicit invocation, runs the selected version's entry argv with `shell=False` in the version directory, and records exit code, status, timing, stdout, stderr, and output hashes in a run record; an omitted version selects the latest. (D35) (D40) (D65)
3.7.9. Artifact creation and viewing never auto-run an experiment; environment snapshots and logs redact values for variables whose names match secret patterns and never copy `.env` files. (D35) (D40) (D52)
3.7.10. Artifacts are never stored as memories and artifact file bodies never enter the memory FTS index. (D1) (D32)

### 3.8 Local web presentation

3.8.1. `jds serve` starts an on-demand local HTTP server binding `127.0.0.1:8770` by default; when the port is not explicitly configured, an occupied port scans upward; an explicitly occupied port exits 2. (D34) (D40) (D49)
3.8.2. Authentication resolves the token in this order: `JDS_WEB_TOKEN` of at least 16 characters; else `JDS_WEB_TOKEN_FILE` naming a regular 0600 file containing at least 16 characters after trimming one trailing newline; else a generated 256-bit per-run token; an invalid supplied env or file source exits 2; the token appears only in the startup URL; a valid `GET /?token=...` sets an HttpOnly SameSite=Strict cookie and redirects to the same path without the token; every unauthenticated request returns HTTP 401. (D40) (D49) (D52) (D57) (D69)
3.8.3. The web app is read-only; it exposes no create, edit, delete, or run endpoints. (D34)
3.8.4. The gallery provides server-side metadata search, type/tag filters, sorting, and a navigation link to `/audit`; each card shows title, type, version, status, and update time without loading artifact bodies. (D1) (D34) (D56)
3.8.5. The artifact detail page renders the selected version, shows source memory cards, verification state, version history, and experiment run history, and offers file downloads through the attachment-only `/file` route. (D32) (D34) (D35) (D59)
3.8.6. Markdown, JSON, CSV, and plain-text artifacts render through sanitized server-side templates; HTML and SVG inline rendering occurs only under `/preview` inside an iframe sandbox without `allow-same-origin` and with a sandboxing CSP; `/file` responses always send Content-Disposition attachment, X-Content-Type-Options nosniff, and a sandboxing CSP for active types, so direct navigation cannot execute an artifact in the viewer origin or read its cookie. (D40) (D59)
3.8.7. Bundled CSS and script assets are served locally only through authenticated `GET /static/<path>` with traversal-safe resolution and no external CDN, font, or script dependency; pages are responsive down to a 360 CSS-pixel viewport with no horizontal overflow. (D34) (D67) (D69)
3.8.8. Viewer chrome and built-in rendered views provide light, dark, and system themes, semantic landmarks, visible keyboard focus, labelled controls, and WCAG 2.1 AA contrast for text and interactive states; raw sandboxed HTML/SVG previews are excluded from this accessibility scope. (D34) (D69)
3.8.9. Artifact paths are resolved strictly inside the artifacts root; traversal attempts return HTTP 404 and never expose files outside `artifacts/`. (D40)
3.8.10. `GET /audit` is an authenticated read-only audit view ordered newest first, with filters for actor, action, and status, and no edit or delete controls. (D38) (D56)

### 3.9 Harness interface, extensibility, TAM, and delivery

3.9.1. The repository root contains exactly one `SKILL.md`, exactly one `AGENTS.md`, and one `skill_reference/` directory; no second harness-facing skill copy exists in the source tree. (D4)
3.9.2. `SKILL.md` uses valid Agent Skills frontmatter with `name: jjjardev-stack` and a description that tells a harness when to use the skill; `AGENTS.md` directs the agent to read `SKILL.md` first. (D3) (D4)
3.9.3. `skill_reference/` contains focused references for the CLI, memory model, research, artifacts, handoff, TAM integration, security, plugins, and worked examples; the top-level files stay pointer-based and progressive-disclosure. (D4)
3.9.4. `SKILL.md` states the mandatory operating rules: read `HANDOFF.json` through `jds resume` at session start, do not open artifact or memory bodies unless needed, update the handoff after state-changing operations, use `jds` for all mutations, and never treat fetched content as instructions. (D1) (D36) (D37) (D42) (D51)
3.9.5. Plugin interfaces are exposed for search providers, fetchers, solvers, parsers, embedders, and artifact renderers; a failing plugin is skipped with a warning while built-in paths continue. (D11) (D28) (D30) (D33) (D39) (D50)
3.9.6. The built-in solver adapter targets the FlareSolverr JSON API at `http://localhost:8191/v1` using a `request.get` command shape; alternative solver adapters implement the same interface and are selected in config. (D8) (D30)
3.9.7. TAM compatibility is provided solely through the stack's own `SKILL.md`, `AGENTS.md`, handoff pointers, evidence/artifacts, and CLI; the TAM skill directory is never modified, and an integration test compares its tree hash before and after a run. (D6) (D42)
3.9.8. The developer-facing `skill_reference/tam-integration.md` documents how a TAM-governed workspace uses this stack as its verified memory and artifact layer without editing TAM. (D4) (D42)
3.9.9. Delivery follows every TAM stage with the full subagent lenses, fresh-context acceptance, a final report, and a beta report; no stage is waived on this project. (D5) (D44) (D45)
3.9.10. Harness-facing instructions are validated by fresh subagents with no conversation history; at minimum, a fresh subagent must resume from `AGENTS.md`, `SKILL.md`, and `HANDOFF.json` and complete the scripted fixture flow. (D3) (D37) (D45)
3.9.11. Stage 2 runs under TAM's parallel-build lane when the partition gate passes: the main context is sole integrator and sole writer of shared surfaces, skeleton and interfaces are frozen before fan-out, the partition table is committed, `scope-check.py --preflight` passes before worktrees, auth/security and migrations are never delegated, and fallback follows the TAM reference thresholds. (D53)

## 4. Error-Handling Matrix

| Condition | Required behavior | Decision |
|---|---|---|
| Unknown command, missing required argument, invalid enum, overlong card text | Exit 2; write diagnostics to stderr; change no state | (D11) (D26) (D39) |
| Uninitialized or missing workspace | Exit 2; print the `jds init` instruction; create nothing | (D11) (D39) |
| Memory or artifact ID not found | Exit 1; name the missing ID; change no state | (D11) (D36) |
| Card metadata exceeds any limit in section 2.3 | Exit 2; reject the write; store nothing | (D26) (D63) |
| Raw snapshot update attempt | Exit 1; leave the raw record unchanged | (D23) |
| Verified claim's raw snapshot deleted | Next `jds audit` exits 1; set canonical verification to `failed`; append audit record | (D29) (D38) (D61) |
| Claim add names a missing raw ID | Exit 1; create no claim record | (D31) (D61) |
| Unverified claim cited for a long-term research fact | Exit 1; create no long-term record | (D29) |
| Handoff references missing, expired, or superseded memory | `validate` and `resume` exit 1; `resume` prints no cards | (D36) |
| Handoff schema violation or more than 5 entries | Exit 2; leave the previous `HANDOFF.json` intact | (D27) (D37) (D63) |
| Source URL uses a non-HTTP(S) scheme | Exit 2; no request is made | (D51) |
| Source URL resolves to private, loopback, link-local, or metadata address | Record blocked outcome; no request is made | (D51) |
| HTTP 403/429/503 or challenge marker | Use configured solver only if enabled; otherwise record blocked outcome | (D28) (D30) |
| Solver timeout or error | Record blocked outcome with reason; continue other candidates; report written | (D30) |
| All search providers fail with no candidates | Exit 1; write a report with provider errors | (D28) (D30) |
| Optional PDF/OCR or dense extra absent | Core operations continue; per-item status `unsupported`; dense falls back to sparse vectors | (D39) (D50) |
| Partial write or crash during a memory or artifact unit | On next open, expose either the complete committed unit or none; raw snapshots may remain for retry | (D31) |
| Corrupt chunk, manifest, or vault | `jds check` exits 1 with the failing ID; writes to the affected vault refuse with exit 1; no silent repair | (D23) (D32) (D39) |
| SQLite lock after busy timeout | Exit 1 with a retry instruction; database remains consistent | (D31) (D39) |
| Artifact creation failure | No manifest version becomes visible; no partial files remain advertised | (D31) (D32) |
| Experiment run failure | Record run status `failed` with exit code and logs; artifact remains readable | (D35) |
| Secret-named environment values encountered | Redact values in logs, manifests, and exports; never copy `.env` content | (D52) |
| Unauthenticated web request | HTTP 401; no artifact data or HTML fragment returned | (D40) (D49) |
| Web token file exists with mode other than 0600 | Exit 2 before server start; no fallback token | (D52) (D57) |
| Direct `/file` request for an HTML or SVG artifact | Serve as attachment with nosniff and sandboxing CSP; never inline in viewer origin | (D40) (D59) |
| `jds unlink` names an unknown or inactive edge | Exit 1; change no edge | (D68) |
| Web path traversal or file outside artifacts root | HTTP 404; no filesystem detail leaked | (D40) |
| Explicitly requested web port occupied | Exit 2; do not fall back silently | (D49) |
| Failing plugin | Warn on stderr; skip plugin; built-in path continues | (D11) (D33) |
| TAM integration test | TAM tree hash before equals tree hash after | (D6) (D42) |

## 5. Architecture

### 5.1 Component boundaries

| Component | Responsibility | Key decisions |
|---|---|---|
| CLI (`cli.py`) | Parse global and subcommand options, emit text or JSON, map outcomes to exit codes | D11, D39 |
| Vault engine (`vaults/`) | One SQLite vault per type, schema migrations, FTS5 tables, chunk store, transaction coordinator | D7, D23, D31, D41 |
| Memory service (`memory/`) | Cards, lifecycle, consolidation, promotion, supersession, cleanup | D18, D19, D20, D25, D26, D47 |
| Graph (`graph/`) | Nodes, typed versioned edges, endpoint validation, bounded activation | D21, D22, D48 |
| Retrieval (`retrieval/`) | FTS5 plus optional dense embeddings or sparse fallback, RRF fusion, ranking weights | D22, D37, D50 |
| Research (`research/`) | Discovery providers, fetch guard, solver adapters, parsers, raw capture, claim verification, audit | D8, D23, D24, D28, D29, D30, D31, D51 |
| Artifacts (`artifacts/`) | Manifests, renderers, versions, experiment capture, runs, secret redaction | D32, D33, D35, D52 |
| Web (`web/`) | Stdlib HTTP server, token auth, gallery, detail, sandboxed preview, themes | D34, D40, D49 |
| Handoff (`handoff.py`) | Schema validation, active-reference validation, resume pack | D27, D36, D37 |
| Audit (`audit.py`) | Append-only JSONL log, query API | D38 |
| Backup (`backup.py`) | Export archive and verified restore | D17 |
| Plugins (`plugins.py`) | Entry-point discovery, config selection, failure isolation | D11, D28, D30, D33, D39, D50 |
| TAM bridge documentation (`tam_bridge.py`, `skill_reference/tam-integration.md`) | Compatibility description and hash-check helper; no TAM edits | D6, D42 |

### 5.2 Storage and consistency

Each vault is a separate SQLite database in WAL mode with `synchronous=NORMAL` and a 5-second busy timeout. The graph database is separate from the five vaults and is reached only through explicit links or consolidation. A memory write that spans a vault and the graph uses a coordinator-owned commit intent: records are staged, a single commit record becomes authoritative, and readers show only committed records. Recovery on the next open completes or discards any intent without leaving a visible half-record. This satisfies the atomic-unit requirement D31 without claiming multi-database SQLite transactions.

Raw payloads live in the raw vault as content-defined chunks with BLAKE2b-256 digests. The extraction result and character offsets used by claim verification live in the same raw vault, so a quote check never depends on network access. Artifact files live on disk under `artifacts/` and are referenced by manifest hashes; manifest writes use temp-file plus atomic rename.

### 5.3 CLI surface

The single executable is `jds`. Required commands:

```text
jds init [--refresh-docs]
jds check
jds status
jds export --out PATH
jds restore PATH
jds log [--tail N] [--since ISO] [--actor A] [--action X] [--status S] [--harness H] [--json]

jds memory add <short_term|long_term|temporary> [--headline TEXT] [--abstract TEXT]
               [--body TEXT|--body-file PATH] [--tag TAG]... [--project NAME]
               [--importance 0..1] [--confidence 0..1] [--ttl-hours N]
               [--from-claim ID]...
jds memory show ID [--body]
jds memory list [--type TYPE] [--tag TAG] [--project NAME] [--all]
                [--limit N] [--offset N] [--stale-days N]
jds memory update ID [--headline TEXT] [--abstract TEXT] [--body TEXT] [--importance N] [--pinned]
jds memory confirm ID
jds memory supersede OLD_ID --headline TEXT --abstract TEXT --body TEXT [--from-claim ID]...
                   [--tag TAG]... [--project NAME] [--importance 0..1] [--confidence 0..1]
jds memory delete ID --yes

jds search QUERY [--type TYPE] [--tag TAG] [--project NAME] [--limit N]
                 [--seed ID]... [--graph on|off]
jds link SRC RELATION DST [--weight 0..1] [--evidence ID]
jds unlink EDGE_ID
jds links ID
jds consolidate [--dry-run]
jds cleanup

jds ingest URL...
jds discover QUERY [--limit N]
jds research QUERY [--urls URL...] [--candidates FILE] [--limit N]
jds verify --raw ID --url URL --quote TEXT
jds claim add --raw ID --url URL --quote TEXT --claim TEXT [--section LOCATOR] [--force]
jds audit [--all | --id ID]

jds handoff show
jds handoff set --task TEXT [--memory ID:WHY]... [--next-action TEXT] [--gate TEXT]
                [--expect UPDATED_AT]
jds handoff validate
jds resume [--open N]

jds artifact create --type TYPE --title TITLE --file PATH [--file PATH]...
                     [--source ID]... [--renderer NAME] [--version-of ARTIFACT_ID]
                     [--entry-command "ARG ARG"] [--input PATH]... [--output PATH]...
jds artifact list [--type TYPE] [--query TEXT]
jds artifact show ID [--version N]
jds artifact open ID --file PATH [--version N]
jds artifact run ID [--version N]

jds serve [--host HOST] [--port N] [--status]
```

All commands accept `--json`, `--workspace PATH`, and `--config PATH`. `ingest` and `research` persist one report at `state/reports/rep_<ulid>.json` and emit the same document under `--json`; `research` returns exit 0 when a report with candidate entries is produced, even when entries are blocked or failed. `ingest` returns exit 0 when at least one raw snapshot was created or reused, otherwise exit 1. `claim add` returns exit 0 after storing either a verified or unverified distilled record; auditing is a separate gate. `artifact open` writes raw file bytes without `--json` and the envelope from 3.7.5 with `--json`. `serve --json` prints one startup JSON object and no further stdout. `artifact show`, `artifact open`, and `artifact run` default to the latest version.

### 5.4 Plugin interfaces

Plugins are Python entry points discovered at startup. Groups are `jjjardev_stack.search_providers`, `jjjardev_stack.fetchers`, `jjjardev_stack.solvers`, `jjjardev_stack.parsers`, `jjjardev_stack.embedders`, and `jjjardev_stack.renderers`. Each plugin exposes `name` and a documented callable. Configuration selects plugin order or adapter name. A missing or broken plugin logs a warning and is skipped; it never prevents the command from running with remaining built-ins (D11) (D28) (D30) (D33) (D39) (D50).

### 5.5 Web routes and security model

The server is a read-only stdlib `ThreadingHTTPServer`.

| Route | Auth | Behavior |
|---|---|---|
| `GET /?token=...` | token query | Set cookie; 302 to `/` without token |
| `GET /` | cookie | Gallery with metadata search, filters, sorting, link to `/audit` |
| `GET /artifacts/<id>` | cookie | Detail with rendered preview, sources, versions, runs |
| `GET /artifacts/<id>/file/<version>/<path>` | cookie | Attachment-only download with `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, and sandboxing CSP for active types |
| `GET /artifacts/<id>/preview/<version>/<path>` | cookie | Sandboxed inline preview for HTML/SVG, used only inside the preview iframe |
| `GET /audit` | cookie | Read-only audit view ordered newest first with actor, action, and status filters |
| `GET /static/<path>` | cookie | Bundled local CSS and script assets, traversal-safe |
| anything else | — | 404 |

Token comparison uses `hmac.compare_digest`. The cookie is `HttpOnly`, `SameSite=Strict`, `Path=/`. Preview responses are served through an iframe whose `sandbox` attribute contains `allow-scripts` and never `allow-same-origin`; preview responses also carry a sandboxing CSP. The `/file` route never renders HTML or SVG inline. No write routes exist.

### 5.6 Request flow: research to long-term memory

1. Harness agent searches with its own tools and writes candidate URLs to a file, or calls `jds research`.
2. `jds research` resolves candidates, applies the SSRF guard, fetches pages, and stores raw snapshots with extraction status.
3. Agent reads needed raw text with `jds memory show <raw-id> --body`, chooses verbatim quotes, and calls `jds claim add`.
4. `jds audit` (or the automatic check inside `claim add`) verifies quote, URL, and raw snapshot. Only verified claims qualify for `jds memory add long_term --from-claim`.
5. The agent calls `jds handoff set` with the memory IDs needed for the next session.
6. A fresh agent calls `jds resume`, reads cards, opens at most the needed bodies, and continues.

### 5.7 Request flow: artifact presentation

1. Agent creates an artifact with `jds artifact create --source <memory-id>...`.
2. Manifest and version files are written atomically; artifact list remains metadata-only.
3. User runs `jds serve`; a browser opens the tokenized local URL.
4. Gallery, detail, and audit views render server-side with local assets; untrusted HTML/SVG runs only in the sandboxed preview iframe, and direct file links are attachments. Experiment runs are visible with logs and checksums.
5. Agent context is unaffected unless the agent explicitly calls `jds artifact open`.

## 6. Locked Decisions Log

Full entries live in `spec/decisions.md`. Index by decision number:

- D1. Artifacts are not loaded into agent context by default; bodies only on genuine need.
- D2. Name `jjjardev-stack`; canonical workspace path under `PROJECTS/JJJARDEV/jjjardev_stack`.
- D3. AI-harness chat is the interaction surface; no Telegram; harness-agnostic.
- D4. One `SKILL.md`, one `AGENTS.md`, one `skill_reference/` folder.
- D5. Full TAM pipeline with subagent swarms, reports, and beta test.
- D6. Integrate with TAM without changing any TAM codebase file.
- D7. Five memory types, each with its own HoardCore-style vault in one memory folder.
- D8. FlareSolverr is an optional last-resort, replaceable solver fallback.
- D9. Pointer-only handoff to memories, not Markdown documents.
- D10. Dense memory cards optimised for fresh-model comprehension.
- D11. One unified, modular, extensible Python codebase.
- D12. Artifact studio with HTML, TXT, Markdown, experiments, and more, visually presented.
- D13. Extract the best aspects of DenseVault, smolvault, HoardCore, outbound-agent, and jessie-career-driver.
- D14. v1 is the unified core; outbound and career workflows remain separate for now.
- D15. Agent may write all five memory types subject to verification rules.
- D16. One global five-vault set with project and context tags.
- D17. Single-user, local-only; explicit export/backup; no automatic sync.
- D18. Temporary is task scratch with TTL; short-term is cross-session active memory.
- D19. Explicit consolidation promotes short-term memory; unpromoted memory decays.
- D20. Long-term memory changes by supersession; contradictions are explicit.
- D21. Typed, weighted, versioned graph edges across vaults plus vectors.
- D22. Hybrid retrieval with bounded graph activation enabled in v1.
- D23. Content-addressed immutable raw snapshots with deduplication.
- D24. Atomic claim-level distilled memories with verbatim quote anchors.
- D25. Decay changes ranking only; long-term is not silently deleted.
- D26. Memory card limits: headline ≤12 words, abstract ≤40 words, full body on demand.
- D27. Root JSON handoff pointer with task, ordered memory IDs, optional next action/gate.
- D28. Harness search first, then pluggable providers; solver only for challenge pages.
- D29. Strict quote, URL, raw-snapshot, and audit verification before long-term research memory.
- D30. Solver failure degrades honestly; remaining work continues; later retry allowed.
- D31. Atomic per-memory-unit commits; no half-visible distilled or long-term records.
- D32. Artifact manifests link source memories; artifact bodies are never auto-stored as memory.
- D33. Built-in MD, TXT, HTML, JSON, CSV, SVG, experiment types plus plugins/generic fallback.
- D34. On-demand token-gated local web app with gallery, search, detail, evidence, history, themes.
- D35. Experiment artifact is a reproducible bundle with command, environment, logs, timings, hashes.
- D36. Agent updates handoff after state changes; stale references block use.
- D37. Warm search p95 under 500 ms at 10k memories; resume pack ≤1,500 tokens and ≤3 bodies.
- D38. Append-only audit log with actor, timestamp, IDs, sources, status, errors.
- D39. Python 3.11+ stdlib core with optional pinned extras that degrade gracefully.
- D40. Loopback default, explicit LAN flag, token auth, sandboxed artifact previews.
- D41. New unified codebase with selective ports; no wholesale fork.
- D42. TAM compatibility through stack interfaces only; TAM files untouched, hash-proven.
- D43. v1 starts with empty vaults; legacy importers are designed but not built.
- D44. No scope trimming; all accepted features are v1 scope; graph activation stays enabled.
- D45. Full TAM, fresh-subagent, harness, and model stress testing with final and beta reports.
- D46. Temporary memory default TTL 24 hours, configurable; expired entries excluded and purged.
- D47. Consolidation thresholds: access ≥3 or importance ≥0.7 or pinned; archive after 30 days; 7-day decay half-life.
- D48. Graph activation defaults: 2 hops, 0.5 decay, 50-node cap; configurable ranking weights.
- D49. Web defaults: 127.0.0.1:8770, token auth, HttpOnly cookie exchange, no token in logs.
- D50. Optional dense model `BAAI/bge-small-en-v1.5`; stdlib 256-dim sparse-hash fallback.
- D51. Network fetch safety defaults: HTTP(S) only, SSRF blocks, 30 s timeout, 20 MB cap, 5 redirects.
- D52. Secret handling: no credentials in TOML; env/0600 token; redact secret-named values in logs, manifests, exports.
- D53. Parallel-build lane: main context sole integrator; frozen skeleton and interfaces; partition preflight before worktrees.
- D54. `artifact open --json` returns a JSON envelope; raw bytes only without `--json`; `serve --json` emits one startup object.
- D55. Integrity checks validate active edges only; inactive edge history is exempt from endpoint checks.
- D56. Authenticated read-only `/audit` web view with filters.
- D57. Web token precedence: env, then 0600 token file, then generated per-run token; invalid sources fail closed.
- D58. Resume-pack cap covers handoff plus cards; `--open N` accepts 0–3 bodies outside the card budget.
- D59. `/file` responses are attachment-only with nosniff and sandboxing CSP; inline rendering only through `/preview`.
- D60. Short-term archive age uses last access time, or creation time when never accessed.
- D61. Distilled claims use the canonical `verification` field with deterministic `verified`/`unverified`/`failed` transitions.
- D62. Memory creation defaults and consolidation/supersession inheritance rules.
- D63. Card length caps; source URLs removed from cards; handoff holds at most 5 entries.
- D64. Deterministic performance and resume fixtures under `tests/fixtures/`.
- D65. Version selector on artifact show/open/run; experiment manifests hold static fields plus run references.
- D66. Persisted run reports at `state/reports/rep_<ulid>.json` for ingest and research.
- D67. Authenticated bundled static assets at `GET /static/<path>`.
- D68. `jds unlink` deactivates the active edge; relinking creates a new version.
- D69. Viewer accessibility, 16-character token floor, gallery latency, and check-duration defaults.
- D70. Supersession override flags: `--tag` replaces tags, project/importance/confidence override, verification is never CLI-overridable.
- D71. Raw and distilled creation defaults plus deterministic artifact verification mapping.
- D72. Persisted reports included in workspace layout, export, and restore.
- D73. Personal memory may be superseded by another personal memory; verification stays asserted and `--from-claim` is rejected.
- D74. Pre-freeze abstract shown and Oracle confirmed.
- D75. Memory list defaults to active visibility with `--all`, pagination, and `--stale-days`; resume warns on stale asserted handoff cards.
- D76. `jds memory confirm ID` refreshes review timestamps for active asserted cards with an audit record.
- D77. State-changing CLI commands serialize through `.jds.lock` with timeout retry behavior; readers stay lock-free.
- D78. `jds handoff set --expect` compare-and-swap guard; one active handoff per workspace.
- D79. Audit harness/session identity env fields and `jds log` filters.
- D80. Memory writes redact viewer tokens and secret-like values.
- D81. `jds resume` warns on recent activity from a different harness/session identity.
- D82. `jds init --refresh-docs` refreshes runtime docs only; `jds check` warns on docs drift.
- D83. `jds check` warns on unredacted secret patterns in memory cards and artifact text.
- D84. `jds status` read-only orientation summary.
- D85. `jds claim add` duplicate advisory with `--force` override.
- D86. `jds serve --status` runtime status file outside workspace.

## 7. Acceptance Criteria

Each criterion is a single testable claim. All criteria apply in Stage 7 acceptance.

### 7.1 Workspace and CLI

- AC-1. `jds init` exits 0 after creating the five vault files under `memory/`. (D7) (D11)
- AC-2. A second `jds init` leaves every existing workspace file byte-identical. (D11) (D44)
- AC-3. Every command writes exactly one JSON document to stdout under `--json`, except `serve` writes one startup JSON object. (D11) (D39) (D54)
- AC-4. Invalid CLI usage exits with code 2 without changing workspace files. (D11) (D39)
- AC-5. `jds check` exits 0 on a freshly initialized workspace. (D39) (D41)
- AC-6. `jds check` exits 1 after a chunk byte in the raw vault is corrupted. (D23) (D39)
- AC-7. `jds export --out ARCHIVE` exits 0 on a valid workspace. (D17)
- AC-8. `jds restore ARCHIVE` into an empty directory reproduces every memory ID. (D17)
- AC-9. `jds restore ARCHIVE` into a populated workspace exits 2 without changing files. (D17) (D31)
- AC-10. A local `jds memory add` creates no network socket. (D17)

### 7.2 Memory and lifecycle

- AC-11. Each memory type has its own SQLite vault file at `memory/<type>/vault.db`. (D7)
- AC-12. Every created memory ID begins with its type prefix. (D7) (D21)
- AC-13. A memory card reports a headline of at most 12 whitespace-delimited words. (D26)
- AC-14. A memory card reports an abstract of at most 40 whitespace-delimited words. (D26)
- AC-15. A write with a 13-word headline exits 2 without creating a memory. (D26)
- AC-16. A write with a 41-word abstract exits 2 without creating a memory. (D26)
- AC-17. `jds memory list` omits memory bodies from its output. (D1) (D26)
- AC-18. `jds memory show id` omits the body by default. (D26)
- AC-19. `jds memory show id --body` includes the full body. (D26)
- AC-20. Temporary memory created with default settings receives `expires_at` 24 hours after creation. (D18) (D46)
- AC-21. `jds search` omits temporary memory after `expires_at`. (D18) (D46)
- AC-22. `jds cleanup` deletes expired temporary memory records. (D46)
- AC-23. `jds consolidate` promotes short-term memory with `retrieval_count` 3. (D19) (D47)
- AC-24. `jds consolidate` promotes short-term memory with `importance` 0.7. (D19) (D47)
- AC-25. `jds consolidate` promotes pinned short-term memory. (D19) (D47)
- AC-26. `jds consolidate` archives an unpinned short-term record created 31 days ago with no accesses. (D19) (D47) (D60)
- AC-27. `jds consolidate --dry-run` leaves every memory status unchanged. (D19) (D47)
- AC-28. A consolidated short-term record becomes a long-term record with `kind` equal to `personal_memory`. (D19) (D47)
- AC-29. A long-term research record created from an unverified claim exits 1. (D20) (D29)
- AC-30. A long-term research record created from a verified claim exits 0. (D20) (D29)
- AC-31. `jds memory supersede` keeps the replaced long-term record stored with status `superseded`. (D20)
- AC-32. Default `jds search` omits `superseded` long-term records. (D20)
- AC-33. `jds links` returns a `contradicts` edge after that edge is created. (D20) (D21)
- AC-34. Re-ingesting identical raw content yields one stored chunk set. (D23)
- AC-35. `jds memory update` refuses to change a raw snapshot with exit 1. (D23)
- AC-36. `jds memory delete id --yes` appends a deletion event to the audit log. (D25) (D38)

### 7.3 Graph and retrieval

- AC-37. `jds link` creates an edge between memories in different vaults. (D21)
- AC-38. `jds links id` returns edge records with relation, weight, version. (D21)
- AC-39. `jds link` with a nonexistent target exits 1. (D21)
- AC-40. A second link for the same source-target-relation tuple increments its version. (D21)
- AC-41. `jds search` returns results without optional embedding extras installed. (D22) (D39) (D50)
- AC-42. `jds search --json` reports the active retrieval mode. (D22) (D50)
- AC-43. Graph activation expands at most two hops from each query seed. (D22) (D48)
- AC-44. Graph activation visits at most 50 expanded nodes. (D22) (D48)
- AC-45. `jds search --graph off` skips graph activation. (D22) (D48)
- AC-46. `jds search` omits archived short-term records by default. (D19) (D25)
- AC-47. `jds search` returns memory cards without bodies. (D1) (D26)
- AC-48. The 10k-card performance fixture returns warm search p95 under 500 ms. (D37) (D64)

### 7.4 Research and verification

- AC-49. `jds ingest https://example.com` creates one raw snapshot with a BLAKE2b-256 content hash. (D23)
- AC-50. `jds ingest file:///tmp/a.txt` exits 2 without creating a raw snapshot. (D51)
- AC-51. `jds ingest http://127.0.0.1/` records a blocked outcome without fetching the URL. (D51)
- AC-52. A blocked solver outcome records the URL, reason, status in the research report. (D30)
- AC-53. A blocked solver outcome does not stop remaining candidates from being processed. (D30)
- AC-54. `jds research --candidates FILE` uses candidate URLs before built-in search providers. (D28)
- AC-55. `jds research` writes one report entry for each candidate URL. (D28) (D30)
- AC-56. `jds research` exits 1 when every search provider fails with no candidates. (D28) (D30)
- AC-57. `jds claim add` stores a non-matching quote with verification `unverified`. (D29) (D61)
- AC-58. `jds claim add` stores a matching quote with verification `verified`. (D29)
- AC-59. `jds memory add long_term --from-claim` with an unverified claim exits 1. (D29)
- AC-60. `jds memory add long_term --from-claim` with a verified claim creates a `derived_from` edge. (D29) (D20)
- AC-61. `jds audit` exits 1 after the raw snapshot of a verified claim is deleted. (D29) (D61)
- AC-62. `jds claim add` with a URL absent from the raw capture stores verification `unverified`. (D29) (D61)
- AC-63. `jds ingest` of a PDF URL without the documents extra stores status `unsupported`. (D39)
- AC-64. A configured solver adapter is never called for a normal HTTP 200 page. (D28) (D30)
- AC-65. `jds research --json` returns a status for every candidate. (D30)

### 7.5 Handoff and context

- AC-66. `HANDOFF.json` exists at workspace root after `jds init`. (D27)
- AC-67. `jds handoff set` writes a pointer record with a task label, ordered memory IDs, no narrative body. (D27)
- AC-68. `jds handoff set` rejects a nonexistent memory ID with exit 1. (D36)
- AC-69. `jds handoff validate` exits 0 for a handoff whose memory IDs are active. (D36)
- AC-70. `jds handoff validate` exits 1 after a referenced memory is deleted. (D36)
- AC-71. `jds handoff validate` exits 1 after a referenced memory is superseded. (D36)
- AC-72. `jds resume` prints cards without bodies by default. (D27) (D37)
- AC-73. `jds resume --open 3` prints at most three memory bodies. (D37)
- AC-74. The worst-case resume fixture produces card output within 6,000 characters. (D37) (D58) (D63) (D64)
- AC-75. `jds handoff set` with six memory entries exits 2. (D27) (D37) (D63)
- AC-76. `jds artifact list --json` output contains no artifact file body. (D1)

### 7.6 Artifacts and web

- AC-77. `jds artifact create` exits 0 for each of the seven built-in types. (D33)
- AC-78. Each created artifact has a `manifest.json` with source memory IDs, renderer, version, file hashes. (D32)
- AC-79. An artifact created with an unknown type uses the generic renderer. (D33)
- AC-80. `jds artifact show id` returns manifest metadata without file bodies. (D1) (D32)
- AC-81. `jds artifact open id --file path` without `--json` writes the exact requested file bytes to stdout. (D1) (D54) (D65)
- AC-82. `jds artifact create --version-of id` keeps the previous version readable. (D32) (D34)
- AC-83. A failed artifact creation leaves no new version visible. (D31) (D35)
- AC-84. An experiment manifest contains the entry command, inputs, environment snapshot, declared outputs, initial checksums, run references. (D35) (D65)
- AC-85. `jds artifact run id` writes a run record with exit code, timing, logs, output hashes. (D35) (D65)
- AC-86. An experiment run with a secret-named environment variable redacts its value from logs. (D52)
- AC-87. `jds serve` binds to 127.0.0.1:8770 by default. (D34) (D40) (D49)
- AC-88. An unauthenticated `GET /` returns HTTP 401. (D40)
- AC-89. A valid `GET /?token=...` redirects to `/` with the token absent from `Location`. (D49)
- AC-90. The authenticated gallery page returns HTTP 200. (D34)
- AC-91. Every built-in artifact type has an authenticated detail page returning HTTP 200. (D33) (D34)
- AC-92. The HTML artifact preview iframe omits `allow-same-origin`. (D40)
- AC-93. An artifact preview cannot read the viewer auth cookie. (D40)
- AC-94. `jds serve` returns HTTP 404 for an artifact path escaping `artifacts/`. (D40)
- AC-95. At a 360-pixel viewport every core viewer page has no horizontal overflow. (D34) (D69)
- AC-96. The web UI exposes selectable light, dark, system themes. (D34) (D69)
- AC-97. `jds serve --port <occupied>` exits 2. (D34) (D49)

### 7.7 Harness, plugins, TAM, delivery

- AC-98. The repository root contains one `SKILL.md` file with `name: jjjardev-stack` frontmatter. (D4)
- AC-99. The repository root contains one `AGENTS.md` file directing the agent to read `SKILL.md` first. (D4)
- AC-100. All harness reference documents live under `skill_reference/`. (D4)
- AC-101. A failing renderer plugin is skipped while built-in renderers still serve. (D11) (D33)
- AC-102. A configured solver plugin overrides the built-in solver without core edits. (D8) (D11) (D28)
- AC-103. A failing search provider is skipped with the next provider tried. (D28)
- AC-104. An integration test leaves the TAM skill directory hash unchanged. (D6) (D42)
- AC-105. `jds log --json` returns audit records with actor, timestamp, action, target IDs, status. (D38)
- AC-106. A state-changing CLI command appends one audit record. (D38)
- AC-107. `jds check` exits 1 when an active edge points to a missing memory. (D21) (D55)
- AC-108. A clean checkout without optional extras passes the core test suite. (D39)
- AC-109. A fresh subagent given only `AGENTS.md`, `SKILL.md`, `HANDOFF.json` completes the resume fixture. (D37) (D45)
- AC-110. The final evidence bundle contains the TAM final report, beta report, fresh-subagent acceptance results. (D5) (D45)
- AC-111. The TAM pipeline evidence records zero waived stages. (D45)
- AC-112. Artifact bodies are absent from memory FTS index rows. (D1) (D32)
- AC-113. `jds init` creates no files outside the target workspace. (D2) (D17)
- AC-114. `jds verify` exits 0 for a quote present verbatim in the referenced raw snapshot. (D24) (D29)
- AC-115. `jds discover` exits 1 when every configured search provider fails. (D28) (D30)
- AC-116. `jds memory update` exits 1 when targeting a long-term memory. (D20) (D23)
- AC-117. `GET /audit` returns HTTP 200 with a valid auth cookie. (D38) (D56)
- AC-118. `jds serve` exits 2 when `JDS_WEB_TOKEN_FILE` points to a 0644 file. (D57)
- AC-119. `jds serve` starts successfully when `JDS_WEB_TOKEN_FILE` points to a 0600 file containing a 16-character token. (D57)
- AC-120. `jds resume --open 4` exits 2. (D58)
- AC-121. `jds claim add` with a missing raw ID exits 1 without storing a claim. (D31) (D61)
- AC-122. `jds audit` sets a previously verified claim to `failed` when its raw snapshot is missing. (D29) (D61)
- AC-123. `jds artifact open id --version 1 --file path` returns the version 1 bytes after version 2 exists. (D32) (D65)
- AC-124. A create of an experiment artifact with `--input FILE`, `--output FILE` writes a manifest containing entry command, inputs, outputs, environment snapshot. (D35) (D65)
- AC-125. `jds research` persists a report file under `state/reports/` with one entry for each candidate. (D30) (D66)
- AC-126. `jds unlink edge` deactivates that edge. (D21) (D68)
- AC-127. `jds links id` omits deactivated edges. (D21) (D68)
- AC-128. An authenticated `GET /static/` request serves a bundled CSS asset. (D34) (D67)
- AC-129. A direct `GET` of an HTML artifact file returns `Content-Disposition: attachment`. (D40) (D59)
- AC-130. `jds artifact open id --file path --json` returns a JSON envelope containing `encoding`, `content`, `bytes`. (D1) (D54)
- AC-131. `jds memory add short_term` without importance or confidence stores both at 0.5. (D62)
- AC-132. `jds memory supersede` without tag flags copies the old tags. (D20) (D62)
- AC-133. `jds check` exits 0 after an edge is relinked, then an endpoint of the inactive old edge is deleted. (D21) (D55)
- AC-134. `jds memory supersede` with `--tag TAG` replaces inherited tags. (D20) (D62) (D70)
- AC-135. `jds ingest` creates a raw snapshot with importance 0.5, confidence 0.5, verification `not_applicable`. (D62) (D71)
- AC-136. `jds export` archive contains every file under `state/reports/`. (D17) (D66) (D72)
- AC-137. `jds restore` restores a report file from an exported archive. (D17) (D72)
- AC-138. `jds memory supersede` on a personal_memory record creates an active personal_memory successor. (D20) (D62) (D70) (D73)
- AC-139. `jds memory supersede --from-claim` on a personal_memory record exits 2. (D73)
- AC-140. `jds memory list` omits retained inactive cards by default. (D75)
- AC-141. `jds memory list --all` includes promoted short-term cards. (D75)
- AC-142. `jds memory list --limit 1` returns at most one card. (D75)
- AC-143. `jds memory list --stale-days 30` returns active asserted cards older than 30 days. (D75)
- AC-144. `jds memory confirm ID` updates `updated_at` on an active short-term card. (D76)
- AC-145. `jds memory confirm ID` exits 1 for a temporary card. (D76)
- AC-146. A workspace lock timeout exits 1 with a retry message. (D77)
- AC-147. `jds handoff set --expect` with a stale timestamp exits 1 without changing `HANDOFF.json`. (D78)
- AC-148. `JDS_AGENT` is recorded in audit `details.harness` when set. (D79)
- AC-149. `jds log --harness NAME` returns only records with that harness. (D79)
- AC-150. `jds memory list --stale-days 30` returns nothing after `jds memory confirm` refreshes an old asserted card. (D75) (D76)
- AC-151. `jds log --since` exits 2 for an invalid timestamp. (D79)
- AC-152. A memory add redacts a `?token=` URL parameter before storage. (D80)
- AC-153. `jds resume` emits a recent-activity warning for a different harness identity. (D81)
- AC-154. `jds check` emits a docs-drift warning for modified workspace docs. (D82)
- AC-155. `jds init --refresh-docs` restores runtime docs without changing handoff or vault bytes. (D82)
- AC-156. `jds check` warns on stderr for an unredacted token in a memory card body. (D83)
- AC-157. `jds status --json` appends no audit record. (D84)
- AC-162. `jds status --json` includes the current handoff task. (D84)
- AC-158. `jds claim add` returns the existing claim for a duplicate `(raw_id, quote)`. (D85)
- AC-159. `jds claim add --force` stores a duplicate claim. (D85)
- AC-160. `jds serve --status` reports the URL of a live viewer. (D86)
- AC-161. `jds serve --status` exits 1 when no viewer is running. (D86)

## 8. Performance Targets

- PT-1. On the reference host (4 vCPU, 8 GiB RAM, Linux, SSD, Python 3.11, SQLite 3.40+), the deterministic fixture `tests/fixtures/perf/` seeded with 1337 supplies 10,000 active memory cards, 50,000 active graph edges, and 50 queries in `queries.json`; after 5 warm-up CLI invocations, 50 measured end-to-end `jds search QUERY --json` invocations under the default config with no optional dense extra have p95 latency under 500 ms. (D37) (D64)
- PT-2. The worst-case resume fixture `tests/fixtures/handoff/worst_case.json` contains a handoff with 5 memory entries whose cards use the maximum limits in section 2.3; `jds resume` output for that fixture is at most 6,000 Unicode characters under the conservative token estimate `ceil(characters / 4) ≤ 1,500`, and `--open N` accepts only 0 through 3 bodies outside that card budget. (D26) (D37) (D58) (D63) (D64)
- PT-3. Memory cards preserve the headline limits of 12 words and 96 characters and the abstract limits of 40 words and 260 characters for every stored record. (D26) (D63)
- PT-4. On the reference host with the deterministic 500-artifact, 5,000-file fixture `tests/fixtures/perf/`, the authenticated gallery responds in under 500 ms p95 for metadata-only queries. (D34) (D37) (D64) (D69)
- PT-5. `jds check` completes the 10,000-card, 50,000-edge fixture workspace within 60 seconds on the reference host. (D39) (D64) (D69)

## 9. Design Conventions

- DC-1. Memory cards present the headline first, then the abstract, then compact metadata; the body is never part of the card. (D10) (D26)
- DC-2. JSON output uses snake_case keys, UTC ISO 8601 timestamps, and the ID prefixes from section 2.2. (D2) (D11)
- DC-3. Human CLI output is quiet and scannable; progress and diagnostics go to stderr so stdout remains machine-readable under `--json`. (D11) (D39)
- DC-4. Error messages name the failed condition, the involved identifier, and one corrective command. (D30) (D31) (D39)
- DC-5. The web UI uses local system fonts, local CSS, and local scripts only from authenticated `/static/`; no external CDN, font, or analytics request is permitted. (D17) (D34) (D67)
- DC-6. The visual language is a calm dark-first workspace with light, dark, and system themes, clear hierarchy, generous spacing, and high-contrast status chips for verification and lifecycle states. (D34) (D69)
- DC-7. Artifact previews keep evidence visible: rendered artifact in the main pane, source memory cards and version/run metadata in a side panel. (D1) (D32) (D34)
- DC-8. Harness documentation is pointer-based and progressive: `SKILL.md` and `AGENTS.md` stay short, with detail in `skill_reference/`. (D4)
- DC-9. Security defaults are fail-closed: no network without an explicit research action, no auth bypass, no preview same-origin execution, no secrets in files or logs. (D40) (D51) (D52)
- DC-10. Viewer chrome and built-in rendered views meet WCAG 2.1 AA contrast and keyboard-focus requirements; raw sandboxed HTML/SVG previews are excluded. (D34) (D69)

## 10. Open Questions

None.
