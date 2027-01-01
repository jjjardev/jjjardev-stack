# TEST_NOTES — jjjardev-stack Stage 7 evidence

Date: 2027-01-01
Contract: `spec/spec.md` FROZEN revision 5 (SHA-256 `d1a8556fcaccbf74e914df0958dccfc6e3ba1d5d52afba367fba0e6c517c4c96`)

## Automated sweep

| Gate | Command | Result |
|---|---|---|
| Analyzer | `ruff check src tests` | PASS |
| Format | `ruff format --check src tests` | PASS (41 files) |
| Bytecode | `python3 -m compileall -q src tests` | PASS |
| Tests | `python3 -m pytest -q` | PASS — 193 tests |

Latest verified run: **193 tests passed** (fresh-user acceptance fixes added 13 regression tests; see sweep logs and `reports/final-report.md`).

## Acceptance mapping

- `python3 /home/jjjarder/.agents/skills/the-artifact-method/scripts/ac-runner.py coverage spec` → **PASS**, 139/139 acceptance criteria mapped (manual declarations point to test files and Stage 7 evidence).
- Every acceptance criterion is exercised by `tests/test_acceptance_cli.py`, `tests/test_acceptance_web.py`, `tests/test_audit_fixes.py`, `tests/test_research.py`, `tests/test_memory_handoff.py`, `tests/test_graph_retrieval.py`, `tests/test_artifacts.py`, `tests/test_main_core.py`, or the browser/perf/fresh-subagent receipts below.

## Browser evidence

- Webtap flow: `spec/flows/gallery_audit.json` on `http://127.0.0.1:8770` → **10/10 steps PASS**, evidence under `evidence/stage7/webtap/`.
- Playwright browser receipt: `evidence/stage7/browser-receipt.json` → **24/24 checks PASS**, screenshots `01`–`10` (including dark/light themes, filtered empty state, experiment detail, skip-link focus transfer, 360px gallery/audit/detail/experiment).
  - Header/footer aligned with main container; single-row header under 90px
  - Skip link present; `aria-current="page"` on active nav only
  - AC-90 gallery authenticated load
  - AC-95 desktop + 360px mobile no horizontal overflow (gallery, audit with horizontal table wrapper, detail)
  - Gallery filtered empty state with clear-filters action; audit filtered empty state
  - AC-117/AC-56 audit view + `artifact.create` visible + six scoped column headers
  - AC-96 theme toggle changes `data-theme`, persists after reload, dark theme reachable
  - AC-91 HTML detail renders; source memory cards show headline/abstract/metadata; version history marks current version
  - AC-92 iframe `sandbox="allow-scripts"` without `allow-same-origin`
  - AC-93 sandboxed preview cannot read viewer cookie (`cookie:blocked` inside frame)
  - Experiment runs render logs and checksums; unknown artifact and invalid version return 404 pages
  - No unexpected browser console errors

## Performance evidence

Receipt: `evidence/stage7/perf-receipt.json`

- AC-48 / PT-1: deterministic fixture (10,000 cards, 50,000 edges, seed 1337, 50 queries) → 50 end-to-end warm CLI searches, **p50 287.4 ms, p95 374.6 ms** (target p95 < 500 ms).
- PT-4: 500 artifacts / 5,000 files gallery, **p95 42.9 ms** (target < 500 ms).
- PT-5: `jds check` on the 10,000-card / 50,000-edge fixture → **0.46 s, exit 0** (target < 60 s).

## Fresh-subagent acceptance

- AC-109: fresh subagent given only `/tmp/jds-fresh-ws` AGENTS.md + SKILL.md + handoff completed the resume protocol. Result: task label `Fresh agent resume verification`, next action `Report the task label and all three headline cards (gate: Fresh acceptance)`, all 3 cards returned with correct verification states, zero bodies printed by default. Transcript summary stored at `evidence/stage7/fresh-subagent-resume.txt`.

## Packaging evidence

