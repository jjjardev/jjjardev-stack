# Round 1 — forced-choice questions

Project: jjjardev-stack
Date: 2027-01-01
Status: awaiting Oracle answers
Context completeness before Round 1: 0%

## Concern areas for this session

| Area | Weight | Applicable |
|---|---:|---|
| Data model | 1.4 | yes |
| Privacy | 1.3 | yes |
| Security | 1.3 | yes |
| Error and failure behavior | 1.3 | yes |
| Usage | 1.2 | yes |
| Platform | 1.0 | yes |
| File behavior | 1.0 | yes |
| UI | 0.9 | yes |
| Performance and observability | 0.8 | yes |
| Distribution, licensing, and future-proofing | 0.7 | yes |

## Scope and write authority

**Q1.** What belongs in v1?
- (a) Full replacement — core plus outbound and career workflows as domain modules, with old tools retired afterward
- (b) Unified core first — research, memory, artifacts, handoff, and local UI; outbound/career stay separate until deliberately ported **[expert default]**
- (c) Research and memory only — artifacts and presentation stay in existing tools
- (d) Generic platform only — no existing workflow implemented in v1

**Q2.** Who may write memories?
- (a) The agent may write all five memory types automatically; verification/audit rules and human edits govern quality **[expert default]**
- (b) The agent may auto-write raw, temporary, and short-term only; distilled and long-term require human approval
- (c) Every memory write requires explicit human approval
- (d) Only the human writes memories; the agent proposes changes

## Memory model

**Q3.** Is memory global or project-scoped?
- (a) One global five-vault set with project/context tags; all work shares it **[expert default]**
- (b) A separate five-vault set per project/workspace under one memory root
- (c) Global long-term/raw plus project-scoped short-term/temporary/artifacts
- (d) One vault set per AI harness session

**Q4.** Where does the data live?
- (a) Single-user, local-only; explicit export/backup, no automatic sync **[expert default]**
- (b) Local-first with opt-in encrypted sync between the user's devices
- (c) Cloud-backed for access from anywhere
- (d) Shared multi-user with accounts and permissions

**Q5.** What distinguishes temporary from short-term memory?
- (a) Temporary is task-local scratch with TTL and no authority; short-term is cross-session active memory that decays and can be promoted **[expert default]**
- (b) Temporary is only a cache/duplicate of other memories; short-term is all ephemeral memory
- (c) Both are the same store; the labels describe use, not lifetime
- (d) Temporary lasts one day, short-term one week, then both auto-delete

**Q6.** How does a memory move from short-term to long-term?
- (a) An explicit consolidation pass promotes on salience, repetition/retrieval, or verification; unpromoted short-term decays **[expert default]**
- (b) Every short-term memory is promoted to long-term automatically after a fixed period
- (c) Only the human can promote, by command
- (d) There is no promotion; each write targets one type directly

**Q7.** What happens to a long-term memory when its fact changes or conflicts?
- (a) Reconsolidation by supersession: a new version is linked as `supersedes`/`superseded_by`, the old one is retained, current is preferred, contradictions are explicit **[expert default]**
- (b) In-place overwrite of the outdated memory
- (c) Keep conflicting versions equal until a human resolves them, hide both from default retrieval
- (d) Delete the old version immediately on change

**Q8.** How are connections between memories represented?
- (a) Typed, weighted, versioned edges in a shared graph layer keyed by memory ID, plus vectors for implicit association **[expert default]**
- (b) Vector similarity only; links are annotations that are not traversed
- (c) Folder/tag tree only
- (d) Edges stored only inside each vault, never across vaults

**Q9.** Does retrieval use graph activation in v1?
- (a) Yes — hybrid FTS+vector recall, then bounded activation over links seeded by query and active context, re-ranked by similarity, edge weight, recency, confidence, and importance **[expert default]**
- (b) Yes, but only as an optional flag in v1; default retrieval stays FTS+vector
- (c) No — links are informational only; retrieval is FTS+vector
- (d) Yes — unbounded spreading activation until convergence

