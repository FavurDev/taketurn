"""Tests for main() entry with freeze_support plus display-failure path.

Stdlib + pytest only. Headless-safe: SDL dummy drivers set before any
pygame import; pygame fully stubbed via sys.modules so no window opens.
Covers shipped src/game/main.py plus fortress smoke and core purity scan.
"""

import ast
import importlib
import os
import sys
import types
from pathlib import Path
from unittest import mock

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

_ROOT = Path(__file__).resolve().parent.parent
_MAIN = _ROOT / "src" / "game" / "main.py"


def _read_main_source():
    # Arrange helper: read entry source text.
    return _MAIN.read_text(encoding="utf-8")


def _install_pygame_stub(monkeypatch, run_side_effect=None):
    """Install a stub pygame module; return (stub, display, app_class)."""
    # Arrange: stub pygame with error type + display.quit recorder.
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


def test_main_returns_int_zero_on_clean_exit(monkeypatch):
    # Arrange: stub App whose run returns immediately; stub collaborators.
    _stub, _display = _install_pygame_stub(monkeypatch)
    app_inst = mock.Mock()
    app_inst.run.return_value = None
    app_cls = mock.Mock(return_value=app_inst)
    monkeypatch.setitem(sys.modules, "src.game.app", types.SimpleNamespace(App=app_cls))
    for mod in (
        "src.game.board",
        "src.game.achievements",
        "src.game.twist",
        "src.game.score",
        "src.game.history",
    ):
        monkeypatch.setitem(sys.modules, mod, mock.MagicMock())
    monkeypatch.setattr("multiprocessing.freeze_support", mock.Mock(), raising=False)
    # Act
    import src.game.main as main_mod

    result = main_mod.main()
    # Assert: integer 0 and App constructed with default collaborators.
    assert result == 0
    assert isinstance(result, int)
    assert app_cls.call_count == 1
    assert app_inst.run.call_count == 1


def test_main_calls_freeze_support_first(monkeypatch):
    # Arrange: ordered call recorder over freeze_support + constructors.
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
    for name in ("Board", "Achievements", "Twist", "Score", "History"):
        mod = types.ModuleType(f"src.game.{name.lower()}")

        def _ctor(*a, _n=name, **k):
            order.append(_n)
            return mock.Mock()

        setattr(mod, name, mock.Mock(side_effect=_ctor))
        monkeypatch.setitem(sys.modules, f"src.game.{name.lower()}", mod)
    # Act
    import src.game.main as main_mod

    main_mod.main()
    # Assert: freeze_support ran first, before every construction call.
    assert order[0] == "freeze_support"


def test_guard_keeps_import_side_effect_free(monkeypatch):
    # Arrange: stub run to record calls; fresh import state.
    _stub, _display = _install_pygame_stub(monkeypatch)
    app_inst = mock.Mock()
    app_inst.run.return_value = None
    monkeypatch.setitem(
        sys.modules, "src.game.app", types.SimpleNamespace(App=mock.Mock(return_value=app_inst))
    )
    sys.modules.pop("src.game.main", None)
    # Act: import only, never trigger the guard.
    import src.game.main as main_mod

    importlib.reload(main_mod)
    # Assert: run never called on import; main defined and callable.
    assert app_inst.run.call_count == 0
    assert callable(main_mod.main)
    # Assert: execution guard present in source.
    text = _read_main_source()
    assert "__name__" in text
    assert "__main__" in text


def test_display_failure_writes_single_line_returns_1_releases(monkeypatch, capsys):
    # Arrange: App.run raises display error; capture stderr; record release.
    stub, display = _install_pygame_stub(monkeypatch)
    detail = "No available video device"
    app_inst = mock.Mock()
    app_inst.run.side_effect = stub.error(detail)
    monkeypatch.setitem(
        sys.modules, "src.game.app", types.SimpleNamespace(App=mock.Mock(return_value=app_inst))
    )
    for mod in (
        "src.game.board",
        "src.game.achievements",
        "src.game.twist",
        "src.game.score",
        "src.game.history",
    ):
        monkeypatch.setitem(sys.modules, mod, mock.MagicMock())
    monkeypatch.setattr("multiprocessing.freeze_support", mock.Mock(), raising=False)
    # Act
    import src.game.main as main_mod

    result = main_mod.main()
    # Assert: return 1, single-line stderr, display released.
    assert result == 1
    captured = capsys.readouterr()
    expected = f"favur2048: display initialization failed: {detail}\n"
    assert captured.err == expected
    assert display.quit.call_count >= 1