- Release wheel: `jjjardev_stack-0.1.0-py3-none-any.whl` (148,392 bytes, sha256 `7771606045d0d47932e92f776cb33f477d81b8321886ec51d364c6831b2987b8`), built from release commit `4369912`; clean-venv install + `jds init`/`jds check` PASS; packaged runtime docs include automatic skill startup; uploaded with `SHA256SUMS` to the GitHub release.
- Clean venv install + `jds init` + `jds check` + human memory add/list PASS; installed wheel includes updated `runtime_docs` and copies `SKILL.md`, `AGENTS.md`, `skill_reference/*` into the workspace with no `spec/spec.md` or `HANDOFF.md` reference.

## Fresh-user acceptance round (2027-01-01)

A clean clone of `3f83a36` was installed into an isolated virtualenv and exercised by fresh user-role subagents across four lanes: core memory/handoff/export, research/verification, artifacts/experiments/viewer, and cross-session resume. All core workflows passed; the round surfaced defects that were fixed and covered by `tests/test_user_test_fixes.py`:

- Human `links` output omitted endpoint IDs, relation, weight, and version; human memory cards/search omitted tags, project, link_count, expires_at, and score signals; human artifact/handoff/init/consolidate/run output was minimal or raw JSON. Human output now exposes the documented fields.
- `jds --help` and subcommand help omitted the preprocessed global flags; help now lists `--json`, `--workspace`, and `--config`, and `memory add --help` documents `--task-id`/`--pinned`.
- The documented plain-text candidates file was rejected; candidates files now accept plain text (one URL per line, optional `#` comments) as well as the JSON forms documented in `skill_reference/research.md`.
- Bing discovery returned redirect wrapper URLs; `/ck/a` redirects are now decoded to destination URLs before validation.
- Experiment `--input` files were declared and checksummed without being copied into the bundle; existing input files are now copied under `versions/<n>/files/`, `.env` inputs are rejected, and docs instruct `files/<name>` paths for commands run from the version directory.
- The experiment checksum line overflowed at 360px; `.run-list` children now wrap anywhere, and Playwright verifies the experiment detail page at 360px.
- The preview route sent a duplicate `nosniff` header; the duplicate was removed.

## Fresh-user acceptance round 2 (2027-01-01)

A second clean clone (`34c18ca`) with an isolated virtualenv was retested by five fresh user-role subagents (core memory/CLI, research/verification, artifacts/experiments/viewer, handoff setup, fresh handoff resume). All core workflows passed; round 2 surfaced the following defects, fixed and covered by regression tests:

- `jds export --out` on a directory or unwritable path raised a traceback; export now writes via a temp archive and reports a clean usage error (exit 2) without a traceback.
- `handoff show` semantics match the frozen spec's validate-on-read rule; docs now state that stale references exit 1 and schema violations exit 2.
- `--body` and `--body-file` are mutually exclusive (exit 2).
- `restore` accepts repacked archives containing directory entries while still rejecting symlinks/non-data members; restored-workspace docs note added.
- `memory show` exposes all raw provenance fields (`content_hash`, `size_bytes`, `chunk_manifest`, `fetched_at`, `extractor`); empty human lists print `none`; cleanup lists format cleanly.
- Research reports record zero-result provider warnings, malformed JSON files get a JSON error rather than a URL-line error, and `--limit`/dedupe scope is documented.
- `jds log --tail` rejects negative values with exit 2; all subcommands have help descriptions; `--audit` default-to-all and bidirectional `links` are documented.
- `artifact show` human `files (N)` uses the file count; Markdown previews render lists, links, inline code, blockquotes, and bold safely; PUT/DELETE/PATCH return 405 consistently; the skip link moves focus to `<main>` (verified by Playwright).

## Final acceptance round (chat-first README, 2027-01-01)

