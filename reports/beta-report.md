# TAM Beta Experience Report

- Project: jjjardev-stack
- Lane: greenfield
- Risk tier: Full
- TAM version: 0.19.0
- Report date: 2027-01-01
- Harness/model: OpenCode / DeepSeek V4.1 Flash
- Release/tag: v0.1.5 — https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.5 (v0.1.4 at https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.4; v0.1.3 at https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.3; v0.1.2 at https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.2; v0.1.1 at https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.1; initial v0.1.0 at https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.0)
- Contract SHA-256: d1a8556fcaccbf74e914df0958dccfc6e3ba1d5d52afba367fba0e6c517c4c96

## Run summary
Built jjjardev-stack: a local-first Python system with five SQLite memory vaults, typed graph retrieval, verified research claims, pointer-only handoff, and a token-gated artifact viewer. Ran Stage 0/1 to a frozen rev 5 contract (74 decisions, 139 ACs), Stage 2 through five parallel subagent lanes with partition preflight, Stage 3 only as automated CLI/browser smoke, Stage 4 Full-tier audit and fix round, Stage 5 two-lens design swarm plus polish, Stage 6 wheel/README/CI packaging, and Stage 6b/7 automated acceptance evidence. Stage 8 fix loops completed, Stage 9 published the public GitHub repository and v0.1.0 release with wheel and SHA256SUMS after explicit Oracle approval, and hosted CI passed on Python 3.11/3.12.

## What worked
- Frozen contract + cold review: four review passes caught 2 blockers and 14 majors including JSON/body conflicts and `personal_memory` lifecycle contradiction; traceability and spec-diff gates stayed green (`spec/review-findings.md`).
- Parallel build: five proposer subagents with disjoint write scopes; scope-check preflight and merge checks passed; lane A/B/C/D/E tests merged cleanly (`PARTITION.md`, `PARTITION.json`).
- Independent audit: Full-tier four-lens audit produced 70 findings; 66 were fixed in code/tests/packaging, 4 were recorded as explicit deferred open loops (`spec/audit-findings.json`).
- Evidence after fixes: 193 pytest tests, 24/24 repo Playwright browser checks, 54/54 independent artifacts/viewer acceptance checks, 10/10 webtap flow (`spec/flows/gallery_audit.json`), fresh-subagent resume acceptance across three clean-clone rounds, chat-first README harness setup PASS with zero user terminal commands, perf p95 374.6 ms search / 42.9 ms gallery and 0.46 s check.
- Packaging: wheel build and clean-venv install worked; `jds init` on the installed wheel copied runtime docs and removed the runtime AGENTS/TAM path conflict.

