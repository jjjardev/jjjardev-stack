# CLI reference

The single executable is `jds`, backed by the `jjjardev_stack` package. Every command and flag below comes from section 5.3 of the frozen specification; behavior notes cite the normative sections they summarize.

## Global options and conventions

| Option | Meaning |
|---|---|
| `--json` | Accepted by every command. Emits exactly one JSON document on stdout on success and on error, except `serve`, which emits exactly one startup JSON object and no further stdout. Diagnostics and progress go to stderr. |
| `--workspace PATH` | Workspace root override. Resolution order: `--workspace`, then `JDS_WORKSPACE`, then the current directory. |
| `--config PATH` | Path to the config file (default `jds.toml` in the workspace root). |

- Exit codes: `0` success; `1` domain failure or negative check; `2` usage, configuration, or invalid-input error. An uninitialized or missing workspace exits `2`, prints the `jds init` instruction, and creates nothing.
- All operations are confined to the resolved workspace root; local commands write no files outside it except the explicit destination named by `jds export --out PATH` (which may be inside or outside the workspace). `jds restore PATH` reads the archive path you name. An explicit `--config PATH` that does not exist exits 2 instead of silently using defaults.
- JSON output uses snake_case keys, UTC ISO 8601 timestamps, and typed ID prefixes (`raw_`, `dist_`, `st_`, `lt_`, `tmp_`, `edge_`, `art_`, `run_`, `rep_`).
- Human output is quiet and scannable; diagnostics and warnings go to stderr. `jds --help` and every `jds <command> --help` list the global flags.
- The web token is never stored in `jds.toml`. Network access happens only for explicit `ingest`, `discover`, `research`, or a configured solver during those commands.

## Command synopsis

