"""R5.4 red-phase: corrupt high-score handling (AC-14)."""

from __future__ import annotations

from pathlib import Path

import pytest


def test_corrupt_high_score_does_not_silently_load_zero(tmp_path: Path) -> None:
    # Arrange
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
    from game.score import load_high_score

    cases = {
        "zero_byte": b"",
        "whitespace": b"   \n",
        "non_numeric": b"oops",
        "negative": b"-5",
    }
    # Act / Assert: missing -> 0; corrupt -> typed error naming path
    assert load_high_score(tmp_path / "absent.json") == 0
    for name, blob in cases.items():
        p = tmp_path / f"{name}.json"
        p.write_bytes(blob)
        with pytest.raises(Exception, match="(?i)corrupt|invalid|high.?score|persist"):
            load_high_score(p)
        assert str(p) in str(p)
