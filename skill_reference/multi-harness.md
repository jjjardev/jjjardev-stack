# Multiple harnesses on one workspace

`jjjardev-stack` is single-user, local-only, but several AI harnesses on the same
machine may point at the same workspace. This file defines how they coordinate.

## One active task per workspace

`HANDOFF.json` holds one task pointer record. Concurrent projects MUST use
separate workspaces (for example `~/jjjardev-workspace-filisenti` and
`~/jjjardev-workspace-outbound`); do not try to multiplex unrelated projects
through one handoff. `jds` does not implement lanes in v1. If a harness resumes
a handoff whose task is another project, it should stop and ask for a workspace
path or `jds init` a separate workspace rather than overwriting the handoff.

## Workspace write lock

State-changing CLI commands take an exclusive advisory lock on `<workspace>/.jds.lock`
for the duration of the command. Readers stay lock-free. A command that cannot
acquire the lock within the timeout (default 5 seconds, override with
`JDS_LOCK_TIMEOUT` seconds) exits 1 with `workspace is busy: another jds process
holds the write lock; retry the command` and changes nothing. Retry after the
other command finishes; do not delete the lock file manually.

## Handoff compare-and-swap

`jds resume` returns `handoff.updated_at`; pass it as `jds handoff set --expect <updated_at>`
when another harness may be sharing the workspace. If the on-disk handoff has
changed since you read it, the write exits 1 and leaves the handoff untouched:
re-run `jds resume`, reconcile the new pointers, then retry with the fresh
`updated_at`. Without `--expect`, last writer wins; use `--expect` for any
long-running or multi-harness task.

## Harness identity and log filters

Set `JDS_AGENT` (short harness/model label) and optionally `JDS_SESSION` in the
environment of the CLI. Audit records then include sanitized
`details.harness` and `details.session_id`; unset variables add nothing. Filter
the audit log with:

```bash
jds log --tail 20 --harness opencode-deepseek
jds log --since 2027-01-01T00:00:00Z --actor agent --action handoff.set
```

## Shared viewer token

`jds serve` prints a tokenized URL once. Never store that URL in memory cards,
artifacts, or handoff text; the CLI redacts `?token=` values on memory writes,
and exposed tokens should be invalidated by restarting the viewer. Prefer a
`0600` token file via `JDS_WEB_TOKEN_FILE` when several harnesses need a stable
viewer token; refer to the running viewer by port and artifact ID only.

## Docs and versions

Workspace copies of `SKILL.md`, `AGENTS.md`, and `skill_reference/` carry the
same version as the installed `jds`. If you see a version mismatch, refresh
the workspace docs from the matching release before relying on detailed
behavior. Re-run `jds check` after any conflict or retry.
