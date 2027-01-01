# Cold Spec Review — Findings and Dispositions

Project: jjjardev-stack
Review pass: 1 (cold first pass)
Reviewer: fresh read-only subagent session `ses_d30bbfc76ffekNvvkF0c1if6la`
Date: 2027-01-01
Contract reviewed: `spec/spec.md` DRAFT revision 1 (D1–D52, 116 ACs)
Machine pre-review at pass 1: `verify-spec-outputs.sh spec --strict-new-ac` PASS; `spec-diff.py spec --strict` PASS
Result: 2 blockers, 10 majors, 3 minors, 0 nits — all accepted and revised

Disposition status: all findings addressed in revision 2 (D53–D69); disposition verification by the same reviewer session is pending.

| id | severity | where | finding | resolution | decision |
|---|---|---|---|---|---|
| F1 | blocker | AC-3, 3.1.4, 3.1.6 vs 3.7.5, AC-81 | `--json` required one JSON document on stdout while `artifact open` wrote raw bytes; `serve` was also unbounded | `artifact open --json` emits a JSON envelope (`path`, `version`, `bytes`, `encoding`, `content`); raw bytes only without `--json`; `serve --json` emits one startup JSON object | D54 |
| F2 | blocker | AC-107, 3.1.9 vs 2.6, 3.2.10 | Retained inactive edge versions point to deleted memories and made `jds check` permanently fail after valid delete or relink | Integrity checks validate active edges only; inactive edge history is explicitly exempt; deletion removes incident active edges | D55 |
| F3 | major | D38; 3.8.4–3.8.5; 5.5; AC-105 | D38 required the audit log surfaced in the UI, but the web UI had no audit view or route | Added authenticated read-only `/audit` route, page behavior, navigation link, and AC-117 | D56 |
| F4 | major | 3.8.2; 2.10; D52 | D52 promised a 0600 secret-file token source but the spec defined only env or generated tokens | Defined precedence env → `JDS_WEB_TOKEN_FILE` (regular 0600 file, ≥16 chars) → generated; invalid source exits 2; added AC-118 and AC-119 | D57 |
| F5 | major | PT-2; AC-73; AC-74; 3.6.6; D37 | Resume token cap applied only to cards while opened bodies were unbounded, narrowing D37 without a decision | Clarified D37: 1,500-token cap covers handoff plus cards; `--open N` accepts 0–3 bodies outside that budget and N>3 exits 2; added AC-120 | D58 |
| F6 | major | 5.5 `/file`; 3.8.5–3.8.6; AC-93; D40 | Direct navigation to the file route could execute HTML/SVG in the viewer origin with the auth cookie | `/file` always sends `Content-Disposition: attachment`, `nosniff`, and sandboxing CSP for active types; inline rendering only under `/preview` in the sandboxed iframe; added AC-129 | D59 |
| F7 | major | 3.3.4; AC-26; 2.3; D47 | Never-accessed short-term records had `last_accessed_at = NULL` and never met the 30-day archive rule | Archive age uses most recent access time, or creation time when never accessed; AC-26 now tests a never-accessed 31-day-old record | D60 |
| F8 | major | 2.3; 2.4; 3.5.8–3.5.9; AC-57; AC-62; error matrix | Duplicate `audit_status` and `verification` states could diverge; failed versus unverified was ambiguous | Removed duplicate field; canonical `verification` states with deterministic transition rule; missing raw ID is exit 1 with no record; added AC-121 and AC-122 | D61 |
| F9 | major | 2.3; 5.3; 3.3.3; 3.3.9; 3.4.9 | Creation defaults and inheritance for importance, confidence, verification, tags, project, and status were undefined | Added section 2.11 defaults and inheritance table, normative rule 3.2.12, and AC-131 and AC-132 | D62 |
| F10 | major | PT-1; PT-2; AC-48; AC-74 | Benchmark corpus, query set, warm definition, and worst-case resume fixture were undefined; unbounded card metadata could exceed the resume budget | Capped card metadata, removed `source_urls` from cards, reduced handoff to 5 entries, named deterministic perf/resume fixtures and measurement method, added AC-48/AC-74 updates | D63, D64 |
| F11 | major | 5.3; 3.7.4–3.7.8; AC-82; AC-84 | Artifact versions could not be selected from CLI; experiment manifest fields lacked a completable create/run model | Added `--version N` (default latest) to show/open/run, `--output PATH`, static manifest fields plus run references, and AC-123 and AC-124 | D65 |
| F12 | major | 5.3; 3.5.6; 4; AC-51, AC-52, AC-55, AC-65 | Reports were referenced as durable artifacts with no path, schema, or retention rule | Added section 2.12 report schema, `state/reports/rep_<ulid>.json` persistence, retention, and AC-125 | D66 |
| F13 | minor | 5.5; 3.8.7–3.8.8; DC-5 | Local CSS/JS assets required a route that contradicted the catch-all 404 | Added authenticated traversal-safe `GET /static/<path>` and AC-128 | D67 |
| F14 | minor | 5.3 `unlink`; 2.6; 3.4.2 | `jds unlink` had no semantics or acceptance criterion | Defined deactivation semantics, unknown/inactive exit 1, exclusion from links and link_count, audit record, relink versioning, and AC-126 and AC-127 | D68 |
| F15 | minor | PT-4; PT-5; 3.8.8; DC-10; 3.8.2; G-7 | Several accessibility, performance, and token-floor obligations had no decision basis; WCAG was overbroad for sandboxed previews | Added D69 accepting the defaults, scoped WCAG to viewer chrome and built-in rendered views, and cited D69 in the affected sections and criteria | D69 |

