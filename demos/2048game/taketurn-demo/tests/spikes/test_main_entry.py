"""R5.5 red-phase: display release on all paths (AC-15)."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize("path", ["success", "pygame_error", "generic_error"])
def test_display_released_on_success_and_error_paths(path: str, monkeypatch) -> None:
    # Arrange
    import sys
    from pathlib import Path as _P

    sys.path.insert(0, str(_P(__file__).resolve().parents[3]))
    import src.game.main as _m
    import pygame as _pg

    quits: list[str] = []
    monkeypatch.setattr(_pg.display, "quit", lambda: quits.append("quit"))
    # Act: main() takes no args; App.run is the collaborator seam
    from src.game import app as _appmod

    if path == "success":
        monkeypatch.setattr(_appmod.App, "run", lambda self: None)
        rc = _m.main()
        assert rc == 0
    elif path == "pygame_error":
        monkeypatch.setattr(
            _appmod.App, "run", lambda self: (_ for _ in ()).throw(_pg.error("boom"))
        )
        rc = _m.main()
        assert rc == 1
    else:
        monkeypatch.setattr(
            _appmod.App, "run", lambda self: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        with pytest.raises(RuntimeError):
            _m.main()
    # Assert: quit exactly once on every path
    assert quits == ["quit"], f"path={path} quits={quits}"
