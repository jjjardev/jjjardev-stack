# Plugins

This file summarizes section 5.4 and the plugin-related rules in sections 3.5, 3.7, 3.9, and 4 of the frozen specification, plus D8, D11, D28, D30, D33, D39, D50.

## Discovery and failure isolation

Plugins are Python entry points discovered at startup. Each plugin exposes `name` and a documented callable for its interface. Configuration selects plugin order or adapter name. A missing or broken plugin logs a warning and is skipped; it never prevents the command from running with the remaining built-ins (5.4, 3.9.5).

Entry-point groups:

| Interface | Entry-point group |
|---|---|
| Search providers | `jjjardev_stack.search_providers` |
| Fetchers | `jjjardev_stack.fetchers` |
| Solvers | `jjjardev_stack.solvers` |
| Parsers | `jjjardev_stack.parsers` |
| Embedders | `jjjardev_stack.embedders` |
| Artifact renderers | `jjjardev_stack.renderers` |

- Discovery reads installed Python entry points in these groups at startup.
- A plugin that fails to load or raise is warned about on stderr and skipped; built-in paths continue (3.9.5, section 4).
- A failing renderer plugin is skipped while built-in renderers still serve (AC-101).
- A failing search provider is skipped and the next provider is tried (AC-103).
- A configured solver plugin overrides the built-in solver without core edits (AC-102).
- Plugin code runs in the local `jds` process. Install only plugins you trust, and never store credentials in `jds.toml`.

The exact callable contract for each interface is defined by the plugin interface in the package source (`src/jjjardev_stack/plugins.py` holds the group names and discovery entry point). The details below cover what configuration and behavior the specification fixes.

## Search providers

- Purpose: turn a query into ranked candidate URLs for `jds discover` and `jds research`.
- Built-ins: `duckduckgo` (DuckDuckGo HTML) then `bing`, configured in order:

  ```toml
  [search]
  providers = ["duckduckgo", "bing"]
  ```

- A failing provider is recorded and skipped so the next provider is tried (3.5.2).
- When no provider yields a candidate, `jds research` exits 1 with a report containing provider errors, and `jds discover` exits 1 (3.5.2, 3.5.14, AC-115).
- `jds research` candidate order is `--urls`, then `--candidates FILE`, then configured search providers (3.5.1).
- Every candidate entry in a report records its `provider` and appears exactly once (2.12, D66).

## Fetchers

- Purpose: retrieve candidate URLs for research capture.
- Built-in path: the Python standard library fetcher first, behind the SSRF guard (3.5.3, 3.5.4, D51).
- Fetch rules that apply to all fetching: `http` and `https` only; private, loopback, link-local, and metadata addresses blocked; every redirect revalidated; 30-second timeout; 20 MB body cap; at most five redirects (defaults in `[network]`).
- Fetched content is untrusted data: page scripts are never executed, page text is never interpreted as instructions, and page links are never auto-followed except validated redirects (3.5.11).
- A fetcher plugin is discovered through `jjjardev_stack.fetchers`; a broken one is skipped with a warning while the built-in path continues.

## Solvers

- Purpose: optionally handle challenge responses such as HTTP 403, 429, or 503, or a challenge-page marker (3.5.4).
- Built-in adapter: FlareSolverr-compatible JSON API at `http://localhost:8191/v1` using a `request.get` command shape (3.9.6).
- Disabled by default and selected by configuration only:

  ```toml
  [solver]
  enabled = false
  adapter = "flaresolverr"
  url = "http://localhost:8191/v1"
  timeout_seconds = 60
  ```

- A solver is never called for a normal HTTP 200 page (AC-64).
- A solver plugin selected by `adapter` name overrides the built-in adapter without core edits (AC-102).
- Solver failure records the URL, reason, and `blocked` status in the persisted research report and does not stop remaining candidates; every candidate gets one report entry (3.5.6, D30).
- No bypass guarantee exists for Cloudflare or any anti-bot system (NG-9).

## Parsers

- Purpose: extract text from fetched payloads after the raw snapshot is stored.
- Extraction status values: `extracted`, `no_text`, `unsupported` (2.4, 3.5.7).
- PDF, DOCX, EPUB, and OCR parsing require optional extras. When the relevant extra is absent, the raw snapshot is still stored and extraction status is `unsupported` (3.5.7, D39, AC-63).
- Optional extras declared by the package: `documents` (PDF, DOCX, EPUB libraries) and `dense` (dense embeddings). The core has no third-party runtime dependencies.
- A parser plugin is discovered through `jjjardev_stack.parsers`; a failing parser plugin is skipped with a warning and the raw capture remains available.

## Embedders

- Purpose: supply dense vectors for hybrid retrieval when the optional dense extra is installed.
- Default dense model: `BAAI/bge-small-en-v1.5` (2.10, 3.4.4).
- Without the dense extra, retrieval uses 256-dimension FNV-1a sparse-hash vectors so hybrid search still operates (D50). The active retrieval mode is reported in `jds search --json` output (3.4.3, AC-42).
- `[retrieval] sparse_dimensions = 256` and `dense_model` are configurable defaults.
- An embedder plugin is discovered through `jjjardev_stack.embedders`; a failing plugin is skipped with a warning while sparse fallback retrieval continues.

## Artifact renderers

- Purpose: render artifact types in the local viewer and register additional artifact types.
- Built-in types: `md`, `txt`, `html`, `json`, `csv`, `svg`, and `experiment`. Any other type uses the generic renderer unless a renderer plugin is registered or `--renderer NAME` selects one (3.7.1, D33).
- The artifact manifest records the renderer name in its `renderer` field (2.7).
- A renderer plugin is discovered through `jjjardev_stack.renderers`; a failing renderer plugin is skipped while built-in renderers still serve (AC-101).
- Viewer security rules apply regardless of renderer: HTML/SVG inline rendering only under `/preview` inside an iframe sandbox without `allow-same-origin`; file downloads attachment-only with `nosniff` and sandboxing CSP for active types.

## Registering a plugin package

A plugin distribution declares its entry points in its own packaging metadata, for example in its `pyproject.toml`:

```toml
[project.entry-points."jjjardev_stack.search_providers"]
example_search = "example_pkg.provider:PROVIDER"
```

Each entry must expose `name` and the documented callable for its interface. No core stack file is edited to add a plugin; install the plugin distribution and select it through configuration where configuration applies (search provider order, solver `adapter`, `dense_model`), or with `--renderer NAME` for a renderer.

## Related checks

- AC-101: failing renderer plugin is skipped while built-in renderers still serve.
- AC-102: configured solver plugin overrides the built-in solver without core edits.
- AC-103: failing search provider is skipped with the next provider tried.
- AC-115: `jds discover` exits 1 when every configured search provider fails.
- AC-108: a clean checkout without optional extras passes the core test suite.
