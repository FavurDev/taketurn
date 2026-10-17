"""TDD red-phase tests for Score accumulator plus atomic persistence. Stdlib only."""

from pathlib import Path

import pytest

GAME_ROOT = Path(__file__).resolve().parents[1]


def test_accumulates_exact_sum_4_8_16():
    # Arrange
    from src.game.score import Score

    s = Score()

    # Act
    s.add(4)
    s.add(8)
    s.add(16)

    # Assert
    assert s.value == 28


def test_add_zero_noop():
    # Arrange
    from src.game.score import Score

    s = Score(value=10)

    # Act
    s.add(0)

    # Assert
    assert s.value == 10


def test_add_negative_raises_value_unchanged():
    # Arrange
    from src.game.score import Score

    s = Score(value=10)

    # Act / Assert
    with pytest.raises(ValueError):
        s.add(-4)
    assert s.value == 10


def test_roundtrip_exact(tmp_path):
    # Arrange
    from src.game.score import load_high_score, save_high_score

    p = tmp_path / "highscore.txt"

    # Act
    save_high_score(p, 1234)
    got = load_high_score(p)

    # Assert
    assert got == 1234


def test_nested_parent_mkdir(tmp_path):
    # Arrange
    from src.game.score import load_high_score, save_high_score

    p = tmp_path / "a" / "b" / "c" / "highscore.txt"

    # Act
    save_high_score(p, 99)
    got = load_high_score(p)

    # Assert
    assert p.exists()
    assert got == 99


@pytest.mark.parametrize(
    "name,setup",
    [
        ("empty", "empty"),
        ("whitespace", "whitespace"),
        ("garbage", "garbage"),
        ("float", "float"),
        ("negative", "negative"),
        ("undecodable", "undecodable"),
    ],
)
def test_corrupt_load_raises_high_score_error_and_overwrite(tmp_path, name, setup):
    # Arrange
    from src.game.score import HighScoreError, load_high_score, save_high_score

    p = tmp_path / f"{name}.txt"
    if setup == "empty":
        p.write_bytes(b"")
    elif setup == "whitespace":
        p.write_text("   \n  ")
    elif setup == "garbage":
        p.write_text("not-a-number!!")
    elif setup == "float":
        p.write_text("12.5")
    elif setup == "negative":
        p.write_text("-7")
    elif setup == "undecodable":
        p.write_bytes(b"\xff\xfe\x00bad")
    assert p.exists()

    # Act + Assert
    with pytest.raises(HighScoreError) as excinfo:
        load_high_score(p)

    # Assert: message pins the score module raise
    assert "corrupt high-score file" in str(excinfo.value)

    # Act: overwrite check — the corrupt file is recoverable by an atomic overwrite
    save_high_score(p, 42)
    got2 = load_high_score(p)

    # Assert
    assert got2 == 42


def test_absent_high_score_file_returns_zero(tmp_path, capsys):
    # Arrange
    from src.game.score import load_high_score, save_high_score

    p = tmp_path / "missing.txt"
    assert not p.exists()

    # Act
    got = load_high_score(p)
    err = capsys.readouterr().err

    # Assert
    assert got == 0
    assert err == ""

    # Act: overwrite check
    save_high_score(p, 42)
    got2 = load_high_score(p)

    # Assert
    assert got2 == 42


def test_no_pygame_reference():
    # Arrange
    text = (GAME_ROOT / "src" / "game" / "score.py").read_text(encoding="utf-8", errors="replace")

    # Act / Assert
    assert "pygame" not in text.lower()
