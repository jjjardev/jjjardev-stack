"""Shared error types and exit-code mapping."""

from __future__ import annotations


class StackError(Exception):
    """Base error with a CLI exit code."""

    exit_code = 1

    def __init__(self, message: str, *, exit_code: int | None = None):
        super().__init__(message)
        if exit_code is not None:
            self.exit_code = exit_code


class DomainError(StackError):
    """Domain failure (verification failed, not found, negative check)."""

    exit_code = 1


class UsageError(StackError):
    """Usage, configuration, or invalid-input failure."""

    exit_code = 2


class BlockedError(DomainError):
    """A URL was blocked by the fetch guard or a challenge could not be solved."""

    exit_code = 1