- **README Quick setup verbatim:** all 7 steps passed in bash; the run exposed a zsh portability bug (`"$VAR:Why"` triggers the `:P` modifier on macOS default zsh). Fixed to `"${VAR}:Why"` and clarified that installation needs PyPI/wheel access while only research uses network after install.
- **Chat-first setup:** the README now leads with copy-paste prompts for the user's AI harness, with the verified shell procedure below as the Harness runbook. A fresh subagent acting as the harness received only the README prompt and completed the entire setup and demo with **no terminal commands from the user**; all steps passed and the repository remained clean.
- **Final core/research lane:** passed with branches for memory lifecycle, graph, consolidate/archive/supersede, cleanup, research/claims/audit, long-term facts, handoff, log, export/restore, and error paths. Findings fixed in `c039c1a`: `discover` now relevance-checks provider results and skips unrelated Bing output (exits 1 honestly when providers are blocked instead of returning misleading URLs); explicit missing `--config` exits 2; `claim add` returns a card without body/internal fields; Markdown unsafe-link edge case tidied. Fresh-session resume of the final handoff passed using cards only.
- **Final artifacts/viewer lane:** 0 product failures; independent Playwright suite 54/54 checks covering all artifact types, versions, source statuses, human output, experiment input copy/output checksum, secret redaction, token/auth/invalid-token cases, sandbox/CSP, attachment-only downloads, audit filters, themes, skip-link focus, method 405s, traversal 404s, and 360px wrapping. Repo browser evidence remains 24/24 and webtap 10/10.
- **Release wheel:** clean-venv install + `jds init`/`jds check` PASS; `jjjardev_stack-0.1.0-py3-none-any.whl`, 148,392 bytes, sha256 `7771606045d0d47932e92f776cb33f477d81b8321886ec51d364c6831b2987b8`.

## Automatic skill activation test (2027-01-01)

A fresh clean clone with no global `jds` was given to a subagent acting as a harness after the user cast the `jjjardev-stack` skill with a real task. Following `SKILL.md`/`AGENTS.md`'s **Automatic startup on skill load**, it created `.venv`, installed the package (`jds 0.1.0`), initialized the repository workspace idempotently, ran `jds check` clean, resumed the seeded handoff, stored the requested short-term memory, set and validated the handoff, and reported readiness without any terminal commands from the user. Generated runtime docs include the automatic startup instructions; `tests/test_audit_fixes.py::test_init_runtime_docs_are_self_contained` asserts this.

## Final review sweep (2027-01-01)

Re-ran the complete final sweep: git/docs parity, spec verifier (`--strict-new-ac`), spec-diff (`--strict`), audit gate-check, AC coverage, ruff lint/format, compileall, 193 tests, Playwright 24/24, Webtap 10/10, secret-pattern scan, README structure/link validation, clean wheel build/install with automatic-startup runtime docs, and process/port cleanup. All passed; working tree clean after the sweep documentation commit.

## skills.sh / Agent Skills compatibility check (2027-01-01)

- `SKILL.md` frontmatter validates with `name: jjjardev-stack`, description, `license: MIT`, compatibility, and metadata; `SKILL.md` remains under 500 lines with `skill_reference/` progressive-disclosure docs.
- `npx skills@1.13.1 add <local-clean-clone> --list` found `jjjardev-stack`; `--skill jjjardev-stack --copy -y -a opencode` installed cleanly under `.agents/skills/jjjardev-stack` from a clean clone (1.2 MB including source needed for bootstrap).
- A fresh subagent acting as a harness received the skill cast in a host project whose only skill source was the skills.sh-installed `.agents/skills/jjjardev-stack`. With no global `jds`, it followed Automatic startup, installed `jds 0.1.0` into `$HOME/.local/share/jjjardev-stack/venv` without modifying the skill folder, initialized the host workspace, passed `jds check`, stored a memory, and set/validated the handoff. No user terminal commands were needed.
- Public GitHub repo should be named `jjjardev-stack` to match the skill name; public skills.sh indexing/audit has not been exercised because the repository has not been pushed yet.

## GitHub publication (2027-01-01)

- Public repository: `https://github.com/jjjardev/jjjardev-stack` (branch `main`, description set, 13 topics including `local-first`, `ai-agents`, `agent-skills`, `skills-sh`, `memory`, `research`, `verification`).
- Release tag: `v0.1.0`; GitHub release: `https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.0` with assets `jjjardev_stack-0.1.0-py3-none-any.whl` and `SHA256SUMS`.
- GitHub-hosted CI passed on Python 3.11 and 3.12 for both `main` and tag push (runs `53098086829`, `53098095717`); annotation only: `actions/checkout@v4` and `actions/setup-python@v5` emit a Node.js 20 deprecation warning.
- Integrity chain: downloaded release wheel and `SHA256SUMS` from GitHub, `sha256sum -c` → OK, clean-venv install → `jds 0.1.0`, `jds init`/`jds check` PASS.
- Remote skills discovery verified: `npx skills@1.13.1 add jjjardev/jjjardev-stack --list` clones the public repo and finds `jjjardev-stack`.

