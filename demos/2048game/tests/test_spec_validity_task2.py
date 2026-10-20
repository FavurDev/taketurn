"""TDD red-phase spec-validity tests for Phase 6 Sprint 1 Task 2. Parse-only, stdlib+pytest."""

from pathlib import Path

SPEC_PATH = Path(__file__).resolve().parent.parent / "favur2048.spec"
EXPECTED_HIDDEN = [
    "src.game.main",
    "src.game.app",
    "src.game.board",
    "src.game.rules",
    "src.game.score",
    "src.game.history",
    "src.game.achievements",
    "src.game.twist",
    "src.game.rendering",
    "src.game.palette",
    "pygame",
]


def _read_spec():
    # Arrange helper
    return SPEC_PATH.read_text(encoding="utf-8")


def test_entry_declares_main():
    # Arrange
    spec_text = _read_spec()
    # Act
    has_entry = "src/game/main.py" in spec_text or "src\\game\\main.py" in spec_text
    has_spike = "spike_pygame_window" in spec_text
    # Assert
    assert has_entry, "entry src/game/main.py missing"
    assert not has_spike, "stale spike path present"


def test_datas_with_justification():
    # Arrange
    spec_text = _read_spec()
    # Act
    has_datas = "datas" in spec_text
    lowered = spec_text.lower()
    has_just = "zero-asset" in lowered or "zero asset" in lowered or "no image" in lowered
    # Assert
    assert has_datas, "datas declaration missing"
    assert has_just, "zero-asset justification comment missing"


def test_hiddenimports_cover_modules():
    # Arrange
    spec_text = _read_spec()
    # Act
    missing = [m for m in EXPECTED_HIDDEN if m not in spec_text]
    # Assert
    assert not missing, f"missing hiddenimports: {missing}"


def test_onedir_default_branch():
    # Arrange
    spec_text = _read_spec()
    # Act
    has_excl = "exclude_binaries=True" in spec_text
    has_collect = "COLLECT" in spec_text and "name='favur2048'" in spec_text
    # Assert
    assert has_excl, "onedir binaries-excluded EXE marker missing"
    assert has_collect, "onedir COLLECT block missing"


def test_onefile_branch():
    # Arrange
    spec_text = _read_spec()
    # Act
    has_incl = "exclude_binaries=False" in spec_text
    has_toggle = (
        "onefile" in spec_text.lower() or "BUNDLE_MODE" in spec_text or "bundle_mode" in spec_text
    )
    # Assert
    assert has_toggle, "onefile selector/toggle missing"
    assert has_incl, "onefile binaries-included EXE marker missing"


def test_single_spec_parses_both_selectors():
    # Arrange
    spec_text = _read_spec()
    # Act
    compiles = True
    try:
        compile(spec_text, "favur2048.spec", "exec")
    except SyntaxError:
        compiles = False
    has_both = ("onefile" in spec_text.lower()) and ("COLLECT" in spec_text)
    # Assert
    assert compiles, "spec does not parse"
    assert has_both, "single spec does not cover both selector values"


def test_no_bundle_binary_produced():
    # Arrange
    root = SPEC_PATH.parent
    before = set((root / "dist").rglob("*")) if (root / "dist").exists() else set()
    # Act
    spec_text = _read_spec()
    after = set((root / "dist").rglob("*")) if (root / "dist").exists() else set()
    # Assert
    assert "Analysis" in spec_text, "spec text unreadable"
    assert after == before, "bundle binary artifact appeared"
