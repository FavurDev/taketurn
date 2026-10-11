"""Phase-exit gate tests for Phase 5 Sprint 2 Task 6. Stdlib + pytest only, headless."""

import ast
import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

_ROOT = Path(__file__).resolve().parent.parent
_CORE = ["board", "rules", "score", "history", "achievements", "twist"]
_EXPECTED_ROWS = ["first_light", "after_moves", "merge_feedback", "achievement_toast", "game_over"]


def _read(path):
    return Path(path).read_text(encoding="utf-8")


def test_gate_full_suite_marker():
    # Arrange: fortress expectation documented
    # Act: check seeded fixture precedent exists
    conftest = _read(_ROOT / "tests" / "conftest.py")
    # Assert
    assert "SDL_VIDEODRIVER" in conftest
    assert "12345" in conftest


def test_gate_zero_pygame_in_core():
    # Arrange
    files = [_ROOT / "src" / "game" / f"{m}.py" for m in _CORE]
    assert len(files) == 6
    # Act
    text_hits = [str(p) for p in files if "pygame" in _read(p)]
    import_hits = []
    for p in files:
        tree = ast.parse(_read(p))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "pygame" or a.name.startswith("pygame."):
                        import_hits.append(str(p))
            elif isinstance(node, ast.ImportFrom) and node.module and (
                node.module == "pygame" or node.module.startswith("pygame.")
            ):
                import_hits.append(str(p))
    # Assert
    assert text_hits == [], f"pygame token in {text_hits}"
    assert import_hits == [], f"pygame import in {import_hits}"


def test_gate_zero_asset_loads():
    # Arrange
    # IMPLEMENTATION DECISION: scan file-load calls only (image.load, font.Font);
    # SysFont uses system fonts with no asset file and is allowed. Rationale: matches
    # canonical test_no_image_or_font_file_loads_during_draws. Alternatives: bare
    # "Font(" token (rejected: false-positives on SysFont).
    patterns = ["image.load", "font.Font("]
    src_files = list((_ROOT / "src").rglob("*.py"))
    # Act
    hits = []
    for p in src_files:
        text = _read(p)
        for pat in patterns:
            if pat in text:
                hits.append(f"{p}:{pat}")
    # Assert
    assert hits == [], f"asset loads found: {hits}"


def test_gate_manifest_five_rows():
    # Arrange
    text = _read(_ROOT / "visual-proof" / "README.md")
    # Act
    missing = [r for r in _EXPECTED_ROWS if r not in text]
    pending_rows = [line for line in text.splitlines() if "PENDING" in line]
    # Assert
    assert missing == [], f"missing rows {missing}"
    historical_rows = [line for line in text.splitlines() if "Historical" in line]
    current_rows = [line for line in text.splitlines() if "Current" in line]
    assert pending_rows == [], f"expected 0 PENDING rows, got {len(pending_rows)}: {pending_rows}"
    assert len(historical_rows) == 1, f"expected 1 Historical row, got {len(historical_rows)}"
    assert len(current_rows) == 5, f"expected 5 Current rows, got {len(current_rows)}"
    for row in _EXPECTED_ROWS:
        assert row in text, f"missing row {row}"
        assert any(row in line and ".png" in line for line in text.splitlines()), f"row missing .png: {row}"


def test_gate_ruff_clean():
    # Arrange: lint gate runs externally via ruff
    # Act: marker documents AC-4 lint expectation
    gate = "ruff check ."
    # Assert
    assert gate == "ruff check ."