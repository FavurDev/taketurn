"""Gauntlet 9d99f518 red-phase suite (TEST 1-14 + README checks). Headless, AAA."""

from __future__ import annotations

import inspect
import re
import sys
import types
from pathlib import Path
from unittest import mock


# --- helpers ---


def _install_fake_tkinter() -> types.ModuleType:
    fake = types.ModuleType("tkinter")

    class _Widget:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self._config = dict(kwargs)
            self._packed = False

        def pack(self, *a: object, **k: object) -> None:
            self._packed = True

        def config(self, **k: object) -> None:
            self._config.update(k)

        cget = None

        def bind(self, *a: object, **k: object) -> None:
            pass

        def after(self, *a: object, **k: object) -> str:
            return "after-id"

        def focus_get(self) -> object:
            return None

        def focus_set(self) -> None:
            pass

    class Tk(_Widget):
        def geometry(self, *a: object) -> None:
            self._config["geometry"] = a[0] if a else ""

        def title(self, *a: object) -> None:
            pass

        def mainloop(self) -> None:
            pass

    class Button(_Widget):
        pass

    class Label(_Widget):
        pass

    class Frame(_Widget):
        pass

    class Canvas(_Widget):
        pass

    fake.Tk = Tk  # type: ignore[attr-defined]
    fake.Button = Button  # type: ignore[attr-defined]
    fake.Label = Label  # type: ignore[attr-defined]
    fake.Frame = Frame  # type: ignore[attr-defined]
    fake.Canvas = Canvas  # type: ignore[attr-defined]
    sys.modules["tkinter"] = fake
    return fake


def _load_arena_class() -> type:
    _install_fake_tkinter()
    import importlib

    mod = importlib.import_module("demos.taketurn_arena")
    importlib.reload(mod)
    return mod.TaketurnArena


# TEST 1
def test_1_generate_page_html_dynamic_token() -> None:
    # Arrange
    from probes.spikes.spike_b_page_server import generate_page_html

    token = "test-token-xyz123"
    ws_url = "ws://127.0.0.1:9999"
    # Act
    html = generate_page_html(ws_url, token=token)
    # Assert
    assert "SECRET" not in html
    assert "test-token-xyz123" in html
    assert "<header>" in html and "<nav" in html
    assert '<main id="main-content">' in html and "<footer>" in html


# TEST 2
def test_2_generate_page_html_fresh_token_when_omitted() -> None:
    # Arrange
    from probes.spikes.spike_b_page_server import generate_page_html

    ws_url = "ws://127.0.0.1:9999"
    # Act
    html1 = generate_page_html(ws_url)
    html2 = generate_page_html(ws_url)
    # Assert
    assert "SECRET" not in html1 and "SECRET" not in html2
    assert html1 != html2


# TEST 3
def test_3_make_listener_state_dynamic_token() -> None:
    # Arrange
    from probes.spikes.spike_b_ttic_browser import make_listener_state

    # Act
    state = make_listener_state(token=None)
    # Assert
    assert state.expected_token != "SECRET"
    assert len(state.expected_token) >= 16


# TEST 4
def test_4_typescript_fixture_landmarks_and_csp() -> None:
    # Arrange
    html = Path("fixtures/ttic/typescript/index.html").read_text(encoding="utf-8")
    # Act
    has_landmarks = all(t in html for t in ("<header", "<footer", "<nav", "<main"))
    m = re.search(r'<meta[^>]*Content-Security-Policy[^>]*content="([^"]+)"', html)
    # Assert
    assert has_landmarks
    assert m is not None and "unsafe-inline" in m.group(1)


# TEST 5
def test_5_condition_server_csp_all_conditions() -> None:
    # Arrange
    from probes.spikes.spike_b_page_server import ConditionType, SpikeBPageHandler

    src = inspect.getsource(SpikeBPageHandler._serve_page)
    # Act: check handler emits CSP for non-restrictive conditions too
    b1_branch = "RESTRICTIVE_CSP" in src
    unconditional_csp = (
        src.count("Content-Security-Policy") >= 1
        and "else" in src
        and "Content-Security-Policy" in src.split("else", 1)[1]
    )
    # Assert
    assert b1_branch
    assert unconditional_csp, "CSP must be served on B1/B2 as well as B3"
    assert len(list(ConditionType)) == 3


# TEST 6
def test_6_arena_buttons_size_and_contrast() -> None:
    # Arrange
    Arena = _load_arena_class()
    # Act
    arena = Arena.__new__(Arena)
    # minimal headless init via __init__ with fake tkinter
    Arena.__init__(arena)
    # Assert
    assert arena.root._config.get("geometry") == "600x520"
    for btn in (arena.pause_btn, arena.restart_btn):
        assert btn._config.get("highlightcolor") == "#FFB703"
    assert arena.legend_frame is not arena.hud


