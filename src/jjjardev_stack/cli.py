"""Command-line interface for jds."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    raise NotImplementedError("CLI implementation pending")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
