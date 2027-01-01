# Worked examples

Every command below uses only the CLI surface in section 5.3 of the frozen specification. Memory, edge, artifact, run, and report IDs are illustrative placeholders in the stack's prefixed ULID format; substitute the IDs your own commands return. Use `--json` on any command when another tool parses the output.

Example ID legend:

| Example | Illustrative ID |
|---|---|
| Raw snapshot | `raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H` |
| Distilled claim | `dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J` |
| Short-term memory | `st_01JQ8Z3K5N0A2B3C4D5E6F7G8K` |
| Long-term memory | `lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M` |
| Temporary memory | `tmp_01JQ8Z3K5N0A2B3C4D5E6F7G8N` |
| Graph edge | `edge_01JQ8Z3K5N0A2B3C4D5E6F7G8P` |
| Artifact | `art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q` |
| Run record | `run_01JQ8Z3K5N0A2B3C4D5E6F7G8R` |
| Report | `rep_01JQ8Z3K5N0A2B3C4D5E6F7G8S` |

## 1. Initialize, check, and resume

```bash
jds init
jds check
jds handoff show --json
jds resume
```

- `jds init` creates the runtime subset (five vaults, graph database, config, audit log, `HANDOFF.json`, skill documentation copies) and is idempotent.
- `jds check` exits 0 on a clean workspace and 1 on any defect.
- `jds resume` validates the handoff and prints the handoff plus cards without bodies.

## 2. Capture a source, verify a claim, create a long-term research fact

```bash
jds ingest https://example.com/article --json
# Report is persisted under state/reports/; raw snapshot ID is returned.

jds memory show raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H --body

jds verify \
  --raw raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H \
  --url https://example.com/article \
  --quote "Verbatim sentence from the captured page."

jds claim add \
  --raw raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H \
  --url https://example.com/article \
  --quote "Verbatim sentence from the captured page." \
  --claim "The article states that the quoted sentence appears in the source." \
  --section "introduction"
# Stores dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J as verified; exits 0.

jds audit --id dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J
# Exits 0 when the claim passes.

jds memory add long_term \
  --headline "Local-first tools keep evidence on disk" \
  --abstract "The captured source supports keeping verification evidence in durable local storage without depending on network access." \
  --body "Full claim text and supporting context." \
  --from-claim dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J \
  --tag research \
  --project evidence
# Stores lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M and adds a derived_from edge.

jds links lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M
jds search "local-first evidence" --type long_term --graph on --json
```

The headline has 6 words and the abstract has 16 words, both within the card limits. `jds verify` performs the same quote, URL, and raw-snapshot check as `jds claim add` without writing anything. `jds claim add` stores the distilled record even on a mismatch; `jds audit` is the separate gate.

## 3. Verification failures and transitions

### Quote mismatch: stored unverified, cannot back a research fact

```bash
jds claim add \
  --raw raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H \
  --url https://example.com/article \
  --quote "This sentence is not in the captured page." \
  --claim "An unsupported assertion."
# Exits 0 and stores dist_01JQ8Z3K5N0A2B3C4D5E6F7G8W with verification unverified.

jds memory add long_term \
  --headline "Unverified assertion about local-first tools" \
  --abstract "This claim is not backed by a verified distilled record and must not be stored." \
  --body "Unsupported assertion." \
  --from-claim dist_01JQ8Z3K5N0A2B3C4D5E6F7G8W
# Exits 1; no long-term record is created.

jds audit --id dist_01JQ8Z3K5N0A2B3C4D5E6F7G8W
# Exits 1; the claim remains unverified.
```

### URL mismatch: stored unverified

```bash
jds claim add \
  --raw raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H \
  --url https://example.com/a-different-page \
  --quote "Verbatim sentence from the captured page." \
  --claim "Claim text anchored with a URL that does not match the capture."
# Exits 0 and stores the claim with verification unverified.
```

### Missing raw snapshot: exit 1, nothing stored