# TEST 7
def test_7_arena_space_no_jump_when_button_focused() -> None:
    # Arrange
    Arena = _load_arena_class()
    Arena.__init__(arena := Arena.__new__(Arena))
    arena.root.focus_get = lambda: arena.pause_btn  # type: ignore[method-assign]
    arena.inputs.buffered_action = None
    # Act
    arena._tk_key_down(types.SimpleNamespace(keysym="space"))
    # Assert
    assert arena.inputs.buffered_action is None


# TEST 8
def test_8_arena_announcements_discrete() -> None:
    # Arrange
    Arena = _load_arena_class()
    Arena.__init__(arena := Arena.__new__(Arena))
    # Act
    arena.toggle_pause()
    first = arena.hud_announcement._config.get("text", "")
    arena.restart()
    second = arena.hud_announcement._config.get("text", "")
    # Assert
    assert first == "Simulation paused"
    assert second == "Game restarted. Playing."
    assert not second.startswith(first)
    assert getattr(arena, "last_accessible_announcement", None) == second


# TEST 9
def test_9_arena_no_win_at_10s_score_zero() -> None:
    # Arrange
    Arena = _load_arena_class()
    Arena.__init__(arena := Arena.__new__(Arena))
    arena.score = 0
    arena.challenge_time = 9.99
    arena.state = "playing"
    # Act
    arena.update_simulation(0.02)
    # Assert
    assert arena.state != "win"


# TEST 10
def test_10_arena_wins_at_10s_score_positive() -> None:
    # Arrange
    Arena = _load_arena_class()
    Arena.__init__(arena := Arena.__new__(Arena))
    arena.score = 100
    arena.challenge_time = 9.99
    arena.state = "playing"
    # Act
    arena.update_simulation(0.02)
    # Assert
    assert arena.state == "win"


# TEST 11
def test_11_facade_attach_selector_dispatch() -> None:
    # Arrange
    from taketurn.facades.window_facade import WindowFacade

    facade = WindowFacade.__new__(WindowFacade)
    # Act
    with mock.patch.object(WindowFacade, "attach_window", return_value="sess-1") as m:
        sid = WindowFacade.attach(facade, title_contains="Calculator")
    # Assert
    assert sid == "sess-1"
    assert m.call_args is not None and m.call_args[1].get("title_contains") == "Calculator"


# TEST 12
def test_12_facade_attach_legacy_positional() -> None:
    # Arrange
    from taketurn.facades.window_facade import WindowFacade

    facade = WindowFacade.__new__(WindowFacade)
    fake_adapter = mock.MagicMock()
    facade._tt = mock.MagicMock()
    facade._tt._sessions.attach.return_value = "sess-9"
    facade._tt._window_registries = {}
    facade._attached_handles = {}
    # Act
    sid = facade.attach("win32", 1234, "0x1", fake_adapter)
    # Assert
    assert sid == "sess-9"


# TEST 13
def test_13_error_envelope_recovery_hint() -> None:
    # Arrange
    from taketurn.errors import WindowNotFoundError
    from taketurn.window.models import WindowSelector

    err = WindowNotFoundError(selector=WindowSelector(title_contains="Nonexistent"))
    # Act
    payload = err.envelope()
    # Assert
    assert "code" in payload and "message" in payload
    assert "recovery_hint" in payload and len(str(payload["recovery_hint"])) > 0


# TEST 14
def test_14_matrix_cli_help_strings() -> None:
    # Arrange
    import ast

    src = Path("tools/run_lifecycle_matrix.py").read_text(encoding="utf-8")
    # Act
    tree = ast.parse(src)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    adds = [c for c in calls if isinstance(c.func, ast.Attribute) and c.func.attr == "add_argument"]
    # Assert: every add_argument has a non-empty help= keyword
    assert adds, "no argparse flags found"
    for c in adds:
        helps = [k for k in c.keywords if k.arg == "help"]
        assert helps, "argparse flag missing help= string"
        val = helps[0].value
        assert isinstance(val, ast.Constant) and isinstance(val.value, str) and val.value.strip()
    assert "sys.stderr" in src, "matrix must emit row progress to stderr"


# Test Area 6 README checks
def test_readme_quickstart_short_path() -> None:
    # Arrange
    text = Path("README.md").read_text(encoding="utf-8")
    # Act: quickstart uses high-level selector attach
    # Assert
    assert "attach(title_contains=" in text or "attach_window" in text
    # Updated for 1.0.0 README rewrite (commit ea37cb3): examples are linked by absolute https URLs.
    assert (
        "workflow_9" in text
        and "https://github.com/FavurDev/taketurn/blob/main/examples/workflow_9_ttic_reference.py"
        in text
    )


def test_readme_examples_intent_grouping() -> None:
    # Arrange
    text = Path("README.md").read_text(encoding="utf-8").lower()
    # Act / Assert: intent categories present
    assert "replay" in text and "instrument" in text
    assert "record" in text or "capture" in text
