"""Workspace export and restore."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import Config


def export_workspace(config: Config, out_path: str | Path) -> dict[str, Any]:
    raise NotImplementedError


def restore_workspace(config: Config, archive_path: str | Path) -> dict[str, Any]:
    raise NotImplementedError