## Machine re-check after revision 2

- `verify-spec-outputs.sh spec --strict-new-ac` → PASS (69 decisions, 0 OPEN, 272 normative statements traced, 133 ACs, 0 compound-AC errors; one expected delegated-entries warning)
- `spec-diff.py spec --strict` → PASS (0 failures, 0 warnings)
- Spec bytes: changed from 62,203 to 73,317.

## Pass 2 — disposition verification and new findings

Same reviewer session re-read revision 2.

Prior findings disposition: F1–F15 all `addressed` (15 addressed, 0 partial, 0 not).

New findings: 0 blockers, 3 majors, 0 minors.

| id | severity | where | finding | resolution | decision |
|---|---|---|---|---|---|
| N1 | major | 2.11, 3.2.12, 3.3.9, AC-132 vs 5.3 | Supersession promised field overrides but the required CLI exposed no flags, and verification override semantics were unclear | Added `--tag`, `--project`, `--importance`, `--confidence` to `jds memory supersede`; a supplied `--tag` replaces the inherited tag set; other supplied fields override; verification is never CLI-overridable and is derived from evidence for `research_fact`; added AC-134 | D70 |
| N2 | major | 2.11, D62, 2.3, 2.7, 3.5.7 | No creation defaults existed for raw snapshots or distilled claims, and artifact verification mapping was incomplete for non-verified source mixes | Added raw and distilled rows to 2.11; raw defaults are importance 0.5, confidence 0.5, verification `not_applicable`; distilled defaults are importance 0.5, confidence 0.5, verification `verified` or `unverified` per checks; specified artifact verification mapping for verified, partial, not_applicable, and unverified mixes; added rule 3.2.13 and AC-135 | D71 |
| N3 | major | 3.1.10, 2.1, 3.5.15, D66 | Persisted reports were missing from the workspace layout and from export/restore contents | Added `state/reports/rep_<ulid>.json` to 2.1; export now includes persisted reports; restore restores them with hash verification; added AC-136 and AC-137 | D72 |

## Machine re-check after revision 3

- `verify-spec-outputs.sh spec --strict-new-ac` → PASS (72 decisions, 0 OPEN, 277 normative statements traced, 137 ACs, 0 compound-AC errors; one expected delegated-entries warning)
- `spec-diff.py spec --strict` → PASS (0 failures, 0 warnings)
- Spec bytes: 75,161
- Disposition of N1–N3 by the same reviewer session: pending (pass 3)

## Pass 3 — disposition verification and new finding

Same reviewer session re-read revision 3.

Prior findings disposition: N1–N3 all `addressed` (3 addressed, 0 partial, 0 not).

New findings: 0 blockers, 1 major (N4), 0 minors.

| id | severity | where | finding | resolution | decision |
|---|---|---|---|---|---|
| N4 | major | 3.3.8 vs 3.3.9, 2.11, D70 | 3.3.8 allowed `personal_memory` only from consolidation while 3.3.9 and the supersede table allowed superseding it | Amended 3.3.8 to allow creation by consolidation or supersession of an existing `personal_memory`; successor keeps `asserted` verification, cannot serve as research evidence, and rejects `--from-claim` with exit 2; added AC-138 and AC-139 | D73 |

## Machine re-check after revision 4

- `verify-spec-outputs.sh spec --strict-new-ac` → PASS (73 decisions, 0 OPEN, 279 normative statements traced, 139 ACs, 0 compound-AC errors; one expected delegated-entries warning)
- `spec-diff.py spec --strict` → PASS (0 failures, 0 warnings)
- Spec bytes: 75,600
## Oracle extension for pass 4

Review-pass count: 3 completed. TAM requires a recorded Oracle extension reason for any fourth pass.

- Oracle direction: “adress the one problem: addressed” (user message, 2027-01-01).
- Extension record: pass 4 is authorized as a focused fourth pass limited to disposition of N4 (the one remaining problem) after the D73 / revision 4 fix; no new broad hunt unless the N4 fix itself introduces a blocker.
- Status: pass 4 complete in the same reviewer session; `N4 addressed`, `new_blockers=0`. Cold-review loop closed. No `NOTE:` lines were raised.