```bash
jds claim add \
  --raw raw_01JQ8Z3K5N0A2B3C4D5E6F7G8X \
  --url https://example.com/article \
  --quote "Verbatim sentence from the captured page." \
  --claim "Claim text with a nonexistent raw ID."
# Exits 1; no distilled record is created.
```

### Deleting the raw snapshot of a verified claim

```bash
jds memory delete raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H --yes
jds audit --id dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J
# Exits 1; the previously verified claim is set to failed and an audit record is appended.

jds memory add long_term \
  --headline "Failed claim cannot become long-term memory" \
  --abstract "A failed or unverified claim is rejected when used to create a research fact." \
  --body "Failed claim text." \
  --from-claim dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J
# Exits 1; no long-term record is created.
```

## 4. Research with candidates, blocked URLs, and discovery

Create `candidates.txt` with one URL per line (JSON arrays or `{"candidates": [...]}` objects are also accepted):

```text
# lines beginning with # are ignored
https://example.com/article
http://127.0.0.1/internal
```

Then run:

```bash
jds research "local-first knowledge tools" --candidates candidates.txt --limit 10 --json
# Exits 0 when a report with candidate entries is produced, even if some entries are blocked or failed.
# The report is also persisted under state/reports/ (file name begins with rep_).

jds research "local-first knowledge tools" --urls https://example.com/article https://example.com/brief --limit 5
# Explicit --urls are considered before any candidate file or search provider.

jds discover "local-first knowledge tools" --limit 5
# Returns ranked candidate URLs without fetching pages; exits 1 if every provider fails.

jds ingest https://example.com/article
# Exit 0 when a raw snapshot is created or reused.

jds ingest http://127.0.0.1/
# Blocked address: no request is made, a blocked outcome is recorded, and exit is 1 when no snapshot was created.

jds ingest file:///tmp/notes.txt
# Exit 2; no request is made and no snapshot is created.
```

Inspect the persisted report JSON under `state/reports/` to see per-candidate `status` (`ingested`, `cached`, `blocked`, `failed`, or `unsupported`), `reason`, `raw_id`, and `extraction_status`. The file name is the report's `rep_` identifier plus `.json`.

## 5. Short-term and temporary memory, consolidation, cleanup

```bash
jds memory add temporary \
  --headline "Scratch note for current task" \
  --abstract "Short-lived working note for the active task only, with no lasting authority." \
  --body "Working detail that expires." \
  --ttl-hours 2
# Stores tmp_01JQ8Z3K5N0A2B3C4D5E6F7G8N with expires_at two hours out.

jds memory add short_term \
  --headline "Evidence workflow needs audit gates" \
  --abstract "Repeated observation that claims stay unassertable until the audit step passes." \
  --body "Longer working memory text." \
  --tag workflow \
  --project evidence
# Stores st_01JQ8Z3K5N0A2B3C4D5E6F7G8K with importance 0.5, confidence 0.5, verification asserted.

jds search "audit gates" --type short_term --limit 5
# Returning the short-term memory in search increments retrieval_count and updates last_accessed_at.

jds memory update st_01JQ8Z3K5N0A2B3C4D5E6F7G8K \
  --importance 0.8 \
  --body "Updated working memory text."

jds consolidate --dry-run
# Reports the planned promotion of the short-term record; changes nothing.

jds consolidate
# Promotes st_01JQ8Z3K5N0A2B3C4D5E6F7G8K to a long-term personal_memory, adds a derived_from edge,
# sets promoted_to on the short-term record, and marks it promoted.

jds search "audit gates" --graph off
# Default search omits the promoted short-term record; the new long-term record is the active copy.

jds cleanup
# Physically removes expired temporary records.
```

Other consolidation cases: a short-term record with `retrieval_count` at least 3 is promoted; a pinned short-term record is promoted (pin it with `jds memory update ID --pinned`); an active unpinned short-term record whose last access, or creation time when never accessed, is older than 30 days is archived and excluded from default search.

## 6. Supersede long-term memory and record a contradiction

### Supersede a research fact

