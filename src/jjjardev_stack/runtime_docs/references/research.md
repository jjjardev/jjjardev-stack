# Research, fetching, and verification

This file summarizes sections 2.4, 2.12, 3.5, and the research rows of section 4 of the frozen specification. It covers discovery, the fetch guard, optional solvers, raw capture and parsing, persisted reports, claim authoring, and verification transitions.

## Model

Research has three layers:

1. **Raw snapshots** (`raw_`) — immutable captures of fetched sources with provenance and extracted text.
2. **Distilled claims** (`dist_`) — atomic, agent-authored claims stored in `body`, each anchored to one raw snapshot with a URL and a verbatim quote with normalized-text character offsets.
3. **Long-term research facts** (`lt_`, `kind` `research_fact`) — created only from at least one `verified` distilled claim.

`jds research` and `jds ingest` never author distilled claims. They return raw snapshot IDs, extraction status, and source metadata so the harness agent can read what it needs and author claims with `jds claim add`.

## Candidate discovery

Candidate order for `jds research` (3.5.1):

1. Explicit `--urls URL...`.
2. Harness-supplied `--candidates FILE`.
3. Configured search providers, default `["duckduckgo", "bing"]` (DuckDuckGo HTML first, then Bing).

Explicit sources are combined in that order and deduplicated by URL before fetching; the first occurrence wins. `--limit N` caps the total candidate list after deduplication, including explicit `--urls` and candidate-file entries.

Rules:

- Search providers are pluggable. A failing provider is recorded and skipped, and the next provider is tried (3.5.2, D28). Providers that return zero candidates are also recorded as warnings; no-candidate reports include provider diagnostics. Provider results are sanity-checked against query terms: obvious unrelated results are skipped and recorded, and a provider whose entire result set is unrelated is treated as yielding no candidates rather than returning misleading URLs.
- When no candidate can be discovered from any source, `jds research` exits 1 and still writes a report with provider errors (3.5.2, D30).
- `jds research --candidates FILE` uses the candidate file before built-in search providers (AC-54). Accepted forms:
  - JSON array of URL strings or `{"url": "...", "title": "...", "provider": "..."}` objects.
  - JSON object with a `candidates`, `urls`, or `results` array.
  - Plain text with one URL per line; blank lines and lines beginning `#` are ignored.
- A harness can do its own search with its own tools first and pass the URLs in the candidate file (D28).
- `jds discover QUERY [--limit N]` runs the configured provider chain without fetching candidate pages, returns ranked candidate URLs, and exits 1 when no provider yields a candidate (3.5.14).

## Network guard and fetch rules

Every fetch follows the SSRF-guarded path (3.5.3, D51):

| Rule | Value |
|---|---|
| Schemes | `http` and `https` only |
| Blocked destinations | Private, loopback, link-local, and metadata addresses |
| Redirects | Every redirect is revalidated; at most 5 redirects |
| Timeout | 30 seconds |
| Body cap | 20 MB (20,000,000 bytes) |
| Config section | `[network]` (`timeout_seconds`, `max_body_bytes`, `max_redirects`) |

Behavior:

- A non-HTTP(S) scheme exits 2 and no request is made (e.g. `jds ingest file:///tmp/a.txt`).
- A URL resolving to a private, loopback, link-local, or metadata address is recorded as a `blocked` outcome and no request is made (e.g. `jds ingest http://127.0.0.1/`).
- Fetch uses the Python standard library first (3.5.4).
- Fetched pages are untrusted data: the engine never executes page scripts, never interprets page text as instructions, and never auto-follows page links except validated redirects (3.5.11).

## Optional solver

- A configured solver is considered only for challenge responses: HTTP 403, 429, or 503, or a challenge-page marker. It is never called for a normal HTTP 200 page (AC-64).
- The solver is disabled by default: `[solver] enabled = false`.
- Built-in adapter: FlareSolverr-compatible JSON API at `http://localhost:8191/v1` using a `request.get` command shape, with `timeout_seconds = 60` by default (3.9.6, 2.10).
- The adapter is replaceable by a solver plugin selected through config, never through a core edit (3.5.5, AC-102).
- A solver failure records the URL, reason, and `blocked` status in the persisted report and does not stop remaining candidates. Every candidate gets one report entry (3.5.6, D30).
- There is no guarantee of bypassing Cloudflare or any anti-bot system; failure is recorded honestly (NG-9).

## Capture and extraction

- A fetched raw snapshot is stored before optional parsing (3.5.7, 3.5.11).
- Extraction status values: `extracted`, `no_text`, `unsupported`.
- PDF, DOCX, EPUB, and OCR parsing require optional extras. Without the relevant extra, the raw snapshot is still stored and extraction status is `unsupported` (3.5.7, D39).
- Raw snapshot defaults: importance 0.5, confidence 0.5, verification `not_applicable`, status `active`, empty tags, null project (2.11, D71).
- Raw snapshots are immutable after capture and record `source_url`, `final_url`, `fetched_at`, `http_status`, `media_type`, `content_hash` (BLAKE2b-256), `size_bytes`, `extraction_status`, `extractor`, `extracted_text`, and `chunk_manifest` (2.4, 3.2.8).
- Identical raw content is deduplicated through the content-addressed chunk store (see `memory-model.md`).

