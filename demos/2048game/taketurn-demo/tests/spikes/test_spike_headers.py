"""SPIKE header enforcement: every spike file carries the Phase 1 header."""

from __future__ import annotations

from pathlib import Path

EXPECTED_HEADER = "# SPIKE \u2014 Phase 1, throwaway; remove in Phase 9 cleanup"

SPIKES_DIR = Path("spikes")


def _resolve_spikes_dir() -> Path:
    if SPIKES_DIR.exists():
        return SPIKES_DIR
    return Path(__file__).resolve().parents[3] / "spikes"


def _read_first_line(path: Path) -> str:
    with path.open(encoding="utf-8") as fh:
        return fh.readline().rstrip("\r\n")


def _find_missing(root: Path) -> list[Path]:
    missing: list[Path] = []
    for path in sorted(root.rglob("*.py")):
        if _read_first_line(path) != EXPECTED_HEADER:
            missing.append(path)
    return missing


def test_flags_seeded_missing_header(tmp_path: Path) -> None:
    # Arrange
    tmp = tmp_path / "spikes"
    tmp.mkdir()
    (tmp / "good.py").write_text(EXPECTED_HEADER + "\nimport os\n", encoding="utf-8")
    (tmp / "bad.py").write_text("import os\n", encoding="utf-8")
    # Act
    missing = _find_missing(tmp)
    # Assert
    assert missing == [tmp / "bad.py"]


def test_real_spikes_tree_all_have_headers() -> None:
    # Arrange
    root = _resolve_spikes_dir()
    # Act
    missing = _find_missing(root)
    # Assert
    assert missing == [], f"spike files missing header: {missing}"