## Friction and failures
- Stage 2 shared-interface bugs: `ids.valid_id` rejected 29/31-character IDs; a subagent worked around it and flagged it for the integrator. Fixed before merge.
- Stage 4 audit: initial implementation had SSRF rebinding/proxy gaps, CGNAT metadata address bypass, artifact path traversal via manifests, unsafe `.env`/symlink artifact export, uninitialized-workspace auto-creation, stale embeddings, and weak integrity checks. All accepted and fixed; regression coverage added in `tests/test_audit_fixes.py` and related tests.
- Stage 4 deferred: atomic multi-database crash-intent staging from spec 5.2 is absent (single SQLite transaction across WAL vaults); fetcher/parser/embedder/renderer plugin wiring is incomplete beyond search/solver. Both are recorded in `TEST_NOTES.md` and `HANDOFF.md`.
- Stage 3/7 honesty: the Oracle delegated hands-on testing to fresh subagents; the delegated walks passed with zero user terminal commands, while no separate human hands-on session was performed.
- Three clean-clone fresh-user acceptance rounds exposed human-output, candidates-file, Bing redirect/relevance, experiment input, export/restore, config handling, claim output, Markdown, HTTP-method, skip-link, zsh portability, and narrow-viewer issues; all were fixed with regression tests and Playwright/webtap re-verification (`34c18ca`, `e09208f`, `c039c1a`).
- Stage 9 was published after explicit Oracle approval: public repo `jjjardev/jjjardev-stack`, tag `v0.1.0`, release assets uploaded, and hosted CI passed on Python 3.11 and 3.12.
- Post-release friction fixes shipped as `v0.1.1` after explicit Oracle approval: handoff validation errors now report actual counts, `memory update` warns on card/body drift, the skill resolves an existing `~/jjjardev-workspace` at cold start, and CI actions moved to v7; CI passed and the wheel and global skill were installed and verified locally.
- Shared-memory follow-up shipped as `v0.1.2`: incorporated the other harness's memory-cadence guidance in `SKILL.md`, runtime docs, and workspace `AGENTS.md`, synced the installed package and global skill, and verified the wheel and CI.
- Curation/freshness/token-hygiene follow-up shipped as `v0.1.3`: `memory list` defaults to active cards with `--all`/`--limit`/`--offset`/`--stale-days`, `resume` warns on >30-day asserted handoff cards, memory writes redact viewer tokens/secrets, and `.gitignore` covers database/backup/outbox state; the leaked live viewer token was redacted from the workspace card and workspace/global docs were synced.
- Tier-0 improvement-brief items shipped as `v0.1.4` under frozen spec revision 6 (decisions D75–D80, 152 acceptance criteria): workspace write lock, handoff `--expect` CAS, `memory confirm`, `JDS_AGENT`/`JDS_SESSION` audit identity + log filters, extras CI, CHANGELOG, docs-sync guard, next-state theme label, multi-harness docs. Tiers 1–3 remain tracked open loops.
- Low-risk batch shipped as `v0.1.5` under frozen spec revision 7 (decisions D81–D86, 162 acceptance criteria): recent-activity warning on resume, `init --refresh-docs` + docs-drift warnings, secret-pattern scan in check, `jds status`, duplicate-claim advisory with `--force`, `serve --status` runtime status file, resume-contract regression test. 221 tests and CI including extras passed.

## Metering
- phase 0-1: wall_clock_s=not metered, tokens=not metered, requests=not metered
- phase 2: wall_clock_s=not metered, tokens=not metered, requests=not metered
- phase 3: wall_clock_s=not metered, tokens=not metered, requests=not metered
- phase 4: wall_clock_s=not metered, tokens=not metered, requests=not metered
- phase 5: wall_clock_s=not metered, tokens=not metered, requests=not metered
- phase 6: wall_clock_s=not metered, tokens=not metered, requests=not metered
- phase 7-8: wall_clock_s=not metered, tokens=not metered, requests=not metered
- phase 9: wall_clock_s=not metered, tokens=not metered, requests=not metered

## Suggestions
- should-fix: TAM spec/template should require an implementable atomicity mechanism (or explicit single-file-vault exception) before freeze; our spec 5.2 commit-intent wording was not matched by the first implementation and was caught only in Stage 4.
- should-fix: add a fixed plugin ABI checklist to the spec template so "plugin interfaces" cannot pass review as names only; four plugin groups remained unwired until audit.
- nice: remind Scribes to include a security-test fixture plan (SSRF and artifact traversal) in Stage 0/1 so Stage 2 includes them before the audit swarm.
- nice: require `jds init` runtime docs to be packaged through `importlib.resources` from the first implementation; our initial repo-root copy worked in-tree but failed in an installed wheel.

## Open loops
- Stage 3/7 testing was delegated by the Oracle to fresh subagents and passed; v0.1.0 was published after explicit Oracle approval.
- Atomic multi-vault crash-intent staging (S2-05/C1-3) deferred.
- Fetcher/parser/embedder/renderer plugin wiring (S2-06/C2-09) deferred.
- Optional dense/documents extras were not installed; dense/document branches are unit-tested or missing-extra tested only.
- Normal writes do not pre-scan the full vault for pre-existing logical FTS/embedding content corruption; `jds check` reports it.
- Public search providers may block automated clients or return unrelated results; `discover` relevance-filters and exits 1 honestly when no relevant candidate is available.
- CI action versions were upgraded in v0.1.1 to `actions/checkout@v7` and `actions/setup-python@v7`; no Node.js deprecation warning remains.

