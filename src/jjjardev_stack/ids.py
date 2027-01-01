"""Time-sortable Crockford-base32 identifiers with type prefixes."""

from __future__ import annotations

import secrets
import time

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
PREFIX_TO_VAULT = {
    "raw_": "raw",
    "dist_": "distilled",
    "st_": "short_term",
    "lt_": "long_term",
    "tmp_": "temporary",
    "edge_": "graph",
    "art_": "artifacts",
    "run_": "run",
    "rep_": "report",
}
PREFIX_TO_TYPE = {
    "raw_": "raw",
    "dist_": "distilled",
    "st_": "short_term",
    "lt_": "long_term",
    "tmp_": "temporary",
}
TYPE_TO_PREFIX = {v: k for k, v in PREFIX_TO_TYPE.items()}
VAULT_TYPES = ("raw", "distilled", "short_term", "long_term", "temporary")


def _ulid_suffix(now_ms: int | None = None) -> str:
    ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
    value = ((ts & ((1 << 48) - 1)) << 80) | secrets.randbits(80)
    chars = ["0"] * 26
    for i in range(25, -1, -1):
        chars[i] = ALPHABET[value & 31]
        value >>= 5
    return "".join(chars)


def new_id(prefix: str, *, now_ms: int | None = None) -> str:
    if prefix not in PREFIX_TO_VAULT:
        raise ValueError(f"unknown ID prefix: {prefix}")
    return prefix + _ulid_suffix(now_ms)


def valid_id(value: str, prefix: str | None = None) -> bool:
    if not isinstance(value, str) or len(value) != 30:
        return False
    for p in PREFIX_TO_VAULT:
        if value.startswith(p):
            if prefix is not None and p != prefix:
                return False
            suffix = value[len(p):]
            return len(suffix) == 26 and all(c in ALPHABET for c in suffix)
    return False


def vault_for_id(value: str) -> str:
    for prefix, vault in PREFIX_TO_TYPE.items():
        if value.startswith(prefix) and valid_id(value, prefix):
            return vault
    raise ValueError(f"not a vault memory id: {value}")
