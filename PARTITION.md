# Stage 2 Partition Table

Lane: `greenfield` · Risk tier: `Full` · Baseline: commit `HEAD` at partition commit
Contract: `spec/spec.md` FROZEN rev 5 (SHA-256 `d1a8556fcaccbf74e914df0958dccfc6e3ba1d5d52afba367fba0e6c517c4c96`)
Orchestrator/integrator: main context — sole writer of shared surfaces (`pyproject.toml`, `AGENTS.md`, `HANDOFF.md`, `config.py`, `ids.py`, `errors.py`, `models.py`, `security.py`, `vaults.py`, `audit.py`, `plugins.py`, `backup.py`, `experiment_runner.py`, `webapp.py`, `cli.py`, shared tests/fixtures).

| Subagent | Module | Write scope | May read | Interfaces consumed | Baseline ref |
|---|---|---|---|---|---|
| A | graph + retrieval | `src/jjjardev_stack/graph.py`, `src/jjjardev_stack/retrieval.py`, `tests/test_graph_retrieval.py` | frozen spec, shared modules, its files | `vaults.py::VaultStore`, `models.py::card_from_memory`, `models.py::now_iso`, `audit.py::append_audit`, `graph.py::add_edge`, `graph.py::activate` | partition commit |
| B | memory lifecycle + handoff | `src/jjjardev_stack/memory.py`, `src/jjjardev_stack/handoff.py`, `tests/test_memory_handoff.py` | frozen spec, shared modules, its files | `vaults.py::VaultStore`, `models.py::validate_card_fields`, `models.py::normalize_tags`, `models.py::now_iso`, `models.py::card_from_memory`, `graph.py::add_edge`, `graph.py::link_count`, `audit.py::append_audit`, `memory.py::get_memory` | partition commit |
| C | artifact store + viewer assets | `src/jjjardev_stack/artifacts.py`, `src/jjjardev_stack/static/style.css`, `src/jjjardev_stack/static/app.js`, `tests/test_artifacts.py` | frozen spec, shared modules, its files | `vaults.py::VaultStore`, `ids.py::new_id`, `models.py::now_iso`, `errors.py::UsageError`, `errors.py::DomainError` | partition commit |
| D | research, verification, reports | `src/jjjardev_stack/research.py`, `tests/test_research.py` | frozen spec, shared modules, its files | `vaults.py::VaultStore`, `security.py::guarded_fetch`, `security.py::check_url_safety`, `security.py::validate_http_url`, `security.py::redact_text`, `models.py::validate_card_fields`, `models.py::now_iso`, `audit.py::append_audit`, `plugins.py::get_plugin`, `ids.py::new_id`, `errors.py::BlockedError`, `errors.py::DomainError`, `errors.py::UsageError` | partition commit |
| E | harness docs + skill references | `SKILL.md`, `README.md`, `skill_reference/**` | frozen spec, `src/jjjardev_stack/cli.py` | `spec/spec.md`, `cli.py::main` | partition commit |

Rules in force: one worktree per subagent; subagents propose diffs only and never merge; scope checked with `scope-check.py --diff-paths`; analyzer runs after each serial merge; full sweep at the end.