## Friction fixes after outbound migration (2027-01-01)

Feedback from real use of the migrated outbound workspace surfaced four frictions; all fixes stay within the frozen rev 5 contract (handoff limits and CLI workspace resolution unchanged):

- **Handoff limits:** `jds handoff set` / `handoff validate` errors now report actual counts, e.g. `next_action is 168 characters; maximum is 160` and `handoff holds at most 5 memory entries (got 6)`. Docs/SKILL explain the 5-entry cap is deliberate for the resume-pack budget and overflow cards stay active, linked, and searchable. No external character-counting helper is needed.
- **Card/body drift:** `jds memory update` now warns on stderr when `--headline`/`--abstract` changes without `--body` (and when `--body` changes without card text); docs state bodies are not auto-regenerated and card changes should pass matching `--body`. The migrated active Vettedlance short-term card body was corrected to match its updated abstract.
- **Workspace resolution edge:** `SKILL.md` Automatic startup now resolves explicit path → `JDS_WORKSPACE` → cwd if it has `jds.toml` → existing `$HOME/jjjardev-workspace` → cwd, and never initializes directly in `$HOME` or `/`; it passes `--workspace` on every `jds` call. README documents the conventional workspace. Frozen CLI resolution order unchanged.
- **Dual sources of truth:** `jessie-career-driver/scripts/driver.sh status` now uses the absolute vault path (works from `$HOME` and any cwd) and prints a pointer note; outbound `AGENTS.md` and docs (`HANDOFF`, `WHATS-NEXT`, `INDEX`, `FULL-PICTURE`) carry a 2027-01-01 banner marking the jds workspace `~/jjjardev-workspace` as canonical live state and outbound docs as the narrative archive. A linked short-term memory card records the authority rule.
- **Verification:** `tests/test_friction_fixes.py` adds 6 regression tests (199 total). `ruff check`, `ruff format --check`, `compileall`, full pytest, spec verifier, spec-diff, final-report check, beta-report check all PASS; `driver.sh status` and `driver.sh check` PASS from `$HOME`; installed `jds` in `~/.local/share/jjjardev-stack/venv` and installed skill docs synced locally. Changes committed locally only; not pushed or released.

## v0.1.1 release (2027-01-01)

- Release commit `5239058`; tag `v0.1.1`; release https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.1; assets `jjjardev_stack-0.1.1-py3-none-any.whl` (149,613 bytes, sha256 `5d2345ded35ad4507f50ef898cd7da183d7183e362e9b4cdba6cadf3d4997bdd`) and `SHA256SUMS`.
- Validation: 199 tests, ruff check/format, compileall, spec verifier, spec-diff all PASS; clean-venv install + `jds init`/`jds check` PASS.
- Install chain: downloaded wheel and `SHA256SUMS` from GitHub, `sha256sum -c` OK, installed into `~/.local/share/jjjardev-stack/venv` → `jds 0.1.1`; global skill updated with `npx skills@1.13.1 update jjjardev-stack -g -y` → installed `SKILL.md` metadata `version: "0.1.1"`, matching repo; `~/jjjardev-workspace` docs copies refreshed; installed-CLI smoke PASS (handoff count errors, card/body drift warning); `jds --workspace ~/jjjardev-workspace check` and `handoff validate` PASS.
- CI: runs `53102351344` (`main`) and `53102355122` (tag `v0.1.1`) PASS on Python 3.11 and 3.12 using `actions/checkout@v7` and `actions/setup-python@v7`; the Node.js 20 deprecation warning is gone.

## v0.1.2 release (2027-01-01)