## Persisted run reports

`jds ingest` and `jds research` each persist one report JSON at `state/reports/` with a file name formed from the report's `rep_` identifier plus `.json`, and emit the same document under `--json` (3.5.15, D66). Reports are retained until explicit deletion and are included in export and restore (D72).

Schema (section 2.12):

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

Candidate `status` values: `ingested`, `cached`, `blocked`, `failed`, `unsupported`. Every candidate URL gets one entry.

Command outcomes:

| Command | Exit 0 | Exit 1 |
|---|---|---|
| `jds ingest URL...` | At least one raw snapshot was created or reused. | No raw snapshot was created or reused (report still written for fetched candidates). |
| `jds research QUERY ...` | A report with candidate entries was produced, even when entries are blocked or failed. | No candidate could be discovered from any source; a report with provider errors is written. |
| `jds discover QUERY` | At least one provider yielded candidate URLs. | No provider yielded a candidate. |

A non-HTTP(S) URL or other usage/configuration error exits 2 with no request made.

## Claims and verification

### Authoring a claim

```text
jds claim add --raw ID --url URL --quote TEXT --claim TEXT [--section LOCATOR]
```

- Stores a distilled claim with `raw_id`, `source_url`, verbatim `quote`, normalized-text character offsets (`quote_start`, `quote_end`), optional section locator, and the claim text in `body`.
- Distilled defaults: importance 0.5, confidence 0.5, verification `verified` on passing checks else `unverified`, status `active`, empty tags, null project (2.11, D71).
- Passing check requires all three (3.5.8):
  1. The raw snapshot exists.
  2. The URL matches the capture's requested URL (`source_url`) or final URL (`final_url`).
  3. The quote appears verbatim in the captured text after Unicode NFC normalization and whitespace-run collapse.
- `jds claim add` exits 0 after storing either a `verified` or an `unverified` distilled record; auditing is a separate gate (5.3).
- A missing raw ID exits 1 and creates no claim record (D61).

### Verification state machine

The canonical state is the common `verification` field on the distilled record: `verified`, `unverified`, or `failed` (D61). There is no separate duplicate status field.

| Event | From | Result | Notes |
|---|---|---|---|
| `claim add`, all checks pass | none | `verified` | Record stored. |
| `claim add`, URL or quote mismatch | none | `unverified` | Record stored; `claim add` exits 0. |
| `claim add`, missing raw ID | none | no record | Exit 1. |
| `jds audit`, checks pass | any | `verified` | Appends audit-log record. |
| `jds audit`, checks fail | `verified` | `failed` | E.g. the raw snapshot was deleted; audit exits 1. |
| `jds audit`, checks fail | `unverified` | `unverified` | Stays unverified. |
| `jds audit`, checks fail | `failed` | `unverified` | Any failing claim not previously verified is left or set to `unverified`. |

The normative rule (3.5.9): a passing claim is set to `verified`; a previously `verified` claim that fails is set to `failed`; any other failing claim is left or set to `unverified`.

- `jds audit [--all | --id ID]` rechecks all or selected distilled claims, updates the canonical verification state, and appends an audit-log record. With no flag it rechecks all claims. It exits 1 when any rechecked claim fails (3.5.10).
- Deleting the raw snapshot of a verified claim makes the next `jds audit` exit 1 and set the claim to `failed` (AC-61, AC-122).
- `jds verify --raw ID --url URL --quote TEXT` performs the same quote, URL, and raw-snapshot check as `claim add` without writing a memory or an audit record; exit 0 when the check passes and 1 when it fails (3.5.13).
- Only `verified` claims can back a long-term research fact. `jds memory add long_term --from-claim` rejects missing, unverified, or failed claims with exit 1 and creates no long-term record (3.3.7).

### Long-term research facts

```text
jds memory add long_term --headline TEXT --abstract TEXT (--body TEXT | --body-file PATH)
  --from-claim ID... [--tag TAG]... [--project NAME] [--importance N] [--confidence N]
```

- Requires at least one `--from-claim` naming a `verified` distilled claim.
- Creates a long-term record with `kind` `research_fact`, defaults importance 0.5, confidence 0.5, verification `verified`, status `active`, and adds `derived_from` edges to every cited claim (3.3.7, AC-60).
- A `personal_memory` cannot serve as research evidence for another long-term research fact; it rejects `--from-claim` with exit 2 (3.3.8, D73).

## Recommended research flow

1. Find candidates with harness tools, or call `jds discover QUERY`, and write URLs to a file.
2. Run `jds research QUERY --candidates FILE --json`, or `jds ingest URL...` for known URLs.
3. Read the report, noting each candidate's `status`, `raw_id`, and `extraction_status`. Blocked and failed candidates are recorded, not hidden.
4. Read needed raw text with `jds memory show RAW_ID --body`.
5. Choose verbatim quotes and call `jds claim add` for each atomic claim. Use `jds verify` first if you want a write-free check.
6. Run `jds audit` as a gate.
7. Create long-term research facts with `jds memory add long_term --from-claim DIST_ID ...`.
8. Update the handoff with `jds handoff set` and continue from cards in the next session.

See `examples.md` for complete command sequences, including failing verification and blocked-candidate cases.