def test_failure_stderr_holds_exactly_one_line(monkeypatch, capsys):
    # Arrange: same monkeypatched display error with multi-word detail.
    stub, _display = _install_pygame_stub(monkeypatch)
    detail = "could not open display driver zero"
    app_inst = mock.Mock()
    app_inst.run.side_effect = stub.error(detail)
    monkeypatch.setitem(
        sys.modules, "src.game.app", types.SimpleNamespace(App=mock.Mock(return_value=app_inst))
    )
    for mod in (
        "src.game.board",
        "src.game.achievements",
        "src.game.twist",
        "src.game.score",
        "src.game.history",
    ):
        monkeypatch.setitem(sys.modules, mod, mock.MagicMock())
    monkeypatch.setattr("multiprocessing.freeze_support", mock.Mock(), raising=False)
    # Act
    import src.game.main as main_mod

    main_mod.main()
    captured = capsys.readouterr()
    # Assert: exactly one line, favur2048 prefix, no traceback marker.
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("favur2048:")
    assert "Traceback" not in captured.err


def test_no_loop_render_or_core_logic_in_entry():
    # Arrange: read entry module source text.
    text = _read_main_source()
    # Act: scan for forbidden loop/render/core symbols outside App delegation.
    tree = ast.parse(text)
    assert "pygame.draw" not in text
    assert ".slide(" not in text
    assert ".spawn" not in text
    assert ".merge(" not in text
    loops = [n for n in ast.walk(tree) if isinstance(n, (ast.While, ast.For))]
    # Assert: no direct loop/draw/slide/spawn/merge; only wiring + delegation.
    assert loops == []
    assert "App" in text
    assert ".run()" in text


def test_fortress_rerun_green():
    # Arrange: import frozen core modules headlessly (stdlib only, no pygame).
    # Act: exercise one seeded smoke path per core unit.
    import copy as _copy

    from src.game import achievements as _ach
    from src.game import board as _board
    from src.game import history as _hist
    from src.game import rules as _rules
    from src.game import score as _score
    from src.game import twist as _twist

    grid = [[2, 2, 0, 0, 0]] + [[0] * 5 for _ in range(4)]
    b = _board.Board(grid=_copy.deepcopy(grid), rng=1234)
    # Assert: board slide, rules, score, history, twist, achievements all behave.
    assert _rules.is_legal_move(b, "left") is True
    _resolved, delta, changed = b.slide("left")
    assert changed is True and delta == 4
    sc = _score.Score(0)
    sc.add(delta)
    assert sc.value == 4
    h = _hist.History()
    h.push(_copy.deepcopy(grid), 0)
    assert h.depth() == 1
    tw = _twist.Twist(rng=1234)
    tw.apply(b)
    assert tw.peek() is None or len(tw.peek()) == 3
    tw.undo()
    a = _ach.Achievements()
    assert isinstance(a.evaluate(b, sc.value, 1), list)


def test_zero_pygame_symbols_in_frozen_core():
    # Arrange: read the six frozen core module sources.
    # Act: scan each text for the pygame token.
    offenders = []
    for name in ("board", "rules", "score", "history", "achievements", "twist"):
        text = (_ROOT / "src" / "game" / f"{name}.py").read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "pygame" in line:
                offenders.append(f"{name}.py:{lineno}: {line.strip()}")
    # Assert: zero matches in all six modules.
    assert offenders == [], f"pygame symbols in core: {offenders}"
