# TAM integration

This developer-facing reference documents how a TAM-governed workspace (The Artifact Method) uses `jjjardev-stack` as its verified memory and artifact layer without editing TAM. It summarizes D6, D42, and sections 3.9 and 5.1 of the frozen specification.

## The boundary

TAM compatibility is provided solely through this stack's own interfaces (3.9.7):

- the stack's own `SKILL.md` and `AGENTS.md`;
- handoff pointers in `HANDOFF.json`;
- evidence stored as artifacts and verified memories;
- the `jds` CLI.

The TAM skill directory is never modified. TAM's skill files, scripts, reference documents, and gates stay exactly as they are; an integration test compares the TAM tree hash before and after a run and requires equality (AC-104). The stack's `SKILL.md` and `AGENTS.md` live in the stack workspace; they add instructions for using `jds` but do not rewrite or replace TAM's own files.

Because all `jds` operations are confined to the resolved workspace root (3.1.5), stack commands write nothing into an external TAM skill directory. The only code related to TAM in this stack is the hash helper in `src/jjjardev_stack/tam_bridge.py` and this documentation.

## Single harness-facing skill set

The stack repository root contains exactly one `SKILL.md`, exactly one `AGENTS.md`, and one `skill_reference/` directory. There is no second harness-facing skill copy in the source tree (3.9.1).

- `SKILL.md` uses Agent Skills frontmatter with `name: jjjardev-stack` and a description telling a harness when to use the skill (3.9.2, AC-98).
- `AGENTS.md` directs the agent to read `SKILL.md` first (3.9.2, AC-99).
- All stack reference documents live under `skill_reference/` (AC-100) and are listed in `SKILL.md`.

## Proving TAM was not modified

`jjjardev_stack.tam_bridge.tree_hash(root)` hashes every file under a root directory in sorted relative-path order using each file's path and SHA-256 content. Compare the TAM skill directory before and after a workspace run. In this environment the TAM skill directory is `/home/jjjarder/.agents/skills/the-artifact-method`:

```bash
python3 -c "from jjjardev_stack.tam_bridge import tree_hash; print(tree_hash('/home/jjjarder/.agents/skills/the-artifact-method'))"
```

Run the same command before and after; identical output is the hash proof required by the TAM integration test. `tree_hash` is a library helper, not a `jds` subcommand.

## How a TAM-governed workspace uses the stack

| TAM concern | Owned by TAM | Provided by jjjardev-stack |
|---|---|---|
| Spec, decisions, open questions | `spec/spec.md`, `spec/decisions.md`, `spec/open-questions.md` | Not replaced; the stack can store verified research claims that support them |
| Stage and gate state | TAM stage flow and human gates | `HANDOFF.json` pointers for the agent's working context; artifacts as evidence |
| Evidence and reports | TAM reports and acceptance records | Artifacts with source-memory manifests, verification status, version history, and experiment run records |
| Research claims | TAM review and acceptance | Verified distilled claims anchored to immutable raw snapshots |
| Session continuity | `HANDOFF.md` and TAM skill files | Stack `HANDOFF.json` read through `jds resume` |

Working pattern:

1. Keep TAM's files untouched. Do not copy stack instructions into the TAM skill directory or edit TAM scripts to call `jds`.
2. Use the stack's own repository root or runtime workspace for memory and artifacts. The stack repository doubles as its canonical workspace at `/home/jjjarder/Desktop/PROJECTS/JJJARDEV/jjjardev_stack` by default (D2).
3. Capture sources and verify claims with `jds ingest`, `jds research`, `jds claim add`, and `jds audit`. Durable research findings become long-term `research_fact` memories only from verified claims.
4. Record evidence as artifacts with `jds artifact create --source MEMORY_ID ...` so the manifest links back to the supporting memories and computes `verification_status`. Use experiment artifacts when a result must be reproducible with a command, inputs, outputs, and checksums.
5. Point the stack handoff at the active memories needed for the next session with `jds handoff set`, and resume with `jds resume`.
6. Keep the stack audit trail with `jds log` and run `jds check` before relying on the workspace state.
7. When stack work is done, confirm the TAM tree hash is unchanged.

## Interaction with TAM rules

- TAM's decisions remain TAM's. Nothing in the stack modifies TAM's stage order, gates, or templates, and the stack's docs do not claim to replace them.
- The stack adds one mandatory rule for its own use: TAM compatibility never edits TAM. The stack's `SKILL.md` states it under its mandatory operating rules.
- The stack's `AGENTS.md` points to `SKILL.md`; when both TAM and stack instructions are present in a workspace, the human operator remains the gate owner for sends, releases, and acceptance.
- A fresh subagent with no conversation history must be able to resume from `AGENTS.md`, `SKILL.md`, and `HANDOFF.json` and complete the scripted fixture flow (3.9.10, AC-109). Keeping the TAM files untouched ensures that acceptance tests the stack, not a modified method.

## Non-goals

- No modification of any TAM codebase file (NG-4, D6, D42).
- No vendored copy of TAM inside the stack package and no stack write into the TAM skill directory.
- No automatic invocation of TAM stages by `jds`; the human and harness drive TAM, and the stack supplies memory, verification, handoff, and artifact evidence.