```bash
jds memory supersede lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M \
  --headline "Refined claim headline" \
  --abstract "Updated summary of the verified claim within the abstract limits and scope." \
  --body "Refined body text." \
  --from-claim dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J \
  --tag updated \
  --project evidence \
  --importance 0.8 \
  --confidence 0.9
# Creates a new active research_fact (for example lt_01JQ8Z3K5N0A2B3C4D5E6F7G8T),
# adds supersedes and superseded_by edges, and keeps the old record with status superseded.

jds search "local-first evidence" --type long_term
# Default search omits the superseded record.

jds handoff set \
  --task "Continue from the refined claim" \
  --memory lt_01JQ8Z3K5N0A2B3C4D5E6F7G8T:"Active successor claim"
```

### Supersede a personal memory and reject invalid evidence flags

```bash
jds memory supersede lt_01JQ8Z3K5N0A2B3C4D5E6F7G8V \
  --headline "Refined personal workflow note" \
  --abstract "Updated summary of the consolidated personal memory, keeping its asserted status." \
  --body "Updated personal memory text."
# Inherits kind personal_memory, tags, project, importance, and confidence; verification stays asserted.

jds memory supersede lt_01JQ8Z3K5N0A2B3C4D5E6F7G8V \
  --headline "Invalid evidence on personal memory" \
  --abstract "Personal memory records reject the from-claim flag with exit code two." \
  --body "Text." \
  --from-claim dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J
# Exits 2; no successor is created.
```

### Contradiction without auto-resolution

```bash
jds link lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M contradicts lt_01JQ8Z3K5N0A2B3C4D5E6F7G8T --weight 0.7
jds links lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M
# Returns the active contradicts edge; both records stay active until a supersession decision.
```

## 7. Graph maintenance: link, relink, unlink

```bash
jds link lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M about raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H \
  --weight 0.6 \
  --evidence dist_01JQ8Z3K5N0A2B3C4D5E6F7G8J
# Creates active edge edge_01JQ8Z3K5N0A2B3C4D5E6F7G8P, version 1.

jds link lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M about raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H --weight 0.8
# Same tuple: creates edge_01JQ8Z3K5N0A2B3C4D5E6F7G8B as the active version; version 1 stays stored as inactive.

jds links lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M
# Shows only the active edge with relation, weight, version, and endpoints.

jds unlink edge_01JQ8Z3K5N0A2B3C4D5E6F7G8B
# Deactivates the edge and appends an audit record.

jds unlink edge_01JQ8Z3K5N0A2B3C4D5E6F7G8B
# Exits 1: the edge is already inactive.

jds link lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M about raw_01JQ8Z3K5N0A2B3C4D5E6F7G8H
# Relinking the tuple creates the next active version.

jds link lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M supports dist_01JQ8Z3K5N0A2B3C4D5E6F7G8X
# Exits 1: the target memory does not exist.
```

## 8. Artifacts, versions, experiments, and the viewer

```bash
jds artifact create \
  --type md \
  --title "Evidence brief" \
  --file brief.md \
  --source lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M
# Creates art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q with version 1 and verification derived from the source memory.

jds artifact list --query "Evidence"
jds artifact show art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q --json
jds artifact open art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q --file brief.md
# Writes the exact file bytes to stdout without --json.

jds artifact open art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q --file brief.md --json
# Emits one envelope with path, version, bytes, encoding, and content.

jds artifact create \
  --type html \
  --title "Evidence brief" \
  --file index.html \
  --source lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M \
  --version-of art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q
# Appends version 2; version 1 remains readable.

jds artifact show art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q --version 1
jds artifact open art_01JQ8Z3K5N0A2B3C4D5E6F7G8Q --version 1 --file brief.md

jds artifact create --type notebook --title "Scratch pad" --file notes.txt
# Unknown type uses the generic renderer.
```

### Experiment artifact

With `analysis.py` and `data.csv` present in the working directory:

