"""Main-owned local web presentation server."""

from __future__ import annotations

from .config import Config


def resolve_token(config: Config) -> tuple[str, str]:
    raise NotImplementedError


def serve(config: Config, *, host: str | None = None, port: int | None = None, json_startup: bool = False) -> int:
    raise NotImplementedError
