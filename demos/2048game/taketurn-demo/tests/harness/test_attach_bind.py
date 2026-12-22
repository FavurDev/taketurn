"""Live GUI attach and instrument-bind tests (Sub-suite 5, AC-5)."""

from __future__ import annotations

import psutil
import pytest
import taketurn

from harness import GameProcess, InstrumentBinding

pytestmark = pytest.mark.gui


def test_attached_finds_single_game_window(
    turn: taketurn.TakeTurn,
    game: GameProcess,
    attached: str,
) -> None:
    """The ``attached`` fixture binds to the single ``Favur 2048`` window for ``game.pid``."""
    # Arrange
    pids = [game.pid]
    try:
        pids.extend(child.pid for child in psutil.Process(game.pid).children(recursive=True))
    except psutil.Error:
        pass
    # Act
    windows = [
        win
        for pid in pids
        for win in turn.window.find_windows(title_contains="Favur 2048", process_id=pid)
    ]
    # Assert
    assert isinstance(attached, str)
    assert len(attached) > 0
    assert len(windows) == 1


@pytest.mark.parametrize(
    "instrumented",
    ["mcp", "ttic"],
    indirect=True,
    ids=["mcp", "ttic"],
)
def test_instrumented_binds_and_calls_get_state(
    turn: taketurn.TakeTurn,
    instrumented: tuple[str, InstrumentBinding],
) -> None:
    """Both MCP and TTIC bindings succeed and serve ``get_state`` with explicit IDs."""
    # Arrange
    session_id, binding = instrumented
    # Act
    result = turn.instrument.call(
        session_id,
        "get_state",
        {},
        instrument=binding.instrument_id,
    )
    # Assert
    assert binding.session_id == session_id
    assert binding.instrument_id in ("mcp", "ttic")
    assert result is not None
    assert not getattr(result, "is_error", False)


def _client_origin_via_client_to_screen(hwnd: int) -> tuple[int, int] | None:
    """Return ``ClientToScreen(hwnd, (0, 0))`` or ``None`` if Win32 is unavailable."""
    import ctypes
    from ctypes import wintypes

    class _Point(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except (AttributeError, OSError):
        return None

    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.ClientToScreen.restype = wintypes.BOOL

    pt = _Point(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return (int(pt.x), int(pt.y))


def _window_and_client_rects_via_window_info(
    hwnd: int,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]] | None:
    """Return ``(rcWindow, rcClient)`` from Win32 ``GetWindowInfo`` or ``None``."""
    import ctypes
    from ctypes import wintypes

    class _Rect(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    class _WindowInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcWindow", _Rect),
            ("rcClient", _Rect),
            ("dwStyle", wintypes.DWORD),
            ("dwExStyle", wintypes.DWORD),
            ("dwWindowStatus", wintypes.DWORD),
            ("cxWindowBorders", wintypes.UINT),
            ("cyWindowBorders", wintypes.UINT),
            ("atomWindowType", wintypes.ATOM),
            ("wCreatorVersion", wintypes.WORD),
        ]

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except (AttributeError, OSError):
        return None

    user32.GetWindowInfo.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.GetWindowInfo.restype = wintypes.BOOL

    info = _WindowInfo()
    info.cbSize = ctypes.sizeof(_WindowInfo)
    if not user32.GetWindowInfo(hwnd, ctypes.byref(info)):
        return None
    win_rect = (
        int(info.rcWindow.left),
        int(info.rcWindow.top),
        int(info.rcWindow.right),
        int(info.rcWindow.bottom),
    )
    client_rect = (
        int(info.rcClient.left),
        int(info.rcClient.top),
        int(info.rcClient.right),
        int(info.rcClient.bottom),
    )
    return win_rect, client_rect


def test_enumerated_title_and_client_origin_match_bounds(
    turn: taketurn.TakeTurn,
    game: GameProcess,
    attached: str,
) -> None:
    """Launched game enumerates as exact ``Favur 2048`` and its client origin matches bounds."""
    # Arrange
    pids = [game.pid]
    try:
        pids.extend(child.pid for child in psutil.Process(game.pid).children(recursive=True))
    except psutil.Error:
        pass

    # Act
    windows = [
        win
        for pid in pids
        for win in turn.window.find_windows(title_contains="Favur 2048", process_id=pid)
    ]
    assert len(windows) == 1, f"Expected 1 game window, found {len(windows)}"
    window = windows[0]
    hwnd = int(window.handle)
    client_bounds = turn.window.bounds(attached)
    origin = _client_origin_via_client_to_screen(hwnd)
    rects = _window_and_client_rects_via_window_info(hwnd)

    # Assert
    assert window.title == "Favur 2048"
    assert client_bounds.x == 0
    assert client_bounds.y == 0
    assert client_bounds.width > 0
    assert client_bounds.height > 0
    assert origin is not None
    assert rects is not None
    win_rect, client_rect = rects
    independent_origin = (client_rect[0], client_rect[1])
    assert origin == independent_origin
    assert client_bounds.width == client_rect[2] - client_rect[0]
    assert client_bounds.height == client_rect[3] - client_rect[1]
    assert origin[0] >= win_rect[0]
    assert origin[1] >= win_rect[1]
    assert origin[0] + client_bounds.width <= win_rect[2]
    assert origin[1] + client_bounds.height <= win_rect[3]