- Incorporated the memory-cadence docs edit left uncommitted by the other OpenCode/DeepSeek harness (memory `st_01MB82Y9MTR3ENZE2CVC0BTZJD`): `SKILL.md` section "Memory cadence (keep memory current as you go)", matched runtime `skill_doc.md`, runtime `agents_doc.md` non-negotiable "Update memory as you go, not only at session end", README protocol sentence, plus sync/guidance test in `tests/test_friction_fixes.py` (200 tests total).
- Release commit `41fc3e0`; tag `v0.1.2`; release https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.2; assets `jjjardev_stack-0.1.2-py3-none-any.whl` (150,246 bytes, sha256 `21a866bf823e7b6363eb43295f60bdb9eb824f0c8ef0831f4f98d8c954b257d8`) and `SHA256SUMS`.
- Validation: 200 tests, ruff check/format, compileall, spec verifier, spec-diff PASS; clean-venv install + `jds init`/`jds check` PASS; initialized workspace `AGENTS.md` includes the memory-cadence rule.
- Install chain: downloaded wheel + `SHA256SUMS` from GitHub, `sha256sum -c` OK, installed into `~/.local/share/jjjardev-stack/venv` → `jds 0.1.2`; global skill updated with `npx skills@1.13.1 update jjjardev-stack -g -y` → metadata `version: "0.1.2"`, `SKILL.md` matches repo; `~/jjjardev-workspace/{SKILL.md,AGENTS.md,skill_reference/}` synced; `jds --workspace ~/jjjardev-workspace check` PASS.
- CI: runs `53108479571` (`main`) and `53108483127` (tag `v0.1.2`) PASS on Python 3.11 and 3.12 with actions v7.

## v0.1.3 release — curation, freshness, pagination, token hygiene (2027-01-01)

- Incorporated the shared-memory feedback:
  - `jds memory list` now defaults to active cards only (same visibility as default search); `--all` includes retained promoted/archived/superseded/expired history; `jds memory show ID` exposes `promoted_to` for promoted twins.
  - `--limit N` / `--offset N` paginate `memory list` after filtering/sorting; invalid values exit 2.
  - `--stale-days N` filters active asserted cards whose `updated_at` is older than N days; `jds resume` writes a stderr warning when a handoff-referenced asserted card is older than 30 days (stdout/JSON unchanged).
  - Memory fields/bodies are redacted on add/update/supersede/consolidation for URL `?token=` values, `JDS_WEB_TOKEN=` assignments, bearer/authorization strings, and secret-named env values. Redacted the leaked live viewer token from workspace card `st_01MB82DMREP3R12EVRKK2G7F9N` (and confirmed a full workspace byte scan has no token remaining); the running viewer PID 114656 still uses that token until restarted.
  - `.gitignore` hardened with `outbound_data/`, `outbox/`, `backups/`, `*.db*`, `*.sqlite*`; `~/jjjardev-workspace/.gitignore` added deny-all (`*`, `!.gitignore`).
  - Docs updated: `cli.md`, `memory-model.md`, `security.md`, `handoff.md`, `SKILL.md`, runtime `agents_doc.md`, README; new `tests/test_curation_fixes.py` (203 tests total).
- Release commit `c38acba`; tag `v0.1.3`; release https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.3; assets `jjjardev_stack-0.1.3-py3-none-any.whl` (152,527 bytes, sha256 `58fd48e132403a930ee13f3198da3bb42258e9ad3cf6fcf62ccdc7d2defbd21d`) and `SHA256SUMS`.
- Validation: 203 tests, ruff check/format, compileall, spec verifier, spec-diff PASS; clean-venv install + `jds init`/`jds check` PASS.
- Install chain: downloaded wheel + `SHA256SUMS` from GitHub, `sha256sum -c` OK, installed → `jds 0.1.3`; global skill updated → metadata `version: "0.1.3"`, `SKILL.md` matches repo; `~/jjjardev-workspace/{SKILL.md,AGENTS.md,skill_reference/}` synced; `jds check` PASS; live workspace default list shows 8 active short_term cards instead of 32, `--all` shows 24 promoted + 8 active.
- CI: runs `53117464785` (`main`) and `53117468470` (tag `v0.1.3`) PASS on Python 3.11/3.12 with actions v7.

## v0.1.4 release — Tier-0 curation, concurrency, identity, and spec revision 6 (2027-01-01)

