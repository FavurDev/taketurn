"""Module entry point for ``python -m taketurn``."""

from __future__ import annotations

import sys

from taketurn.cli import main

if __name__ == "__main__":
    sys.exit(main())
