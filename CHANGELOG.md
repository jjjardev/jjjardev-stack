# Changelog

All notable changes to `jjjardev-stack` are documented here. Format follows
Keep a Changelog; versions follow semantic versioning.

## [0.1.5] — 2027-01-01

### Added

- `jds status` read-only orientation summary (workspace, version, docs drift,
  handoff summary, stale handoff cards, recent audit activity, lock state,
  viewer status).
- `jds init --refresh-docs` to refresh workspace runtime docs from the
  installed package without touching state/config/handoff/artifacts; `jds check`
  warns on runtime-doc drift.
- `jds check` non-fatal secret-pattern warnings for non-raw memory cards and
  text artifact files.
- `jds resume` recent-activity warning when audit records from the last 5
  minutes carry a different harness/session identity.
- `jds claim add` duplicate advisory with `--force` override.
- `jds serve --status` and a mode-0600 runtime status file outside the
  workspace; shared viewer token docs.
- Scripted resume-contract regression test; spec revision 7 (D81–D86, 162 ACs).

## [0.1.4] — 2027-01-01

### Added

- Cross-process workspace write lock for state-changing CLI commands
  (`.jds.lock`; default wait 5 s, `JDS_LOCK_TIMEOUT` override, exit 1 retry text).
- `jds handoff set --expect UPDATED_AT` compare-and-swap guard.
- `jds memory confirm ID` to refresh `updated_at` on active asserted memory
  cards without rewriting content.
- Optional `JDS_AGENT` / `JDS_SESSION` audit identity fields and `jds log`
  filters (`--since`, `--actor`, `--action`, `--status`, `--harness`).
- Multi-harness contract in `skill_reference/multi-harness.md`.
- Extras CI coverage for optional `documents` and `dense` dependencies.
- Full docs-sync guard, changelog, and next-state theme toggle label.

### Changed

- Curation/freshness behavior from 0.1.3 is now part of the frozen contract
  revision 6 (decisions D75–D80).
- README and skill references document locking, handoff CAS, identity, and
  multi-workspace guidance.

## [0.1.3] — 2027-01-01

### Added

- `jds memory list` defaults to active cards; `--all` includes retained
  history; `--limit`/`--offset` paginate; `--stale-days` surfaces old asserted
  cards; `jds resume` warns on >30-day asserted handoff cards.
- Redaction of `?token=` URL parameters, `JDS_WEB_TOKEN` assignments, and other
  secret values on memory writes.
- `.gitignore` coverage for database/backup/outbox artifacts.

## [0.1.2] — 2027-01-01

### Added

- Memory cadence guidance in `SKILL.md`, runtime docs, and workspace
  `AGENTS.md`; README protocol summary updated.

## [0.1.1] — 2027-01-01

### Fixed

- Handoff validation errors report actual lengths/counts.
- `jds memory update` warns on card/body drift.
- Skill automatic startup resolves an existing `~/jjjardev-workspace` and
  never initializes `$HOME` or `/`.
- CI actions upgraded to `actions/checkout@v7` and `actions/setup-python@v7`.

## [0.1.0] — 2027-01-01

### Added

- Initial public release: five SQLite memory vaults, graph retrieval, verified
  research claims, pointer handoff, artifact studio, token-gated viewer,
  export/restore, TAM integration, and the `jds` CLI.
