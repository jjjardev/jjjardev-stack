# Artifacts, experiments, and the local viewer

This file summarizes sections 2.7, 3.7, 3.8, and 5.5 of the frozen specification.

## Model

Artifacts are separate from memories. They live under `artifacts/art_ULID/` where the directory name is the artifact's `art_` identifier. `manifest.json` is the source of truth for metadata, versions, sources, and hashes. Artifacts are never stored as memories, artifact file bodies never enter the memory FTS index, and search or retrieval never loads artifact file bodies. Artifact bodies enter agent context only through an explicit `jds artifact open` or the browser viewer.

## Built-in types

| Type | Renderer |
|---|---|
| `md` | Built-in Markdown rendering |
| `txt` | Built-in plain-text rendering |
| `html` | Built-in HTML artifact; inline preview only under `/preview` in a sandboxed iframe |
| `json` | Built-in JSON rendering |
| `csv` | Built-in CSV rendering |
| `svg` | Built-in SVG artifact; inline preview only under `/preview` in a sandboxed iframe |
| `experiment` | Reproducible experiment bundle |
| Any other type | Generic renderer, or a registered renderer plugin selected with `--renderer NAME` |

Built-in Markdown, JSON, CSV, and plain-text artifacts render through sanitized server-side templates.

## Manifest schema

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

Manifest rules:

- `source_memory_ids` lists the memories cited by the artifact. Source references must be existing non-temporary memory IDs; missing or temporary sources are rejected with exit 1 (3.7.3).
- Each version records at least file path, SHA-256, byte size, and media type for every file, plus its `verification_status` and timestamps.
- An experiment version carries an `experiment` object; non-experiment versions carry `null`.
- Manifest writes use temp-file plus atomic rename (5.2). A failed create leaves no visible new version or partial manifest (3.7.4).

### Artifact verification status

`verification_status` is computed from the source memories' canonical `verification` values (2.7, D32, D71):

| Source states | `verification_status` |
|---|---|
| Every source memory is `verified` | `verified` |
| At least one source is `verified` and at least one source is not | `partial` |
| No source is `verified`, and every source is `not_applicable`, or there are no sources | `not_applicable` |
| Every other mix with no verified source | `unverified` |

## Versions

- Each `jds artifact create` adds a new immutable version.
- `--version-of ARTIFACT_ID` appends a version to an existing artifact while preserving earlier versions; previous versions stay readable.
- `jds artifact show`, `jds artifact open`, and `jds artifact run` accept `--version N`; an omitted version selects the latest (D65). For example, `--version 1` still returns version 1 bytes after version 2 exists.

## Commands

### Create

```text
jds artifact create --type TYPE --title TITLE --file PATH [--file PATH]...
                     [--source ID]... [--renderer NAME] [--version-of ARTIFACT_ID]
                     [--entry-command "ARG ARG"] [--input PATH]... [--output PATH]...
```

- `--file` is repeatable and supplies the file or files stored in the version under `versions/<n>/files/`.
- Existing `--input` files are also copied into `versions/<n>/files/` under their basenames so the bundle remains reproducible; each declared input stays in `experiment.inputs` and has a checksum in `initial_checksums`. `.env` and `.env.*` inputs are rejected.
- `--source` is repeatable and cites existing non-temporary memories.
- `--renderer` selects a renderer by name; built-in types use their built-in renderer by default, and unknown types use the generic renderer unless a renderer plugin is selected.
- `--version-of` appends a version to an existing artifact instead of creating a new artifact.
- Experiment flags: `--entry-command "ARG ARG"`, repeatable `--input PATH`, repeatable `--output PATH`.
- Creation never runs an experiment.

### List and show

- `jds artifact list [--type TYPE] [--query TEXT]` returns metadata only and never reads artifact file bodies. `--query` matches metadata only.
- `jds artifact show ID [--version N]` returns manifest metadata without file bodies; omitted version selects the latest.

### Open

```text
jds artifact open ID --file PATH [--version N]
```

- Without `--json`, writes the exact selected file bytes to stdout.
- With `--json`, emits one envelope with `path`, `version`, `bytes`, `encoding`, and `content`, where `encoding` is `utf-8` or `base64`.
- Omitted version selects the latest.
- A missing artifact, version, or file exits 1.

### Run

```text
jds artifact run ID [--version N]
```

- Runs only on explicit invocation; creating or viewing an artifact never auto-runs anything.
- Executes the selected version's entry argv with `shell=False` in `versions/<n>/`. Stored files live under `files/`, so a script passed with `--file analysis.py` is invoked as `files/analysis.py`; output paths are relative to `versions/<n>/`.
- Records status, exit code, timing, stdout and stderr log paths, and output checksums in a run record.
- An experiment run failure records status `failed` with exit code and logs; the artifact remains readable.
- Run outputs stay on disk under `versions/<n>/` and their checksums appear in the run record and viewer; outputs are not automatically appended to the immutable manifest file list for `artifact open` downloads.

