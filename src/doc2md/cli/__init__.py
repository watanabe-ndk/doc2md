"""doc2md command-line package. Kept light: submodules are imported lazily."""

from __future__ import annotations

from typing import Sequence

__all__ = ["main"]


def main(argv: Sequence[str] | None = None) -> int:
    """Console-script entry point (``doc2md.cli:main``); delegates to ``cli.main``."""
    from doc2md.cli.main import main as _main

    return _main(list(argv) if argv is not None else None)