- Contract amendment: frozen spec revision 6 (SHA-256 `ecb9ae037bf9088b976d030a639eeb0ecc735fb5af4fca75d86665f31e4b013e`), decisions D75–D80 (80 total, 0 OPEN), 152 acceptance criteria; `verify-spec-outputs.sh --strict-new-ac` PASS, `spec-diff.py --strict` PASS, `gate-check.py` PASS, `ac-runner.py coverage` 152/152.
- Delivered Tier-0 items from both shared-memory improvement briefs:
  - Workspace write lock (`src/jjjardev_stack/lock.py`, `.jds.lock`, default 5 s wait, `JDS_LOCK_TIMEOUT`, exit 1 retry text) wrapping mutating CLI commands; concurrent memory and artifact-version subprocess tests.
  - `jds handoff set --expect UPDATED_AT` CAS; handoff `updated_at` now microsecond-precision; stale CAS rejects with exit 1 and leaves `HANDOFF.json` unchanged.
  - `jds memory confirm ID` refresh verb for active `short_term`/`personal_memory` long_term with audit record; rejects unsupported/inactive/missing cards.
  - `JDS_AGENT`/`JDS_SESSION` audit identity fields and `jds log` filters `--since`, `--actor`, `--action`, `--status`, `--harness`.
  - Extras CI job installing `.[dev,dense,documents]`, pre-fetching `BAAI/bge-small-en-v1.5`, and running real PDF/DOCX extraction + quote verification and dense embedding tests; verified locally in a temp venv with `pypdf`, `python-docx`, `fastembed` (`3 passed`) and on GitHub CI.
  - `CHANGELOG.md`, full repo/runtime docs byte-sync guard test, next-state theme toggle `aria-label`, and `skill_reference/multi-harness.md` + docs.
- Release commit `2bcb49c`; tag `v0.1.4`; release https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.4; assets `jjjardev_stack-0.1.4-py3-none-any.whl` (157,896 bytes, sha256 `4c33a2fa55140f60ee9cca1294bdf6b26ebb5c27a843216787af8066dc23616d`) and `SHA256SUMS`.
- Verification: 214 tests collected (extras tests skip in the core matrix and run in the extras job), ruff check/format, compileall clean; clean-venv install of the wheel PASS (`jds 0.1.4`, init/check).
- Install chain: downloaded wheel + `SHA256SUMS`, `sha256sum -c` OK, installed → `jds 0.1.4`; global skill updated → metadata `version: "0.1.4"`, `SKILL.md` matches repo; workspace `SKILL.md`/`AGENTS.md`/`skill_reference/` synced; `jds check` PASS; handoff valid.
- CI: runs `53120336463` (`main`) and `53120340430` (tag `v0.1.4`) PASS with jobs `test (3.11)`, `test (3.12)`, and `extras`.
- Remaining from the improvement briefs (not in 0.1.4): Tier-1 crash-intent staging (S2-05/C1-3), plugin wiring (S2-06/C2-09), schema migrations; retrieval benchmark; quality-gate tooling (coverage/type/property); scale probe; importers; module split; resume script; encrypted export; handoff lanes decision implementation; shared viewer token/status; secret scan in `jds check`; `jds status`; duplicate-claim advisory. Tracked in temporary memories `tmp_01MB8909SSG1NEAXTAWDSE4YPB` and `tmp_01MB890CTX8WC1VEDAXTJZ5781` (expire 2027-01-08).

## v0.1.5 release — low-risk usability, hygiene, and observability batch (2027-01-01)

- Contract amendment: frozen spec revision 7 (SHA-256 `b0da36d1e39916dc6b2c75924ea137e4ad2ebbd3e122ed87936787640a52850a`), decisions D81–D86 (86 total, 0 OPEN), 162 acceptance criteria; verify-spec-outputs/strict-new-ac, spec-diff/strict, gate-check, ac-runner coverage 162/162 PASS.
- Delivered the selected quick low-risk batch:
  - `jds resume` recent-activity warning on stderr when audit records from the last 5 minutes carry a harness/session identity different from current `JDS_AGENT`/`JDS_SESSION` (stdout/JSON unchanged).
  - `jds init --refresh-docs` refreshes only `SKILL.md`, `AGENTS.md`, `skill_reference/*.md` from installed package runtime docs without changing vault/config/handoff/artifacts; `jds check` warns on docs drift.
  - `jds check` non-fatal stderr warnings for unredacted token/secret patterns in non-raw memory cards and text artifact files; JSON/exit unchanged.
  - `jds status` read-only orientation summary (workspace, version, docs version/drift, handoff summary/error, stale handoff cards, recent audit activity, lock busy, viewer status); no audit write.
  - `jds claim add` duplicate advisory on `(raw_id, normalized quote)` returning existing claim with stderr warning; `--force` stores a duplicate.
  - `jds serve --status` with a mode-0600 runtime status file outside the workspace; `serve` writes/removes it; shared viewer token docs in `skill_reference/multi-harness.md`.
  - Scripted resume-contract regression test (`tests/test_low_risk_batch.py`): max 5-card pack <=6000 chars, active references, stale-reference guard.
