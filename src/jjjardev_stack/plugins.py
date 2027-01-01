"""Plugin discovery through Python entry points."""

from __future__ import annotations

from importlib.metadata import entry_points
from typing import Any

PLUGIN_GROUPS = {
    "search": "jjjardev_stack.search_providers",
    "fetcher": "jjjardev_stack.fetchers",
    "solver": "jjjardev_stack.solvers",
    "parser": "jjjardev_stack.parsers",
    "embedder": "jjjardev_stack.embedders",
    "renderer": "jjjardev_stack.renderers",
}


def discover_plugins(kind: str) -> dict[str, Any]:
    group = PLUGIN_GROUPS.get(kind, kind)
    out: dict[str, Any] = {}
    try:
        eps = entry_points()
        selected = eps.select(group=group) if hasattr(eps, "select") else eps.get(group, [])
        for ep in selected:
            try:
                out[ep.name] = ep.load()
            except Exception:
                continue
    except Exception:
        return {}
    return out


def get_plugin(kind: str, name: str) -> Any | None:
    return discover_plugins(kind).get(name)