**Q10.** How is raw source material stored?
- (a) Content-addressed immutable snapshots; identical content is stored once; each capture keeps URL/time/version metadata and links to a snapshot **[expert default]**
- (b) One mutable record per URL, overwritten on every re-fetch
- (c) Keep parsed text only; discard the original payload
- (d) Store the full payload on every fetch with no dedup

**Q11.** What is the unit of distilled memory?
- (a) Atomic claim-level memories with verbatim quote and anchor to raw, optionally grouped into document/entity summaries **[expert default]**
- (b) One summary memory per source document only
- (c) Entity cards only, no claims
- (d) Free-form notes written by the agent without quote anchors

**Q12.** What does decay do to long-term memory?
- (a) Decay changes retrieval ranking only; long-term memories persist until explicit deletion or supersede/archive **[expert default]**
- (b) Unused long-term memories auto-archive or delete after a threshold
- (c) No decay or ranking adjustment at all
- (d) Everything in long-term is permanent and undeletable

**Q13.** How dense must a memory card be?
- (a) Headline ≤12 words + ≤40-word abstract + structured metadata; full body loaded on demand **[expert default]**
- (b) Headline ≤20 words, no abstract; full body on demand
- (c) Headline only; full body on demand
- (d) No fixed limits; the agent decides per memory

## Handoff and file behavior

**Q14.** Where does the handoff live?
- (a) Root JSON pointer record containing task label, ordered memory IDs with reasons, and optional next action/gate; no prose state **[expert default]**
- (b) Reserved memory record inside the short-term vault, discovered through the CLI
- (c) Both JSON pointer and reserved memory, generated from the same data

## Research and verification

**Q15.** What is the discovery chain?
- (a) Harness-supplied search adapter first; then the stack's own pluggable web-search providers; fetch chosen URLs; solver only for challenge pages **[expert default]**
- (b) Stack search providers always primary; harness search ignored
- (c) Harness search only; the stack never discovers URLs itself
- (d) Solver first for all discovery, then direct search

**Q16.** How strict is verification before a claim enters long-term memory?
- (a) Strict: verbatim quote + resolvable URL + stored raw snapshot + passing audit; otherwise the memory stays distilled/unverified **[expert default]**
- (b) Medium: URL + semantic support; quotes optional
- (c) The agent's confidence is sufficient for long-term
- (d) Human approval alone can promote unverified claims to long-term

**Q17.** What happens when a solver such as FlareSolverr fails or is unavailable?
- (a) Degrade honestly: record the blocked URL, reason, and status; continue other work; allow later retry with any solver adapter **[expert default]**
- (b) Retry with backoff indefinitely until the solver succeeds
- (c) Save the search-result snippet as a fallback source
- (d) Stop the whole research run as failed

**Q18.** When an ingest or distill operation fails halfway, what must be true?
- (a) Atomic per memory unit: no distilled or long-term record is visible until its transaction and audit commit; raw snapshots may persist for retry **[expert default]**
- (b) Best effort: partial records are saved with a degraded status
- (c) Roll back the entire batch on any failure
- (d) Raw data is never saved unless verification succeeds

## Artifacts and presentation

**Q19.** How are artifacts linked to memories?
- (a) The artifact manifest records source memory IDs, renderer, version, files, and verification status; artifact bodies are never auto-stored as memory **[expert default]**
- (b) The artifact body is also stored as a long-term memory
- (c) Free-form references only; no manifest links
- (d) Artifacts are stored inside their source raw memory

**Q20.** What artifact types ship built in for v1?
- (a) MD, TXT, HTML, JSON, CSV, SVG, and a reproducible experiment bundle; everything else through a renderer plugin or generic file viewer **[expert default]**
- (b) Only MD, TXT, and HTML
- (c) Every format the user names must ship built in
- (d) Plugins only; no built-in renderers