- Files/tests: `src/jjjardev_stack/{docs,status}.py`, updates to `audit.py`, `lock.py`, `security.py`, `research.py`, `webapp.py`, `cli.py`; `tests/test_low_risk_batch.py`; 221 tests collected (extras skip in core matrix, extras job runs all).
- Release commit `e6cbd7e`; tag `v0.1.5`; release https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.5; assets `jjjardev_stack-0.1.5-py3-none-any.whl` (165,149 bytes, sha256 `eda1b4cbc2cf193946a063072ea8bd1d77cfb8d36d3abd8c9c3dfa49d0a68431`) and `SHA256SUMS`.
- Validation: ruff check/format, compileall, 221 tests, spec gates PASS; clean-venv install + init/check/status PASS.
- Install chain: downloaded wheel + `SHA256SUMS` verified, installed → `jds 0.1.5`; global skill updated → `version: "0.1.5"`, `SKILL.md` matches repo; workspace docs refreshed with `jds init --refresh-docs` (SKILL/AGENTS/cli/handoff/multi-harness/security updated) and `jds status` shows docs drift []; `jds check` clean; handoff valid.
- CI: runs `53121964836` (`main`) and `53121968213` (tag `v0.1.5`) PASS with `test (3.11)`, `test (3.12)`, and `extras` jobs.

## Honest open loops

1. Stage 3 human hands-on use is substituted by automated CLI/web smoke; a human still needs to use the system and confirm feel.
2. Stage 7 human acceptance signature is pending; the evidence bundle is complete for the automated portions.
3. Atomic multi-database crash-intent staging from spec 5.2 is deferred (S2-05 / C1-3): writes run in one SQLite transaction over attached vaults in WAL mode; a host crash mid-commit could split a multi-vault write. `jds check` reports resulting inconsistency. Single-user local risk only.
4. Plugin interfaces for fetcher/parser/embedder/renderer are declared and discovery is warning-isolated, but only search and solver are wired end-to-end (S2-06 / C2-09); other plugin groups remain open for a follow-up increment.
5. Optional dense (`fastembed`) and document (`pypdf`, `python-docx`) extras are not installed in this environment; their branches are covered by unit monkeypatch tests and missing-extra behavior.
6. Writes do not pre-scan the full vault for pre-existing logical FTS/embedding content corruption on every operation; `jds check` detects it and reports exit 1. Structural SQLite errors still fail writes.
7. Public search providers may block automated clients or return unrelated results; results are relevance-filtered and failure is reported honestly as exit 1. Use explicit `--urls` or `--candidates` for deterministic research.
8. Stage 3/7 testing was delegated by the Oracle to fresh subagents and passed; v0.1.0 was published to GitHub after explicit Oracle approval, v0.1.1 followed explicit approval for the friction fixes, v0.1.2 shipped the memory-cadence docs update, and v0.1.3 followed explicit approval for curation/freshness/token-hygiene fixes.
9. Semantic quality (`what` a card says, not just length or recency) remains writer discipline: the system enforces visibility, pagination, and 30-day freshness surfacing (`--stale-days`, `memory confirm`, resume warning) but does not judge prose quality or completeness.
10. Improvement-brief items still open after v0.1.5: crash-intent staging, plugin wiring, schema migrations, retrieval benchmark, quality gates (coverage/type/property), 50k scale probe, verification-safe importers, module split, optional encrypted export, and handoff lanes implementation (one-handoff-per-workspace rule documented). Quick low-risk items are shipped in v0.1.5 (recent activity, docs refresh/drift, secret scan, `jds status`, duplicate-claim advisory, `serve --status`, resume-contract test).