## Experiment bundles

An experiment version's `experiment` object contains (2.7, 3.7.7, D35, D65):

| Field | Meaning |
|---|---|
| `entry` | Entry command as an argv list, split from `--entry-command` with shell-like quoting and never passed through a shell |
| `inputs` | Input file paths (`--input`) |
| `environment` | Non-secret environment snapshot |
| `outputs` | Declared output paths (`--output`) |
| `initial_checksums` | Checksums of the initial files |
| `runs` | Ordered list of run IDs (`run_`) |

Each execution appends `run.json` under the version's `runs/` directory in a folder named with the run's `run_` identifier. The run record stores status, exit code, timing, log paths (stdout and stderr), and output checksums.

Secret handling for experiments (3.7.9, D52):

- Environment snapshots and logs redact values for variables whose names match secret patterns.
- `.env` files are never copied.

## Local web viewer

`jds serve [--host HOST] [--port N]` starts an on-demand, read-only, stdlib `ThreadingHTTPServer` for locally viewing artifacts.

### Startup and auth

- Default bind: `127.0.0.1:8770` (`[web]` defaults). Binding a non-loopback host requires an explicit `--host`.
- When the port is not explicitly configured and the default or selected port is occupied, the server scans upward. An explicitly requested occupied port exits 2 without fallback.
- Token resolution order (3.8.2, D57):
  1. `JDS_WEB_TOKEN` with at least 16 characters.
  2. `JDS_WEB_TOKEN_FILE` naming a regular file whose mode is `0600` and that contains at least 16 characters after trimming one trailing newline.
  3. A generated 256-bit per-run token.
- An invalid supplied env or file source exits 2 before server start and never falls back. A token file with a mode other than `0600` exits 2.
- The token appears only in the startup URL. `serve --json` prints exactly one startup JSON object and no further stdout.
- A valid `GET /?token=...` sets an `HttpOnly`, `SameSite=Strict`, `Path=/` cookie and returns a 302 redirect to `/` without the token. Token comparison uses `hmac.compare_digest`.
- Every unauthenticated request returns HTTP 401 with no artifact data or HTML fragment.

### Routes

In the route shapes below, `ID`, `VERSION`, and `PATH` are path segments.

| Route | Auth | Behavior |
|---|---|---|
| `GET /?token=TOKEN` | token query | Sets the cookie; 302 redirect to `/` without the token |
| `GET /` | cookie | Gallery with server-side metadata search, type and tag filters, sorting, and a navigation link to `/audit` |
| `GET /artifacts/ID` | cookie | Detail page with the selected version, source memory cards, verification state, version history, experiment run history, and file download links |
| `GET /artifacts/ID/file/VERSION/PATH` | cookie | Attachment-only download: `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, and a sandboxing CSP for active types |
| `GET /artifacts/ID/preview/VERSION/PATH` | cookie | Sandboxed inline preview for HTML and SVG only, used inside the preview iframe |
| `GET /audit` | cookie | Read-only audit view, newest first, with actor, action, and status filters and no edit or delete controls |
| `GET /static/PATH` | cookie | Bundled local CSS and script assets with traversal-safe resolution |
| Anything else | — | 404 |

### Behavior and security properties

- The viewer is read-only: it exposes no create, edit, delete, or run endpoints (3.8.3, NG-11).
- Gallery cards show title, type, version, status, and update time without loading artifact bodies (3.8.4).
- HTML and SVG files are never rendered inline in the viewer origin. Inline rendering happens only under `/preview` inside an iframe whose `sandbox` attribute contains `allow-scripts` and never `allow-same-origin`, and preview responses also carry a sandboxing CSP (3.8.6, 5.5, AC-92, AC-93).
- `/file` responses always send `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`, and a sandboxing CSP for active types, so direct navigation cannot execute an artifact in the viewer origin or read the viewer cookie (D59, AC-129).
- Artifact paths are resolved strictly inside the artifacts root; traversal attempts return HTTP 404 and leak no filesystem detail (3.8.9).
- Bundled CSS and script assets are served only through authenticated `GET /static/PATH`; there are no external CDN, font, or script dependencies (3.8.7, D67).
- Pages are responsive down to a 360 CSS-pixel viewport with no horizontal overflow, and provide light, dark, and system themes, semantic landmarks, visible keyboard focus, labelled controls, and WCAG 2.1 AA contrast for text and interactive states. Raw sandboxed HTML/SVG previews are excluded from this accessibility scope (3.8.8, D69).

### Performance target

- PT-4: on the reference host with the deterministic 500-artifact, 5,000-file fixture, authenticated gallery metadata queries respond in under 500 ms p95.
