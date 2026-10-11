"""Score module: delta accumulator plus atomic high-score persistence."""

# CHANGELOG:
# - Sprint 2: Created score accumulator plus atomic high-score persistence.

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

DEFAULT_HIGH_SCORE_PATH = Path.home() / ".favur2048" / "highscore.txt"


class Score:
    """Accumulate non-negative merge deltas.

    Args:
        value: Starting accumulated score. Must be non-negative.
    """

    def __init__(self, value: int = 0) -> None:
        if value < 0:
            raise ValueError("Score value must be non-negative")
        self.value: int = value

    def add(self, delta: int) -> None:
        """Accumulate one non-negative merge delta.

        Args:
            delta: Merge value to add; zero is a no-op.

        Raises:
            ValueError: If delta is negative; value left unchanged.
        """
        if delta < 0:
            raise ValueError("Score delta must be non-negative")
        if delta == 0:
            return
        self.value += delta


def load_high_score(path: Path = DEFAULT_HIGH_SCORE_PATH) -> int:
    """Read persisted high score, degrading every failure to 0.

    Args:
        path: Score file path; defaults to ~/.favur2048/highscore.txt.

    Returns:
        Stored non-negative integer, or 0 on any failure (never raises).
    """
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        print(f"warning: cannot read high score at {p}: {exc}", file=sys.stderr)
        return 0
    try:
        text = raw.decode("utf-8")
    except (UnicodeDecodeError, ValueError) as exc:
        print(f"warning: undecodable high score at {p}: {exc}", file=sys.stderr)
        return 0
    stripped = text.strip()
    if not stripped:
        print(f"warning: empty high score at {p}", file=sys.stderr)
        return 0
    try:
        parsed = int(stripped, 10)
    except ValueError as exc:
        print(f"warning: corrupt high score at {p}: {exc}", file=sys.stderr)
        return 0
    if parsed < 0:
        print(f"warning: negative high score at {p}", file=sys.stderr)
        return 0
    return parsed


def save_high_score(path: Path = DEFAULT_HIGH_SCORE_PATH, value: int = 0) -> None:
    """Persist high score atomically via temp file plus rename.

    Args:
        path: Score file path; defaults to ~/.favur2048/highscore.txt.
        value: Non-negative integer to store.

    Raises:
        OSError: If parent creation, write, or rename fails.
    """
    p = Path(path)
    parent = p.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(parent), prefix=".highscore-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(str(value))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, p)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
