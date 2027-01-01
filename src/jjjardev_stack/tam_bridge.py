"""TAM compatibility helper: hash an external TAM skill tree without modifying it."""

from __future__ import annotations

import hashlib
from pathlib import Path


def tree_hash(root: str | Path) -> str:
    base = Path(root)
    digest = hashlib.sha256()
    if not base.exists():
        return digest.hexdigest()
    for path in sorted(p for p in base.rglob("*") if p.is_file()):
        rel = path.relative_to(base).as_posix().encode()
        digest.update(rel + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()
