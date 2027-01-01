"""Plugin discovery through Python entry points with failure isolation."""

from __future__ import annotations

import sys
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


def _selected(group: str) -> list[Any]:
    eps = entry_points()
    selected = eps.select(group=group) if hasattr(eps, "select") else eps.get(group, [])
    return list(selected)


def discover_plugins(kind: str, *, warn: bool = True) -> dict[str, Any]:
    group = PLUGIN_GROUPS.get(kind, kind)
    out: dict[str, Any] = {}
    try:
        selected = _selected(group)
    except Exception as exc:  # noqa: BLE001 - entry-point discovery failure degrades to no plugins
        if warn:
            sys.stderr.write(f"plugin discovery failed for {group}: {exc}\n")
        return {}
    for ep in selected:
        try:
            out[ep.name] = ep.load()
        except Exception as exc:  # noqa: BLE001 - a broken plugin is skipped by contract
            if warn:
                sys.stderr.write(
                    f"plugin {ep.name} failed to load ({group}): {exc.__class__.__name__}: {exc}\n"
                )
            continue
    return out


def get_plugin(kind: str, name: str) -> Any | None:
    group = PLUGIN_GROUPS.get(kind, kind)
    try:
        selected = _selected(group)
    except Exception as exc:  # noqa: BLE001 - discovery failure is non-fatal
        sys.stderr.write(f"plugin discovery failed for {group}: {exc}\n")
        return None
    for ep in selected:
        if getattr(ep, "name", None) != name:
            continue
        try:
            return ep.load()
        except Exception as exc:  # noqa: BLE001 - broken plugin is skipped with warning
            sys.stderr.write(
                f"plugin {name} failed to load ({group}): {exc.__class__.__name__}: {exc}\n"
            )
            return None
    return None
