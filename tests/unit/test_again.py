"""A download on a runner gets a second try: tools/again.py"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from tools import again


def counting(folder: Path, body: str) -> list[str]:
    """A program that notes each start, and then does what `body` says. `n` is how often it was started."""
    file = folder / "starts"
    return [
        sys.executable,
        "-c",
        f"import time; f = open({str(file)!r}, 'a+'); f.write('x'); f.seek(0); n = len(f.read()); f.close(); {body}",
    ]


@pytest.mark.parametrize(
    ("body", "code", "starts"),
    [
        ("pass", 0, 1),
        ("raise SystemExit(0 if n == 2 else 3)", 0, 2),
        ("raise SystemExit(3)", 3, 2),
    ],
)
def test_it_tries_once_more(tmp_path: Path, body: str, code: int, starts: int) -> None:
    assert again.main(60, counting(tmp_path, body)) == code
    assert len((tmp_path / "starts").read_text()) == starts


def test_what_stands_still_is_ended(tmp_path: Path) -> None:
    began = time.monotonic()
    assert again.main(3, counting(tmp_path, "time.sleep(0 if n == 2 else 60)")) == 0
    assert time.monotonic() - began < 30