## Evidence
- `spec/spec.md`, `spec/decisions.md`, `spec/open-questions.md`, `spec/review-findings.md`
- `spec/audit-findings.json`, `spec/acceptance-flows.json`, `spec/flows/gallery_audit.json`
- `tests/` (221 tests), `TEST_NOTES.md`, `HANDOFF.md`, `CHANGELOG.md`
- `evidence/stage7/browser-receipt.json`, `evidence/stage7/perf-receipt.json`, `evidence/stage7/fresh-subagent-resume.txt`, `evidence/stage7/webtap/`
- `reports/final-report.md`
- Release v0.1.5: `https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.5` (tag `v0.1.5`, commit `e6cbd7e`; spec rev 7 D81–D86, 162 ACs; CI runs `53121964836`, `53121968213`; wheel `jjjardev_stack-0.1.5-py3-none-any.whl` sha256 `eda1b4cbc2cf193946a063072ea8bd1d77cfb8d36d3abd8c9c3dfa49d0a68431`; downloaded wheel verified against `SHA256SUMS` and installed → `jds 0.1.5`; global skill updated to `0.1.5`; workspace docs refreshed; extras job PASS)
- Release v0.1.4: `https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.4` (tag `v0.1.4`, commit `2bcb49c`; spec rev 6 D75–D80, 152 ACs; CI runs `53120336463`, `53120340430`; wheel `jjjardev_stack-0.1.4-py3-none-any.whl` sha256 `4c33a2fa55140f60ee9cca1294bdf6b26ebb5c27a843216787af8066dc23616d`; downloaded wheel verified against `SHA256SUMS` and installed → `jds 0.1.4`; global skill updated to `0.1.4`; workspace docs synced; extras job PASS with real PDF/DOCX/dense tests)
- Release v0.1.3: `https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.3` (tag `v0.1.3`, commit `c38acba`; CI runs `53117464785`, `53117468470`; wheel `jjjardev_stack-0.1.3-py3-none-any.whl` sha256 `58fd48e132403a930ee13f3198da3bb42258e9ad3cf6fcf62ccdc7d2defbd21d`; downloaded wheel verified against `SHA256SUMS` and installed → `jds 0.1.3`; global skill updated to `0.1.3`; workspace docs synced; default list 8 active short_term vs 32 with `--all`)
- Release v0.1.2: `https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.2` (tag `v0.1.2`, commit `41fc3e0`; CI runs `53108479571`, `53108483127`; wheel `jjjardev_stack-0.1.2-py3-none-any.whl` sha256 `21a866bf823e7b6363eb43295f60bdb9eb824f0c8ef0831f4f98d8c954b257d8`; downloaded wheel verified against `SHA256SUMS` and installed → `jds 0.1.2`; global skill updated to `0.1.2`; workspace docs synced)
- Release v0.1.1: `https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.1` (tag `v0.1.1`, commit `5239058`; CI runs `53102351344`, `53102355122`; wheel `jjjardev_stack-0.1.1-py3-none-any.whl` sha256 `5d2345ded35ad4507f50ef898cd7da183d7183e362e9b4cdba6cadf3d4997bdd`; downloaded wheel verified against `SHA256SUMS` and installed → `jds 0.1.1`; global skill updated to `0.1.1`)
- Release v0.1.0: `https://github.com/jjjardev/jjjardev-stack/releases/tag/v0.1.0` (tag `v0.1.0`, commit `4369912`; CI runs `53098086829`, `53098095717`; downloaded wheel verified against `SHA256SUMS` and clean-venv init/check PASS)
