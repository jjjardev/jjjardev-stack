"""Cross-process workspace write lock (multi-harness coordination)."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import os
import time
from collections.abc import Iterator
from pathlib import Path

from .errors import DomainError

DEFAULT_LOCK_TIMEOUT = 5.0
LOCK_FILENAME = ".jds.lock"


def lock_timeout_from_env() -> float:
    raw = os.environ.get("JDS_LOCK_TIMEOUT", "").strip()
    if not raw:
        return DEFAULT_LOCK_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_LOCK_TIMEOUT
    if value < 0:
        return DEFAULT_LOCK_TIMEOUT
    return value


def lock_busy(root: Path) -> bool | None:
    """Return True when an existing lock file is held, False when free, None if absent."""
    lock_path = Path(root) / LOCK_FILENAME
    if not lock_path.exists():
        return None
    try:
        fd = os.open(lock_path, os.O_RDWR)
    except OSError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EACCES):
                return True
            return None
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


@contextlib.contextmanager
def workspace_lock(root: Path, *, timeout: float | None = None) -> Iterator[None]:
    """Hold an exclusive advisory lock on <root>/.jds.lock for the block."""
    root = Path(root)
    lock_path = root / LOCK_FILENAME
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise DomainError(f"cannot open workspace lock {lock_path}: {exc}") from exc
    wait = lock_timeout_from_env() if timeout is None else max(0.0, timeout)
    deadline = time.monotonic() + wait
    locked = False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES):
                    raise
                if time.monotonic() >= deadline:
                    raise DomainError(
                        "workspace is busy: another jds process holds the write lock; "
                        "retry the command"
                    ) from exc
                time.sleep(0.05)
        try:
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        except OSError:
            pass
        yield
    finally:
        if locked:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass
