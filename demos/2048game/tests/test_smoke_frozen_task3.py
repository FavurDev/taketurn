"""Headless contract tests for Task 3 frozen smoke entry path.

Stdlib + pytest only. Dummy SDL drivers set before any pygame import;
pygame fully stubbed via sys.modules so no window opens.
"""

import ast
import os
import sys
import types
from pathlib import Path
from unittest import mock

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

_ROOT = Path(__file__).resolve().parent.parent
_MAIN = _ROOT / "src" / "game" / "main.py"
_SPEC = _ROOT / "favur2048.spec"


def _install_pygame_stub(monkeypatch):
    """Install stub pygame module; return (stub, display).

    Args:
        monkeypatch: Pytest fixture used to insert the stub into
            sys.modules and to evict cached game modules.

    Returns:
        Tuple of the stub pygame module and its display mock.
    """
    stub = types.ModuleType("pygame")

    class PygameError(Exception):
        pass

    stub.error = PygameError
    display = mock.Mock()
    stub.display = display
    stub.init = mock.Mock()
    stub.quit = mock.Mock()
    monkeypatch.setitem(sys.modules, "pygame", stub)
    for name in ("src.game.main", "src.game.app"):
        sys.modules.pop(name, None)
    return stub, display


def _install_core_mocks(monkeypatch):
    """Install MagicMock doubles for the five core collaborator modules.

    Args:
        monkeypatch: Pytest fixture used to insert the doubles into
            sys.modules.

    Returns:
        None.
    """
    for mod in (
        "src.game.board",
        "src.game.achievements",
        "src.game.twist",
        "src.game.score",
        "src.game.history",
    ):
        monkeypatch.setitem(sys.modules, mod, mock.MagicMock())


def test_onedir_entry_path_reaches_game_entry(monkeypatch):
    # Arrange: ordered recorder over bootstrap helper + App construction.
    _stub, _display = _install_pygame_stub(monkeypatch)
    order = []
    monkeypatch.setattr(
        "multiprocessing.freeze_support",
        lambda: order.append("freeze_support"),
        raising=False,
    )
    app_inst = mock.Mock()
    app_inst.run.return_value = None
    app_cls = mock.Mock(side_effect=lambda *a, **k: (order.append("App"), app_inst)[1])
    monkeypatch.setitem(sys.modules, "src.game.app", types.SimpleNamespace(App=app_cls))
    _install_core_mocks(monkeypatch)
    # Act: invoke the entry routine under test.
    import src.game.main as main_mod

    result = main_mod.main()
    # Assert: bootstrap first, runner invoked once, status 0.
    assert order == ["freeze_support", "App"]
    assert app_cls.call_count == 1
    assert app_inst.run.call_count == 1
    assert result == 0


def test_onefile_entry_path_uses_existing_entry():
    # Arrange: read entry source text plus spec entry declaration.
    text = _MAIN.read_text(encoding="utf-8")
    spec = _SPEC.read_text(encoding="utf-8")
    # Act: scan entry source for loop/draw/slide/spawn/merge symbols.
    tree = ast.parse(text)
    loops = [n for n in ast.walk(tree) if isinstance(n, (ast.While, ast.For))]
    # Assert: no direct loop/rendering/core logic; delegation present; spec names entry.
    assert loops == []
    assert "pygame.draw" not in text
    assert ".slide(" not in text
    assert ".spawn" not in text
    assert ".merge(" not in text
    assert "App" in text
    assert ".run()" in text
    assert "src/game/main.py" in spec


def test_display_failure_single_line_nonzero_exit(monkeypatch, capsys):
    # Arrange: force App.run to raise display error; capture stderr.
    stub, display = _install_pygame_stub(monkeypatch)
    detail = "No available video device"
    app_inst = mock.Mock()
    app_inst.run.side_effect = stub.error(detail)
    monkeypatch.setitem(
        sys.modules, "src.game.app", types.SimpleNamespace(App=mock.Mock(return_value=app_inst))
    )
    _install_core_mocks(monkeypatch)
    monkeypatch.setattr("multiprocessing.freeze_support", mock.Mock(), raising=False)
    # Act: invoke the entry routine under test.
    import src.game.main as main_mod

    result = main_mod.main()
    # Assert: status 1, one favur2048 line, no traceback, display released.
    assert result == 1
    captured = capsys.readouterr()
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("favur2048:")
    assert "Traceback" not in captured.err
    assert display.quit.call_count >= 1