**Q21.** What is the artifact presentation surface in v1?
- (a) On-demand, token-gated local web app: gallery, search/filter, rendered detail, evidence/source sidebar, version/run history, responsive layout, themes **[expert default]**
- (b) Static HTML export only
- (c) Terminal/TUI only
- (d) Always-running LAN service with phone-first access

**Q22.** What is an experiment artifact?
- (a) A reproducible bundle: entry command, code, inputs, environment lock/snapshot, outputs, logs, status, timing, and checksums; no notebook requirement **[expert default]**
- (b) Notebook (`.ipynb`) outputs only
- (c) Loose output files with no manifest
- (d) Experiment record only; reproducibility is left to the agent

**Q23.** Who updates the handoff, and what happens if it breaks?
- (a) The agent updates it after every state-changing operation; stale or deleted memory IDs fail validation and block use of the handoff **[expert default]**
- (b) The agent updates it at session end only
- (c) The human updates it manually
- (d) Any ID is allowed; broken references are warnings only

## Performance, observability, platform, security

**Q24.** Which measurable target is required in v1?
- (a) Warm memory search p95 <500 ms at 10k memories; fresh-model resume pack ≤1,500 tokens and ≤3 memory bodies before acting **[expert default]**
- (b) p95 <2 s; resume pack ≤4,000 tokens and ≤10 bodies
- (c) No fixed target; measure later
- (d) p95 <100 ms; resume pack ≤500 tokens and ≤1 body

**Q25.** What observability is required?
- (a) Append-only audit log for memory/artifact operations: actor, timestamp, IDs, sources, status, errors; inspectable via CLI and surfaced in the UI **[expert default]**
- (b) Errors only
- (c) Database state only, no separate log
- (d) Full prompt/response transcripts of all agent runs

**Q26.** What is the runtime and dependency policy?
- (a) Python 3.11+; stdlib-only core (SQLite FTS5, graph, CLI, local web) with optional pinned extras for embeddings, PDF/OCR, and solver adapters that degrade cleanly when absent **[expert default]**
- (b) Full dependency install required; use best-in-class libraries for every feature
- (c) Single-file script per tool, no package structure
- (d) Node/TypeScript core with Python workers

**Q27.** How is the local web viewer exposed?
- (a) Bind 127.0.0.1 by default; LAN only via explicit flag; token auth always; artifact HTML/JS runs sandboxed and cannot execute in the viewer origin **[expert default]**
- (b) Bind 0.0.0.0 by default for easy phone access
- (c) Localhost needs no authentication
- (d) Artifacts render in the same origin with full JavaScript by default

## Reuse, TAM integration, migration

**Q28.** How much existing code is reused?
- (a) New unified codebase; selectively port proven functions/modules from HoardCore, DenseVault, smolvault, and outbound-agent behind clean interfaces; no wholesale fork **[expert default]**
- (b) Fork HoardCore as the base and merge the other tools into it
- (c) Fork DenseVault as the base for all vaults
- (d) Rewrite everything from scratch; use the references only conceptually

**Q29.** What is the TAM integration surface?
- (a) TAM compatibility through the stack's own interfaces — SKILL.md/AGENTS.md, handoff pointers, evidence/artifacts, and CLI; TAM files stay untouched; a hash check proves it **[expert default]**
- (b) Vendor TAM inside the stack and patch its scripts where needed
- (c) TAM is only a one-time development method; no runtime integration
- (d) Create a TAM plugin that requires adding files to the TAM skill folder

**Q30.** What happens to existing data in v1?
- (a) v1 starts with empty vaults; importers for existing HoardCore/outbound/Markdown material are designed but built only when explicitly requested **[expert default]**
- (b) v1 must import all existing HoardCore vaults, outbound vault, and docs before release
- (c) v1 migrates only the existing HoardCore vaults
- (d) No import path ever; old data stays frozen separately
