# Handoff and resume

This file summarizes section 2.8, 3.6, and the handoff rows of section 4 of the frozen specification. `HANDOFF.json` is a pointer record only: it carries no narrative state and no memory bodies.

## Exact schema

`HANDOFF.json` lives at the workspace root:

```json
{
  "schema_version": 1,
  "task": "Short task label, one line, at most 80 characters",
  "memories": [
    {"id": "lt_01JQ8Z3K5N0A2B3C4D5E6F7G8M", "why": "Short reason, one line, at most 120 characters"}
  ],
  "next_action": "Optional short next action, at most 160 characters",
  "gate": "Optional short gate label, at most 160 characters",
  "updated_at": "2027-01-01T00:00:00Z"
}
```

| Field | Required | Constraint |
|---|---|---|
| `schema_version` | yes | Integer `1` |
| `task` | yes | Single-line string, at most 80 characters |
| `memories` | yes | Array of at most 5 entries, order preserved; each entry has `id` and `why` |
| `memories[].id` | yes | Existing active memory ID |
| `memories[].why` | yes | Single-line string, at most 120 characters |
| `next_action` | no | Single-line string, at most 160 characters |
| `gate` | no | Single-line string, at most 160 characters |
| `updated_at` | yes | UTC ISO 8601 timestamp written by `jds` |

Rules (2.8, 3.6.1 to 3.6.6, D9, D27, D37, D63):

- `memories` has at most 5 entries and preserves order.
- Every value is a single-line string.
- Unknown fields are rejected by validation.
- `next_action` and `gate` are optional.
- The handoff references only active memory records. Missing, expired, superseded, archived, and promoted references are rejected.

## Commands

### `jds handoff set`

```text
jds handoff set --task TEXT [--memory ID:WHY]... [--next-action TEXT] [--gate TEXT]
```

- Writes `HANDOFF.json` with the supplied task, ordered memory references and reasons, optional next action, and optional gate.
- Each `--memory` value is `ID:WHY`; the flag is repeatable, up to five entries.
- `--expect UPDATED_AT` writes only if the current `HANDOFF.json` `updated_at` equals the supplied value; otherwise exit 1 with `handoff changed since you last read it` and no change. Re-run `jds resume` and retry with the fresh timestamp. In a shared workspace, one active task per workspace; use separate workspaces for concurrent projects (see `multi-harness.md`).
- Violations exit 2 and leave the previous `HANDOFF.json` intact: task over 80 characters, more than 5 memory entries, a reason over 120 characters, next action or gate over 160 characters, multi-line values, or an unknown/invalid field. Validation errors include the actual length/count and the limit (for example `next_action is 168 characters; maximum is 160` or `handoff holds at most 5 memory entries (got 6)`), so no external character-counting helper is needed.
- The five-entry cap is deliberate: the handoff is a pointer record sized to the resume-pack budget, not a full index. Keep additional active memories linked to one of the handoff memories and reachable through `jds search` or graph activation instead of extending the cap.
- References that are missing, expired, superseded, archived, or promoted exit 1.
- Writes atomically through the CLI; do not edit `HANDOFF.json` by hand.

### `jds handoff show`

Displays the current handoff record after schema and reference validation; add `--json` for the machine-readable document. A stale reference exits 1 and a schema violation exits 2, matching the other handoff reads.

### `jds handoff validate`

Exits 0 only for a schema-valid handoff whose referenced memories are all active.

| Condition | Exit code |
|---|---|
| Schema-valid and every referenced memory is active | 0 |
| A referenced memory is missing, expired, superseded, archived, or promoted | 1 |
| Schema violation (unknown field, missing required field, over-limit text, more than 5 entries, non-single-line value) | 2 |

### `jds resume [--open N]`

- Performs the same validation as `handoff validate`; on failure it exits 1 without printing cards.
- On success it prints the handoff plus memory cards only, never bodies.
- When a referenced card is `asserted` and its `updated_at` is older than 30 days, `resume` writes a freshness warning to stderr (JSON/stdout output is unchanged) suggesting `jds memory list --stale-days 30` for review.
- When an audit record from the last 5 minutes carries a harness/session identity different from the current `JDS_AGENT`/`JDS_SESSION`, `resume` writes a recent-activity warning to stderr (stdout/JSON unchanged).
- `--open N` accepts `0`, `1`, `2`, or `3` and prints at most N memory bodies outside the card budget.
- `N` greater than 3 (or below 0) exits 2.
- The resume-pack cap covers `HANDOFF.json` plus the printed cards. The worst-case fixture (5 entries whose cards use the maximum limits) produces at most 6,000 Unicode characters, which fits the conservative estimate `ceil(characters / 4)` of at most 1,500 tokens (PT-2, D37, D58). Bodies opened with `--open N` sit outside that card budget.

## Context discipline for agents

1. **Read the handoff through `jds resume` at session start.** Do not reconstruct state from chat memory or by opening files by hand.
2. **Read cards first.** Cards give headline, abstract, tags, project, importance, confidence, verification, status, update time, expiry, and link count; that is usually all a fresh session needs to choose the next action.
3. **Open bodies only on genuine need.** Use `jds memory show ID --body`, `jds resume --open N`, or `jds artifact open`. Do not bulk-open memory or artifact bodies.
4. **Update the handoff after every state-changing operation** with `jds handoff set`, so the next fresh context resumes from current pointers. Stale references block resume.
5. **Reference successors, not superseded records.** After `jds memory supersede`, the old record becomes `superseded` and no longer passes validation; point the handoff at the new active successor.
6. **Remove deleted references.** `jds memory delete ID --yes` makes any handoff entry naming that ID fail validation.
7. **Avoid pointing the handoff at temporary memory.** An unexpired temporary record is active, but it expires (24 hours by default) and later resume validation fails.
8. **Keep the handoff short.** It holds pointers and a task label, not prose status; detail belongs in memory cards and bodies, and durable work product belongs in artifacts.

## Fresh-context resume contract

A fresh subagent given only `AGENTS.md`, `SKILL.md`, and the workspace `HANDOFF.json` (read through `jds resume`) must be able to complete a scripted fixture flow without prior conversation history (3.9.10, AC-109). The handoff is the only session state carried across contexts; `SKILL.md` supplies the operating rules and `skill_reference/` supplies detail on demand.

## TAM compatibility note

In a TAM-governed workspace the handoff remains the stack's own pointer record and is not written into TAM files. TAM compatibility comes through this stack's own files and CLI only; see `tam-integration.md`.
