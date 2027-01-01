"""Workspace discovery and non-secret TOML configuration."""

from __future__ import annotations

import copy
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import UsageError

DEFAULTS: dict[str, Any] = {
    "retrieval": {
        "dense_model": "BAAI/bge-small-en-v1.5",
        "sparse_dimensions": 256,
        "top_k": 10,
        "graph_hops": 2,
        "graph_hop_decay": 0.5,
        "graph_max_nodes": 50,
        "weight_similarity": 0.55,
        "weight_activation": 0.20,
        "weight_recency": 0.10,
        "weight_confidence": 0.10,
        "weight_importance": 0.05,
    },
    "lifecycle": {
        "temporary_ttl_hours": 24,
        "short_term_promote_access_count": 3,
        "short_term_promote_importance": 0.7,
        "short_term_archive_days": 30,
        "recency_half_life_days": 7,
    },
    "web": {"host": "127.0.0.1", "port": 8770},
    "network": {
        "timeout_seconds": 30,
        "max_body_bytes": 20_000_000,
        "max_redirects": 5,
    },
    "search": {"providers": ["duckduckgo", "bing"]},
    "solver": {
        "enabled": False,
        "adapter": "flaresolverr",
        "url": "http://localhost:8191/v1",
        "timeout_seconds": 60,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Config:
    root: Path
    config_path: Path
    values: dict[str, Any]

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.values.get(section, {}).get(key, default)

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def reports_dir(self) -> Path:
        return self.state_dir / "reports"

    @property
    def memory_dir(self) -> Path:
        return self.root / "memory"

    @property
    def artifacts_dir(self) -> Path:
        return self.root / "artifacts"

    @property
    def audit_path(self) -> Path:
        return self.state_dir / "audit.jsonl"

    @property
    def handoff_path(self) -> Path:
        return self.root / "HANDOFF.json"


def default_toml() -> str:
    """Canonical default config text for workspace init."""
    return """[retrieval]
dense_model = "BAAI/bge-small-en-v1.5"
sparse_dimensions = 256
top_k = 10
graph_hops = 2
graph_hop_decay = 0.5
graph_max_nodes = 50
weight_similarity = 0.55
weight_activation = 0.20
weight_recency = 0.10
weight_confidence = 0.10
weight_importance = 0.05

[lifecycle]
temporary_ttl_hours = 24
short_term_promote_access_count = 3
short_term_promote_importance = 0.7
short_term_archive_days = 30
recency_half_life_days = 7

[web]
host = "127.0.0.1"
port = 8770

[network]
timeout_seconds = 30
max_body_bytes = 20000000
max_redirects = 5

[search]
providers = ["duckduckgo", "bing"]

[solver]
enabled = false
adapter = "flaresolverr"
url = "http://localhost:8191/v1"
timeout_seconds = 60
"""


def resolve_workspace(workspace: str | os.PathLike[str] | None = None) -> Path:
    raw = workspace or os.environ.get("JDS_WORKSPACE") or os.getcwd()
    return Path(raw).expanduser().resolve()


def load_config(
    workspace: str | os.PathLike[str] | None = None,
    config_path: str | os.PathLike[str] | None = None,
) -> Config:
    root = resolve_workspace(workspace)
    if config_path is not None:
        cfg_path = Path(config_path).expanduser().resolve()
        if not cfg_path.is_file():
            raise UsageError(f"config file not found: {cfg_path}")
    else:
        cfg_path = root / "jds.toml"
    values = copy.deepcopy(DEFAULTS)
    if cfg_path.exists():
        try:
            with cfg_path.open("rb") as fh:
                loaded = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise UsageError(f"cannot read config {cfg_path}: {exc}") from exc
        values = _deep_merge(values, loaded)
    return Config(root=root, config_path=cfg_path, values=values)