```text
jds init [--refresh-docs]
jds check
jds status
jds export --out PATH
jds restore PATH
jds log [--tail N] [--since ISO] [--actor A] [--action X] [--status S] [--harness H] [--json]

jds memory add {short_term|long_term|temporary} [--headline TEXT] [--abstract TEXT]
               [--body TEXT|--body-file PATH] [--tag TAG]... [--project NAME]
               [--importance 0..1] [--confidence 0..1] [--ttl-hours N]
               [--task-id TASK] [--pinned] [--from-claim ID]...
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

In the synopsis, `...` means the preceding argument or flag is repeatable, and `0..1` means an inclusive numeric range.

## Workspace and operations

| Command | Behavior | Exit codes |
|---|---|---|
| `jds init [--refresh-docs]` | Idempotent; makes no network calls. Creates any missing runtime directories, the five vault databases, the graph database, `jds.toml`, the audit log, `HANDOFF.json`, and skill documentation copies. Creates no files outside the target workspace. A second run leaves existing workspace files byte-identical. With `--refresh-docs`, overwrites only workspace `SKILL.md`, `AGENTS.md`, and `skill_reference/*.md` from the installed package runtime docs; vaults, config, handoff, artifacts, and state remain untouched. | 0 |
| `jds check` | Verifies SQLite integrity, chunk hashes and raw reconstruction, FTS and vector consistency, endpoint existence for active graph edges only, artifact manifest file hashes, and handoff references. Inactive historical edges are exempt. Emits non-fatal stderr warnings for runtime-doc drift and unredacted secret-like patterns in non-raw memory card fields/bodies and text artifact files (JSON output and exit status unchanged). | 0 clean; 1 any defect, naming the failing ID. Writes to an affected corrupt vault refuse with exit 1; no silent repair. |
| `jds export --out PATH` | Writes one portable tar.gz archive containing the five vaults, graph, artifacts, audit log, persisted reports (with hash verification), handoff, and config without environment secrets. The explicit `--out` path may be inside or outside the workspace; write errors and directories exit 2 cleanly. | 0 on valid workspace; 2 for an unusable output path. |
| `jds restore PATH` | Verifies archive hashes and restores state, including persisted reports, only into an empty or uninitialized workspace. Reproduces every memory ID. Directory entries in a repacked tar archive are ignored; symlink/hardlink or non-data members are rejected. The restored workspace contains vault state, artifacts, reports, handoff, and config; run `jds init` afterward to install runtime docs (`AGENTS.md`, `SKILL.md`, `skill_reference/`) without touching restored state. | 0; 2 into a populated workspace without changing files. |
| `jds log [--tail N] [--since ISO] [--actor A] [--action X] [--status S] [--harness H]` | Reads the append-only audit log. Under `--json` each record has `timestamp`, `actor`, `action`, `target_ids`, `sources`, `status`, `error`, and `details`. No command edits or deletes entries. `--tail` must be a non-negative integer; filters `--actor`, `--action`, `--status`, and `--harness` match case-insensitively (harness against `details.harness`); `--since` accepts ISO 8601 and rejects invalid timestamps with exit 2. When `JDS_AGENT` (and optional `JDS_SESSION`) is set in the environment, new audit records include sanitized `details.harness` / `details.session_id`. | 0; 2 for invalid --tail or --since. |

Each persisted report under `state/reports/` is named with the report's `rep_` identifier and a `.json` suffix; reports are retained until explicit deletion and are included in export and restore.

## Memory and lifecycle commands

| Command | Behavior | Exit codes |
|---|---|---|
| `jds memory add short_term` | Cross-session active memory. Defaults: importance 0.5, confidence 0.5, verification `asserted`, status `active`, no tags, no project. | 0; 2 on invalid input or overlong card text and nothing is stored. |
| `jds memory add temporary` | Task-local scratch with mandatory `expires_at`. Defaults: importance 0.2, confidence 0.2, verification `not_applicable`, status `active`, `expires_at` 24 hours after creation. `--ttl-hours N` overrides the TTL. | 0; 2 on invalid input. |
| `jds status` | Read-only one-shot orientation summary (JSON fields: workspace, version, docs version/drift, handoff summary or error, stale handoff cards, recent audit activity, lock busy state, viewer status). Appends no audit record. | 0 |
| `jds memory add long_term --from-claim ID...` | Creates a `kind` `research_fact` record. Requires at least one `--from-claim` naming a distilled claim whose canonical `verification` is `verified`; adds `derived_from` edges to every cited claim. Defaults: importance 0.5, confidence 0.5, verification `verified`, status `active`, no tags, no project. Rejects missing, unverified, or failed claims. `personal_memory` cannot be created here; it comes from `consolidate` or from superseding an existing `personal_memory`. | 0; 1 when evidence is missing, unverified, or failed and nothing is created. |
| `jds memory show ID [--body]` | Returns the memory card by default; `--body` includes the full body. Type-specific metadata is included: raw captures expose source/final URL, fetch metadata, content hash, size, extraction status, extractor, and chunk manifest; distilled claims expose raw ID, source URL, quote, offsets, and audit fields. | 0; 1 when the ID is not found. |
| `jds memory list [--type TYPE] [--tag TAG] [--project NAME] [--all] [--limit N] [--offset N] [--stale-days N]` | Lists memory cards, never bodies. Defaults to active cards only (same visibility as default search: promoted short-term, archived short-term, superseded long-term, and expired temporary cards are hidden). `--all` includes retained inactive cards; `--limit N` and `--offset N` paginate after filtering and sorting; `--stale-days N` filters to active asserted cards whose `updated_at` is older than N days so personal facts can be re-checked. `jds memory show ID` includes `promoted_to` for a promoted short-term record. | 0; 2 for invalid limit/offset/stale-days. |
| `jds memory update ID ...` | Mutates only `short_term` and `temporary` records. Accepts `--headline`, `--abstract`, `--body`, `--importance`, and `--pinned`. `raw`, `distilled`, and `long_term` reject field mutation; long-term changes go through supersession. | 0; 1 for immutable types; 2 for invalid input. |
| `jds memory confirm ID` | Refreshes `updated_at` on an active `short_term` or `long_term` `personal_memory` record without rewriting content, appends a `memory.confirm` audit record, and returns the card. Rejects `raw`, `distilled`, `research_fact`, inactive, and missing records. | 0; 1 when unsupported, inactive, or not found. |
| `jds memory supersede OLD_ID ...` | Creates a new active long-term record with a new ID that inherits the old record's `kind`. `--headline`, `--abstract`, and `--body` are required. Copies old tags, project, importance, and confidence unless overridden; a supplied `--tag` replaces the inherited tag set. Verification is never CLI-overridable: derived from verified claims for `research_fact`, `asserted` for `personal_memory`. Adds `supersedes` and `superseded_by` edges; the old record is kept with status `superseded`. | 0; 1 for a `research_fact` without valid verified claim evidence; 2 for `--from-claim` on a `personal_memory` or invalid input. |
| `jds memory delete ID --yes` | Removes the record and its incident active edges in one commit; inactive historical edges remain exempt from integrity checks; appends a tombstone audit record. | 0; 1 when the ID is not found. |

Card text limits enforced on writes (exit 2, nothing stored): headline at most 12 whitespace-delimited words and 96 characters; abstract at most 40 words and 260 characters; at most 6 tags, each at most 24 characters and normalized to lowercase; project at most 40 characters. See `memory-model.md` for defaults, inheritance, and lifecycle thresholds.

## Recall, graph, and lifecycle commands

| Command | Behavior | Exit codes |
|---|---|---|
| `jds search QUERY ...` | Hybrid search returning memory cards (no bodies) with `id`, `type`, score signals, and verification state. Filters: `--type`, `--tag`, `--project`; `--limit N`; repeatable `--seed ID` context seeds; `--graph on` or `--graph off`. Under `--json`, reports the active retrieval mode. Default search excludes expired `temporary`, `superseded` long-term, and `archived` or `promoted` short-term records. `--graph off` skips graph activation and is the baseline for measuring graph lift. | 0. |
| `jds link SRC RELATION DST [--weight 0..1] [--evidence ID]` | Creates a typed edge across vaults. Relations: `derived_from`, `supports`, `contradicts`, `refines`, `part_of`, `about`, `temporal_next`, `mentions`, `supersedes`, `superseded_by`. Both endpoints must exist. Relinking the same `(src, relation, dst)` tuple creates a new active version and keeps earlier versions stored as inactive. | 0; 1 when either endpoint is missing; 2 for an invalid relation enum or weight. |
| `jds unlink EDGE_ID` | Sets `active=0` on the current active edge; appends an audit record. Deactivated edges are excluded from `links` and `link_count`. Relinking the same tuple creates the next version. | 0; 1 for an unknown or inactive edge ID. |
| `jds links ID` | Returns active edge records with relation, weight, version, and endpoint IDs, in both directions (outgoing and incoming). | 0; 1 for an unknown memory. |
| `jds consolidate [--dry-run]` | Promotes active short-term memory when `retrieval_count` is at least 3, `importance` is at least 0.7, or it is pinned: creates a long-term `personal_memory`, copies tags, project, importance, and confidence, sets verification `asserted`, adds a `derived_from` edge, sets `promoted_to`, and marks the short-term record `promoted`. Archives active unpinned short-term memory whose most recent access time, or creation time when never accessed, is older than 30 days. `--dry-run` reports planned promotions and archives and changes nothing. | 0. |
| `jds cleanup` | Physically removes expired temporary memory records. Expired temporary memory is already excluded from default search. | 0. |

Search-returned short-term memory increments `retrieval_count` and updates `last_accessed_at`. Ranking decay uses a 7-day half-life by default and affects score only; it never deletes long-term memory. Defaults for thresholds and weights are in `jds.toml` (see below) and documented in `memory-model.md`.

## Research commands

| Command | Behavior | Exit codes |
|---|---|---|
| `jds ingest URL...` | Fetches one or more URLs behind the guard and stores immutable raw snapshots (raw defaults: importance 0.5, confidence 0.5, verification `not_applicable`, status `active`, no tags, no project). Persists one report under `state/reports/` and emits the same document under `--json`. | 0 when at least one raw snapshot was created or reused; 1 otherwise; 2 for a non-HTTP(S) scheme, with no request made. |
| `jds discover QUERY [--limit N]` | Runs the configured search-provider chain without fetching candidate pages; returns ranked candidate URLs after skipping obviously query-irrelevant results. | 0; 1 when no provider yields a relevant candidate. |
| `jds research QUERY [--urls URL...] [--candidates FILE] [--limit N]` | Combines candidates in order: explicit `--urls`, harness-supplied `--candidates FILE`, then configured search providers, deduplicating URLs while preserving first occurrence; `--limit N` caps the total candidate list after deduplication, including explicit URLs and candidate files. The candidate file may be JSON (a list of URL strings or `{"url", "title", "provider"}` objects, or an object with `candidates`, `urls`, or `results`) or plain text with one URL per line and optional `#` comments. Fetches, stores raw snapshots, and persists one report with one entry per candidate. Does not author distilled claims. | 0 when a report with candidate entries is produced, even if entries are blocked or failed; 1 when no candidate can be discovered from any source, with a report written including provider diagnostics; 2 for a non-HTTP(S) scheme or malformed candidate file. |
| `jds verify --raw ID --url URL --quote TEXT` | Runs the same raw-snapshot, URL, and verbatim-quote check as `claim add` without writing a memory or an audit record. | 0 pass; 1 fail. |
| `jds claim add --raw ID --url URL --quote TEXT --claim TEXT [--section LOCATOR] [--force]` | Stores an atomic distilled claim with its raw ID, URL, verbatim quote, normalized-text character offsets, and optional section locator. Sets canonical `verification` to `verified` only when the raw snapshot exists, the URL matches the capture's requested or final URL, and the quote appears verbatim after Unicode NFC normalization and whitespace-run collapse; otherwise stores `unverified`. Returns the claim card plus claim metadata (no body by default). If a claim with the same `(raw_id, normalized quote)` already exists, warns on stderr and returns the existing claim without storing; `--force` stores a new duplicate. | 0 after storing or returning an existing duplicate; 1 when the raw ID is missing, with no record stored. |
| `jds audit [--all | --id ID]` | Rechecks all or selected distilled claims, updates each claim's canonical `verification` state deterministically, and appends an audit-log record. With neither flag, all claims are rechecked. | 0 when all rechecked claims pass; 1 when any fails. |

Verification transitions, solver rules, report schema, and candidate statuses are detailed in `research.md`.

## Handoff and resume commands

| Command | Behavior | Exit codes |
|---|---|---|
| `jds handoff show` | Shows the current `HANDOFF.json` record after schema and reference validation. | 0 only when schema-valid and all references active; 1 for stale references; 2 for schema violations. |
| `jds handoff set --task TEXT [--memory ID:WHY]... [--next-action TEXT] [--gate TEXT] [--expect UPDATED_AT]` | Writes a pointer-only handoff. `task` at most 80 characters; at most 5 `--memory` entries, order preserved; each `why` at most 120 characters; `next_action` and `gate` at most 160 characters; all values single-line strings; unknown fields rejected. References must be active memory records. With `--expect`, writes only when the current handoff `updated_at` equals the supplied value; a mismatch exits 1 without changing the file (re-run `jds resume` and retry). | 0; 1 for missing, expired, superseded, archived, or promoted references or a stale `--expect`; 2 for schema violations or more than 5 entries, leaving the previous `HANDOFF.json` intact. |
| `jds handoff validate` | Validates the schema and every memory reference. | 0 only when schema-valid and all references active; 1 when a reference is missing, expired, superseded, archived, or promoted; 2 for schema violations. |
| `jds resume [--open N]` | Validates the handoff, then prints the handoff plus memory cards only, never bodies. `--open N` accepts 0 through 3 and prints at most N bodies outside the card budget. Writes non-fatal stderr warnings for asserted handoff cards older than 30 days, recent audit activity (5 minutes) carrying a different harness/session identity than the current `JDS_AGENT`/`JDS_SESSION`, and runtime-doc drift; stdout/JSON unchanged. | 0; 1 without printing cards when validation fails; 2 when N is greater than 3 or below 0. |

Exact JSON schema, limits, and resume-pack bounds are in `handoff.md`.

## Artifact commands

| Command | Behavior | Exit codes |
|---|---|---|
| `jds artifact create --type TYPE --title TITLE --file PATH ...` | Creates an artifact with an immutable version 1. Built-in types: `md`, `txt`, `html`, `json`, `csv`, `svg`, `experiment`; any other type uses the generic renderer. Optional: repeatable `--file`, repeatable `--source ID` (existing non-temporary memory IDs), `--renderer NAME`, `--version-of ARTIFACT_ID` to append a version while preserving earlier ones, and experiment flags `--entry-command "ARG ARG"`, repeatable `--input PATH`, repeatable `--output PATH`. Stored files live under `versions/<n>/files/`; existing `--input` files are copied there too. | 0; 1 for missing or temporary source IDs; 2 for invalid input; a failed create leaves no visible new version or partial manifest. |
| `jds artifact list [--type TYPE] [--query TEXT]` | Returns artifact metadata only. `--query` matches metadata only and never reads artifact file bodies. | 0. |
| `jds artifact show ID [--version N]` | Returns manifest metadata without file bodies. Omitted version selects the latest. | 0; 1 when the artifact or version is not found. |
| `jds artifact open ID --file PATH [--version N]` | Without `--json`, writes the selected file bytes to stdout. With `--json`, emits one envelope with `path`, `version`, `bytes`, `encoding`, and `content`, where `encoding` is `utf-8` or `base64`. Omitted version selects the latest. | 0; 1 when the artifact, version, or file is not found. |
| `jds artifact run ID [--version N]` | Runs only on explicit invocation. Executes the selected version's experiment entry argv with `shell=False` in `versions/<n>/` (stored files are under `files/`), and records status, exit code, timing, stdout and stderr log paths, and output checksums in a run record. Omitted version selects the latest. | 0 for a successful run; a failed run is recorded with status `failed`, exit code, and logs, and the artifact remains readable. |

Manifest schema, verification-status mapping, experiment fields, and run-record behavior are in `artifacts.md`. Creation and viewing never auto-run an experiment.

## Web command

| Command | Behavior |
|---|---|
| `jds serve [--host HOST] [--port N] [--status]` | Starts the read-only local viewer. Defaults to `127.0.0.1:8770`. When the port is not explicitly configured, an occupied port scans upward; an explicitly requested occupied port exits 2. Token precedence: `JDS_WEB_TOKEN` of at least 16 characters, else `JDS_WEB_TOKEN_FILE` naming a regular 0600 file with at least 16 characters after trimming one trailing newline, else a generated 256-bit per-run token. An invalid supplied env or file source exits 2 before server start and never falls back. The token appears only in the startup URL. `serve --json` prints exactly one startup JSON object and no further stdout. The running server writes the URL to a mode-0600 runtime status file outside the workspace (under `$XDG_RUNTIME_DIR/jds/` or the temp directory) and removes it on exit; `serve --status` prints `{"running": true, ...}` with the URL when the recorded PID is alive (exit 0) or `{"running": false}` (exit 1). |

Routes, cookie handling, sandboxing, and header rules are in `artifacts.md` and `security.md`.

## Configuration defaults (`jds.toml`)

`jds.toml` contains non-secret configuration only. Defaults:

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

## Exit-code quick reference

| Condition | Exit code |
|---|---|
| Success | 0 |
| Domain failure or negative check (not found, failed verification, failed audit, stale handoff reference, unknown or inactive edge, missing raw ID on claim add, unverified claim for long-term research fact, blocked-only ingest, no candidates, all providers failed) | 1 |
| Usage, configuration, or invalid-input error (unknown command, missing required argument, invalid enum, overlong card text, invalid handoff schema, `resume --open` greater than 3, non-HTTP(S) URL, uninitialized workspace, restore into populated workspace, invalid token source, explicit occupied web port) | 2 |