```bash
jds artifact create \
  --type experiment \
  --title "Reproduce analysis" \
  --file analysis.py \
  --input data.csv \
  --entry-command "python3 files/analysis.py files/data.csv summary.json" \
  --output summary.json
# Stored files and the copied input live under versions/1/files/. The manifest records entry
# argv, inputs, environment snapshot, declared outputs, and initial checksums.

jds artifact show art_01JQ8Z3K5N0A2B3C4D5E6F7G8A
# Metadata only: experiment fields and runs list, no run has happened yet.

jds artifact run art_01JQ8Z3K5N0A2B3C4D5E6F7G8A
# Runs the entry argv with shell=False in versions/1/ and appends a run record with status,
# exit code, timing, stdout and stderr log paths, and output checksums. Output paths are
# relative to versions/1/; summary.json is written there and its checksum is recorded.

jds artifact show art_01JQ8Z3K5N0A2B3C4D5E6F7G8A
# The runs list now references the new run_ identifier.
```

A failed run is recorded with status `failed`, exit code, and logs; the artifact remains readable. Creating or viewing an artifact never runs an experiment. Secret-named environment variables are redacted in the environment snapshot and logs.

### Local viewer

```bash
jds serve
# Defaults to 127.0.0.1:8770; prints the tokenized startup URL.

jds serve --host 127.0.0.1 --port 8790
jds serve --json
# Emits one startup JSON object and no further stdout.

JDS_WEB_TOKEN_FILE="$HOME/.config/jds-web-token" jds serve
# The file must be a regular 0600 file containing at least 16 characters after trimming one trailing newline.
```

Open the startup URL in a browser. The token is exchanged for an `HttpOnly`, `SameSite=Strict` cookie and removed from the redirect `Location`. Every unauthenticated request gets HTTP 401. Gallery, artifact detail, audit view (`/audit`), and bundled static assets are read-only; HTML and SVG previews run only in the sandboxed `/preview` iframe; file downloads are attachments.

## 9. Audit log, export, restore, and workspace selection

```bash
jds log --tail 10
jds --json log --tail 10

jds export --out backups/jjjardev-2027-01-01.tar.gz
# Portable tar.gz with vaults, graph, artifacts, audit log, persisted reports, handoff, and config without environment secrets.

jds restore backups/jjjardev-2027-01-01.tar.gz
# Only into an empty or uninitialized workspace; verifies archive hashes and restores persisted reports.
# Into a populated workspace this exits 2 without changing files.

jds --workspace /home/jjjarder/Desktop/PROJECTS/JJJARDEV/jjjardev_stack --json check
JDS_WORKSPACE=/home/jjjarder/Desktop/PROJECTS/JJJARDEV/jjjardev_stack jds check
```

## 10. Exit-code drills

| Command | Expected result |
|---|---|
| `jds ingest file:///tmp/notes.txt` | Exit 2; no request made, no snapshot created |
| `jds ingest http://127.0.0.1/` | Blocked outcome recorded with no request; exit 1 when no snapshot was created or reused |
| `jds claim add` with a missing raw ID | Exit 1; no distilled record stored |
| `jds claim add` with a mismatching quote | Exit 0; distilled record stored as `unverified` |
| `jds audit --id` on that unverified claim | Exit 1; claim remains `unverified` |
| `jds memory add long_term --from-claim` on an unverified claim | Exit 1; no long-term record created |
| `jds memory update` on a raw, distilled, or long-term ID | Exit 1; record unchanged |
| `jds memory supersede` on a `personal_memory` with `--from-claim` | Exit 2; no successor created |
| `jds resume --open 4` | Exit 2 |
| `jds handoff set` with six `--memory` entries | Exit 2; previous `HANDOFF.json` intact |
| `jds handoff set` referencing a superseded or deleted ID | Exit 1 |
| `jds link` naming a missing endpoint | Exit 1 |
| `jds unlink` naming an unknown or inactive edge | Exit 1 |
| `jds restore` into a populated workspace | Exit 2; files unchanged |
| `jds serve --port` with an explicitly configured occupied port | Exit 2 |
| `jds serve` with a token file whose mode is not `0600` | Exit 2 before server start, no fallback token |
| `jds check` after corrupting a raw chunk byte or an active edge endpoint | Exit 1 |
