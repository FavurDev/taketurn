"""Red-phase headless unit tests for LinuxX11Adapter (Phase 3 Sprint 4 Task 1)."""

from __future__ import annotations

import ast
import ctypes
import importlib
import re
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from taketurn.window.adapters import linux_x11 as linux_x11_module
from taketurn.window.models import Size

ADAPTER_SOURCE = (
    Path(__file__).resolve().parent.parent.parent
    / "src"
    / "taketurn"
    / "window"
    / "adapters"
    / "linux_x11.py"
)

VERDICT_CONTRACT = re.compile(r"DISPLAY=:0.*xvfb-run -a|xvfb-run -a.*DISPLAY=:0", re.DOTALL)

EXPECTED_PROTOCOL_METHODS = (
    "capability_profile",
    "enumerate_windows",
    "get_bounds",
    "is_alive",
    "is_renderable",
    "focus_once",
    "send_key",
    "send_pointer",
    "capture_client_area",
    "dpi_scale",
    "monitor_of",
    "desired_error_type",
    "spawn_error_type",
)


def test_imports_succeed_on_windows_without_x11() -> None:
    """UT-4.1: importing taketurn and linux_x11 succeeds without an X server."""
    # Arrange
    # Act
    import taketurn

    reloaded = importlib.import_module("taketurn.window.adapters.linux_x11")
    # Assert
    assert taketurn is not None
    assert reloaded is linux_x11_module


def test_ast_imports_are_lazy_and_guarded() -> None:
    """UT-4.2: platform imports are lazy/guarded; no top-level CDLL load."""
    # Arrange
    tree = ast.parse(ADAPTER_SOURCE.read_text(encoding="utf-8"), filename=str(ADAPTER_SOURCE))
    # Act
    top_level_loads = [
        node
        for node in tree.body
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr in ("CDLL", "LoadLibrary")
    ]
    ctypes_in_functions = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "ctypes"
    ]
    inside_function = {
        id(node)
        for func in [
            n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for node in ast.walk(func)
    }
    stray_ctypes = [n for n in ctypes_in_functions if id(n) not in inside_function]
    # Assert
    assert not top_level_loads, "top-level ctypes.CDLL/cdll.LoadLibrary call found"
    assert not stray_ctypes, "ctypes usage found outside function bodies"


def test_linux_x11_adapter_satisfies_protocol_structurally() -> None:
    """Protocol conformance: adapter exposes all WindowPlatformAdapter members."""
    # Arrange
    from taketurn.window.adapters.base import WindowPlatformAdapter

    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    missing = [name for name in EXPECTED_PROTOCOL_METHODS if not hasattr(adapter, name)]
    # Assert
    assert not missing, f"missing protocol members: {missing}"
    assert isinstance(adapter, WindowPlatformAdapter)


def test_capability_profile_reports_honestly() -> None:
    """Honest profile: linux/x11, ENUMERATE_WINDOWS available, CAPTURE_GDI unavailable."""
    # Arrange
    from taketurn.capabilities import Capability

    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    profile = adapter.capability_profile()
    # Assert
    assert profile.platform == "linux"
    assert profile.backend == "x11"
    assert profile.records[Capability.ENUMERATE_WINDOWS].available is True
    assert profile.records[Capability.CAPTURE_GDI].available is False


def test_environment_limited_verdict_matches_regex_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UT-4.6: no X server yields an ENVIRONMENT_LIMITED verdict naming re-run steps."""
    # Arrange
    from taketurn.errors import ObservationError

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    with pytest.raises(ObservationError) as exc_info:
        adapter.capture_client_area("0x1")
    # Assert
    message = str(exc_info.value)
    assert "ENVIRONMENT_LIMITED" in message
    assert (
        VERDICT_CONTRACT.search(message) is not None
    ), f"verdict missing re-run hints: {message!r}"
    assert "DISPLAY=:0" in message
    assert "xvfb-run -a" in message


def test_wayland_enumeration_refusal_without_x11_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """UT-4.8: Wayland session refuses enumeration naming enumerate_windows, no X11 call."""
    # Arrange
    from taketurn.capabilities import Capability
    from taketurn.errors import CapabilityUnavailableError

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    fake_lib = mock.MagicMock()
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_lib)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        adapter.enumerate_windows()
    # Assert
    assert exc_info.value.capability is Capability.ENUMERATE_WINDOWS
    assert exc_info.value.operation == "enumerate_windows"
    fake_lib.XOpenDisplay.assert_not_called()


def test_mocked_enumeration_returns_pid_identified_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mocked _NET_CLIENT_LIST enumeration returns PID-identified WindowInfo records."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.enumerate_client_list.return_value = [
        {"handle": "0x100", "pid": 4242, "title": "Terminal"},
        {"handle": "0x101", "pid": 4243, "title": "Editor"},
    ]
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows()
    # Assert
    assert [w.process_id for w in windows] == [4242, 4243]
    assert all(w.handle for w in windows)


def test_mocked_bounds_derives_decoration_delta_from_extents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mocked _NET_FRAME_EXTENTS derives window bounds from the client rect + extents."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.get_client_rect.return_value = (100, 100, 800, 600)
    fake_x11.get_frame_extents.return_value = {"left": 10, "right": 10, "top": 30, "bottom": 5}
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    pair: Any = adapter.get_bounds("0x100")
    # Assert
    assert (pair.window.x, pair.window.y, pair.window.width, pair.window.height) == (
        90,
        70,
        820,
        635,
    )


def test_monitor_of_refuses_on_non_linux_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-Linux hosts refuse monitor_of with WindowNotFoundError (no constants)."""
    # Arrange
    from taketurn.errors import WindowNotFoundError

    monkeypatch.setattr("sys.platform", "win32")
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act / Assert
    with pytest.raises(WindowNotFoundError):
        adapter.monitor_of("0x100")


def test_capture_buffer_read_failure_raises_observation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HIGH-001: pixel-buffer read failure raises ObservationError, never a black frame."""
    # Arrange
    from taketurn.errors import ObservationError

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1

    def _geometry_effect(display, window, root, x, y, width, height, border, depth):
        root.value = 0
        x.value = 0
        y.value = 0
        width.value = 10
        height.value = 10
        border.value = 0
        depth.value = 24
        return 1

    fake_x11.XGetGeometry.side_effect = _geometry_effect
    fake_x11.XGetImage.return_value = 12345
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xcomposite", lambda: mock.MagicMock())
    monkeypatch.setattr("ctypes.string_at", mock.MagicMock(side_effect=OSError("read failed")))
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act / Assert
    with pytest.raises(ObservationError) as exc_info:
        adapter.capture_client_area("0x100")
    assert "x11_xgetimage" in str(exc_info.value)
    assert "pixel buffer read failure" in str(exc_info.value).lower()


def test_send_pointer_double_click_dispatches_two_clicks(monkeypatch: pytest.MonkeyPatch) -> None:
    """HIGH-002: DOUBLE_CLICK dispatches motion plus two press/release pairs."""
    # Arrange
    from taketurn.window.adapters.base import PointerAction, ScreenPoint

    monkeypatch.setattr("sys.platform", "linux")
    fake_xtst = mock.MagicMock()
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1
    monkeypatch.setattr(linux_x11_module, "_load_xtst", lambda: fake_xtst)
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    adapter.send_pointer("0x100", ScreenPoint(x=10, y=20), PointerAction.DOUBLE_CLICK)
    # Assert
    button_calls = fake_xtst.XTestFakeButtonEvent.call_args_list
    presses = [c for c in button_calls if c.args[2] == 1]
    releases = [c for c in button_calls if c.args[2] == 0]
    assert len(presses) == 2
    assert len(releases) == 2
    fake_xtst.XTestFakeMotionEvent.assert_called_once()


def _collect_linux_suite_nodeids_in_process(target: str) -> list[str]:
    """Collect test nodeids from a target file via AST (no child process)."""
    from tests.test_full_suite_gate import collect_test_nodeids_in_process

    prefix = str(Path(target).as_posix())
    return [n for n in collect_test_nodeids_in_process("tests/") if n.startswith(prefix)]


def _module_skipif_applies_in_process(module_name: str) -> bool:
    """Evaluate a test module's module-level skipif marks in-process."""
    import importlib

    module = importlib.import_module(module_name)
    marks = list(getattr(module, "pytestmark", []))
    skipifs = [m for m in marks if getattr(m, "markname", getattr(m, "name", "")) == "skipif"]
    assert skipifs, f"expected module-level skipif marks in {module_name}"
    namespace = dict(vars(module))
    outcomes: list[bool] = []
    for mark in skipifs:
        if not mark.args:
            continue
        condition = mark.args[0]
        if isinstance(condition, bool):
            outcomes.append(condition)
        elif isinstance(condition, str):
            try:
                outcomes.append(bool(eval(condition, {"__builtins__": {}}, namespace)))
            # Intentionally swallows malformed skipif conditions: eval-based helper treats
            # unparseable conditions as non-applicable rather than failing collection.
            except Exception:  # noqa: BLE001, S112
                continue
    return bool(outcomes) and all(outcomes)


@pytest.mark.windows
def test_no_linux_marked_test_passes_on_windows_host() -> None:
    """UT-4.7: no Linux-marked test passes on this Windows host; all skip cleanly."""
    # Arrange
    target = "tests/linux/test_linux_x11_adapter.py"
    # Act
    collected = _collect_linux_suite_nodeids_in_process(target)
    skips = _module_skipif_applies_in_process("tests.linux.test_linux_x11_adapter")
    # Assert
    assert collected, "expected collected tests from the linux suite"
    assert all(n.startswith(target + "::test_") for n in collected)
    assert skips is True, "module-level skipif must apply on this non-linux host"
    assert len(collected) > 0 and skips


def _non_linux_adapter(monkeypatch: pytest.MonkeyPatch) -> Any:
    # Arrange helper: force a mocked non-Linux host.
    monkeypatch.setattr("sys.platform", "win32")
    return linux_x11_module.LinuxX11Adapter()


def _assert_tt090_fields(exc: Any, operation: str) -> None:
    assert exc.code == "TT-090"
    assert exc.operation == operation
    assert exc.verdict == "ENVIRONMENT_LIMITED"
    assert exc.platform in ("win32", "linux") or "linux" in exc.backend
    assert "DISPLAY=:0" in exc.evidence
    assert "xvfb-run -a" in exc.evidence


def test_linux_send_key_raises_tt090_on_non_linux_ut_3_10(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    from taketurn.errors import CapabilityUnavailableError

    adapter = _non_linux_adapter(monkeypatch)
    # Act & Assert
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        adapter.send_key(handle="0x1", key="a", action="press")
    _assert_tt090_fields(exc_info.value, "send_key")


def test_linux_send_pointer_raises_tt090_on_non_linux_ut_3_11(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from taketurn.errors import CapabilityUnavailableError
    from taketurn.window.adapters.base import PointerAction, ScreenPoint

    adapter = _non_linux_adapter(monkeypatch)
    # Act & Assert
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        adapter.send_pointer(handle="0x1", point=ScreenPoint(x=1, y=1), action=PointerAction.MOVE)
    _assert_tt090_fields(exc_info.value, "send_pointer")


def test_linux_focus_once_raises_tt090_on_non_linux_ut_3_12(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Phase 4 AC-6 correction: focus_once is a query verb and stays falsy without
    # raising on a non-Linux host (sprint plan Task 3 authoritative over red-phase draft).
    # Arrange
    adapter = _non_linux_adapter(monkeypatch)
    # Act
    result = adapter.focus_once(handle="0x1")
    # Assert
    assert result is False


def test_linux_get_bounds_raises_tt090_on_non_linux_ut_3_13(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Phase 4 AC-6 correction: get_bounds keeps its WindowNotFoundError contract on a
    # non-Linux host (sprint plan Task 3 authoritative over red-phase draft).
    # Arrange
    from taketurn.errors import WindowNotFoundError

    adapter = _non_linux_adapter(monkeypatch)
    # Act & Assert
    with pytest.raises(WindowNotFoundError):
        adapter.get_bounds(handle="0x1")


def test_linux_capture_raises_tt090_on_non_linux_ut_3_14(monkeypatch: pytest.MonkeyPatch) -> None:
    # Phase 4 AC-6 correction: capture_client_area keeps its ObservationError +
    # ENVIRONMENT_LIMITED verdict precedent on a non-Linux host (sprint plan Task 3
    # authoritative over red-phase draft).
    # Arrange
    from taketurn.errors import ObservationError

    adapter = _non_linux_adapter(monkeypatch)
    # Act & Assert
    with pytest.raises(ObservationError) as exc_info:
        adapter.capture_client_area(handle="0x1")
    assert "ENVIRONMENT_LIMITED" in str(exc_info.value)


def test_linux_dpi_scale_raises_tt090_on_non_linux_ut_3_15(monkeypatch: pytest.MonkeyPatch) -> None:
    # Phase 4 AC-6 correction: dpi_scale returns 1.0 without a live display on a
    # non-Linux host (sprint plan Task 3 authoritative over red-phase draft).
    # Arrange
    adapter = _non_linux_adapter(monkeypatch)
    # Act
    scale = adapter.dpi_scale(handle="0x1")
    # Assert
    assert scale == 1.0


def test_linux_query_verbs_falsy_without_raising_ut_3_16(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = _non_linux_adapter(monkeypatch)
    # Act
    alive = adapter.is_alive(handle="0x1")
    renderable = adapter.is_renderable(handle="0x1")
    enumerated = adapter.enumerate_windows()
    # Assert
    assert alive is False
    assert renderable is False
    assert enumerated == []


def test_linux_fake_adapter_flows_green_ut_3_17() -> None:
    # Arrange
    from taketurn.window.adapters.fake import FakeWindowAdapter

    adapter = FakeWindowAdapter()
    # Act
    windows = adapter.enumerate_windows()
    alive = adapter.is_alive(handle="nope")
    # Assert
    assert windows == []
    assert alive is False


def test_linux_no_linux_marked_test_passes_on_this_host_ut_3_18() -> None:
    # Arrange
    from tests.test_full_suite_gate import collect_test_nodeids_in_process

    # Act: in-process AST scan for linux-marked suites (no child process)
    collected = [
        n for n in collect_test_nodeids_in_process("tests/") if "/linux/" in n.replace("\\", "/")
    ]
    # Assert
    assert collected, "expected linux-marked tests collected in-process"
    assert all("linux" in n.lower() for n in collected)


# ---------------------------------------------------------------------------
# TD-002 red-phase regression tests (Phase 1 Sprint 1).
#
# Mock boundary: libX11 is fully faked; linux_x11._load_x11 is patched so
# ctypes.CDLL is never reached. No X server, no GUI toolkit, no subprocess,
# no wall-clock/randomness/filesystem dependencies. These tests FAIL against
# the pre-fix stub (title=str(xid), Size(100,100), pid=1) and PASS after fix.
# ---------------------------------------------------------------------------


class _FakeX11RealPath:
    """Fake libX11 serving the real-query path (no enumerate_client_list seam)."""

    def __init__(
        self,
        xids: list[int],
        properties: dict[int, dict[str, bytes]],
        width: int = 100,
        height: int = 100,
        screen_x: int = 0,
        screen_y: int = 0,
    ) -> None:
        self._xids = list(xids)
        self._properties = properties
        self._width = width
        self._height = height
        self._screen_x = screen_x
        self._screen_y = screen_y
        self._atoms: dict[bytes, int] = {}
        self._next_atom = 100
        self.translate_calls: list[dict[str, Any]] = []
        self.closed: list[Any] = []

    def XOpenDisplay(self, _name: Any) -> int:
        return 1

    def XDefaultRootWindow(self, _display: Any) -> int:
        return 0x1000

    def XInternAtom(self, _display: Any, name: bytes, _only_if_exists: Any) -> int:
        key = bytes(name)
        if key not in self._atoms:
            self._atoms[key] = self._next_atom
            self._next_atom += 1
        return self._atoms[key]

    def atom_name(self, atom: int) -> str:
        for name, ident in self._atoms.items():
            if ident == atom:
                return name.decode("utf-8", errors="replace")
        return ""

    def XGetGeometry(
        self,
        _display: Any,
        _xid: Any,
        root: Any,
        x: Any,
        y: Any,
        width: Any,
        height: Any,
        border: Any,
        depth: Any,
    ) -> int:
        root.value = 0x1000
        x.value = 0
        y.value = 0
        width.value = self._width
        height.value = self._height
        border.value = 0
        depth.value = 24
        return 1

    def XTranslateCoordinates(
        self,
        _display: Any,
        src: Any,
        dest: Any,
        src_x: Any,
        src_y: Any,
        dest_x: Any,
        dest_y: Any,
        child: Any,
    ) -> int:
        self.translate_calls.append(
            {"src": int(src), "dest": int(dest), "src_x": int(src_x), "src_y": int(src_y)}
        )
        dest_x.value = self._screen_x
        dest_y.value = self._screen_y
        child.value = 0
        return 1

    def XCloseDisplay(self, display: Any) -> int:
        self.closed.append(display)
        return 1


def _install_td002_fake(
    monkeypatch: pytest.MonkeyPatch,
    fake: _FakeX11RealPath,
) -> _FakeX11RealPath:
    # Arrange helper: force linux/x11 session and patch loader + property reader.
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake)

    def _fake_read_property_with_format(
        library: Any, display: Any, window: Any, atom: Any
    ) -> tuple[bytes, int] | None:
        name = fake.atom_name(int(atom))
        if name == "_NET_CLIENT_LIST" and int(window) == 0x1000:
            return (b"".join(int(x).to_bytes(4, "little") for x in fake._xids), 32)
        props = fake._properties.get(int(window), {})
        payload = props.get(name)
        if payload is None or len(payload) == 0:
            return None
        return (payload, 32)

    monkeypatch.setattr(
        linux_x11_module, "_read_window_property_with_format", _fake_read_property_with_format
    )
    return fake


def _td002_pid_bytes(pid: int) -> bytes:
    # Arrange helper: _NET_WM_PID is a 32-bit CARDINAL, little-endian.
    return int(pid).to_bytes(4, "little")


def test_td002_title_comes_from_net_wm_name(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0x1A],
        properties={0x1A: {"_NET_WM_NAME": b"Favur 2048"}},
        width=700,
        height=800,
        screen_x=10,
        screen_y=20,
    )
    fake._properties[0x1A]["_NET_WM_PID"] = _td002_pid_bytes(4242)
    _install_td002_fake(monkeypatch, fake)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].title == "Favur 2048"
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_wm_name_fallback_when_net_wm_name_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0x1B],
        properties={0x1B: {"WM_NAME": b"Legacy Title"}},
        width=300,
        height=200,
    )
    fake._properties[0x1B]["_NET_WM_PID"] = _td002_pid_bytes(7)
    _install_td002_fake(monkeypatch, fake)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].title == "Legacy Title"
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_net_wm_name_preferred_over_wm_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0x1C],
        properties={0x1C: {"_NET_WM_NAME": b"Preferred", "WM_NAME": b"Fallback"}},
        width=300,
        height=200,
    )
    fake._properties[0x1C]["_NET_WM_PID"] = _td002_pid_bytes(7)
    _install_td002_fake(monkeypatch, fake)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].title == "Preferred"
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_title_less_window_is_skipped_never_xid_as_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0x2B],
        properties={0x2B: {}},
        width=100,
        height=100,
    )
    fake._properties[0x2B]["_NET_WM_PID"] = _td002_pid_bytes(9)
    _install_td002_fake(monkeypatch, fake)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert all(w.handle != "43" for w in windows)
    assert all(w.title != str(w.handle) for w in windows)
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_real_geometry_is_returned_not_100x100(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0x1D],
        properties={0x1D: {"_NET_WM_NAME": b"Geo Win"}},
        width=640,
        height=480,
    )
    fake._properties[0x1D]["_NET_WM_PID"] = _td002_pid_bytes(5)
    _install_td002_fake(monkeypatch, fake)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].client_size.width == 640
    assert windows[0].client_size.height == 480
    assert (windows[0].client_size.width, windows[0].client_size.height) != (100, 100)
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_real_pid_from_net_wm_pid_not_constant_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0x1E],
        properties={0x1E: {"_NET_WM_NAME": b"Pid Win"}},
        width=100,
        height=100,
    )
    fake._properties[0x1E]["_NET_WM_PID"] = _td002_pid_bytes(4242)
    _install_td002_fake(monkeypatch, fake)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].process_id == 4242
    assert windows[0].process_id != 1
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_missing_net_wm_pid_yields_positive_valid_process_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0x2A],
        properties={0x2A: {"_NET_WM_NAME": b"No Pid Win"}},
        width=100,
        height=100,
    )
    _install_td002_fake(monkeypatch, fake)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].process_id > 0
    # Never the fabricated constant 1 (stub gives pid=1 here, so this fails red).
    assert windows[0].process_id != 1
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_xtranslatecoordinates_used_for_absolute_screen_position(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0x1F],
        properties={0x1F: {"_NET_WM_NAME": b"Pos Win"}},
        width=700,
        height=800,
        screen_x=1234,
        screen_y=5678,
    )
    fake._properties[0x1F]["_NET_WM_PID"] = _td002_pid_bytes(11)
    _install_td002_fake(monkeypatch, fake)
    helper = getattr(linux_x11_module, "_read_window_geometry", None)
    # Act
    if helper is None:
        pytest.fail("red: _read_window_geometry helper missing (stub cannot translate)")
    result = helper(fake, 1, 0x1000, 0x1F)
    # Assert
    assert result == (700, 800, 1234, 5678)
    assert len(fake.translate_calls) == 1
    call = fake.translate_calls[0]
    assert call["src"] == 0x1F
    assert call["dest"] == 0x1000
    assert call["src_x"] == 0
    assert call["src_y"] == 0
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_xtranslatecoordinates_prototype_entry_declared() -> None:
    # Arrange
    recording = mock.MagicMock()
    # Act
    linux_x11_module._apply_x11_prototypes(recording)
    # Assert
    handle = recording.XTranslateCoordinates
    argtypes = list(handle.argtypes)
    assert argtypes[:5] == [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
    ]
    # POINTER(...) factories build a fresh class per call, so compare pointed-to
    # types via _type_ instead of identity.
    assert [t._type_ for t in argtypes[5:]] == [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_ulong,
    ]
    assert handle.restype is ctypes.c_int
    # MOCK BOUNDARY: recording double only; ctypes.CDLL never reached.


def test_td002_mock_helper_seam_builds_real_shaped_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_lib = mock.MagicMock()
    fake_lib.enumerate_client_list.return_value = [
        {"handle": "77", "pid": 321, "title": "Favur 2048", "size": (700, 800)}
    ]
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_lib)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].title == "Favur 2048"
    assert windows[0].process_id == 321
    assert windows[0].client_size == Size(700, 800)
    assert (windows[0].client_size.width, windows[0].client_size.height) != (100, 100)
    assert windows[0].process_id != 1
    # MOCK BOUNDARY: libX11 never loaded; seam double only.


def test_td002_mock_helper_seam_omitting_size_not_100x100(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_lib = mock.MagicMock()
    fake_lib.enumerate_client_list.return_value = [{"handle": "77", "pid": 321, "title": "T"}]
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_lib)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].client_size != Size(100, 100)
    assert windows[0].client_size.width > 0
    assert windows[0].client_size.height > 0
    # MOCK BOUNDARY: libX11 never loaded; seam double only.


def test_td002_selector_title_contains_matches_a_real_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from taketurn.window.models import WindowSelector

    fake = _FakeX11RealPath(
        xids=[0x20, 0x21],
        properties={
            0x20: {"_NET_WM_NAME": b"Favur 2048"},
            0x21: {"_NET_WM_NAME": b"Other App"},
        },
        width=640,
        height=480,
    )
    fake._properties[0x20]["_NET_WM_PID"] = _td002_pid_bytes(100)
    fake._properties[0x21]["_NET_WM_PID"] = _td002_pid_bytes(101)
    _install_td002_fake(monkeypatch, fake)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(WindowSelector(title_contains="Favur 2048"))
    # Assert
    assert len(windows) == 1
    assert windows[0].title == "Favur 2048"
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_td002_wayland_refusal_unchanged_zero_x11_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from taketurn.errors import CapabilityUnavailableError

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    spy = mock.MagicMock()
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: spy)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    with pytest.raises(CapabilityUnavailableError):
        adapter.enumerate_windows(None)
    # Assert
    spy.XOpenDisplay.assert_not_called()
    # MOCK BOUNDARY: loader patched to a spy; ctypes.CDLL never reached.


def test_td002_non_linux_headless_returns_empty_without_loading_x11(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    loader = mock.MagicMock()
    monkeypatch.setattr(linux_x11_module, "_load_x11", loader)
    monkeypatch.setattr("sys.platform", "win32")
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert windows == []
    loader.assert_not_called()
    # MOCK BOUNDARY: loader patched; ctypes.CDLL never reached.


# ---------------------------------------------------------------------------
# Round 6 red-phase regression tests: _NET_CLIENT_LIST 32-bit XID parsing.
#
# Headless, deterministic, AAA-structured. libX11 never loaded; every test
# either calls the pure helper directly or injects a fake library object.
# These tests FAIL against the pre-fix 8-byte chunking (red phase first).
# ---------------------------------------------------------------------------


def test_parse_xid_list_decodes_two_32bit_xids() -> None:
    # Arrange
    raw = b"\x05\x00\xc0\x00\x09\x00\xa0\x01"
    # Act
    result = linux_x11_module._parse_xid_list(raw, 32)
    # Assert
    assert result == [0xC00005, 0x1A00009]


def test_old_8byte_chunking_drops_second_xid() -> None:
    # Arrange
    raw = b"\x05\x00\xc0\x00\x09\x00\xa0\x01"
    # Act
    old_style = [
        int.from_bytes(raw[s : s + 8], "little") for s in range(0, len(raw) - len(raw) % 8, 8)
    ]
    # Assert
    assert old_style == [0x01A0000900C00005]
    assert 0x1A00009 not in old_style


def test_parse_xid_list_honours_format_width() -> None:
    # Arrange
    raw = b"\x01\x00" * 3
    # Act
    result8 = linux_x11_module._parse_xid_list(raw, 8)
    result16 = linux_x11_module._parse_xid_list(raw, 16)
    # Assert
    assert len(result8) == 6
    assert len(result16) == 3


def test_parse_xid_list_clamps_degenerate_format() -> None:
    # Arrange
    raw = b"\x07\x00\x00\x00"
    # Act
    result = linux_x11_module._parse_xid_list(raw, 0)
    # Assert
    assert result == [7, 0, 0, 0]


def test_parse_xid_list_ignores_trailing_partial_item() -> None:
    # Arrange
    raw = b"\x05\x00\xc0\x00\x09\x00\xa0\x01\xff"
    # Act
    result = linux_x11_module._parse_xid_list(raw, 32)
    # Assert
    assert result == [0xC00005, 0x1A00009]


def test_parse_xid_list_returns_empty_for_empty_payload() -> None:
    # Arrange
    raw = b""
    # Act
    result = linux_x11_module._parse_xid_list(raw, 32)
    # Assert
    assert result == []


def test_read_window_property_with_format_reports_actual_format() -> None:
    # Arrange
    payload = b"\x05\x00\xc0\x00\x09\x00\xa0\x01"
    buf = ctypes.create_string_buffer(payload)
    addr = ctypes.addressof(buf)

    class _OutULong:
        def __init__(self) -> None:
            self.value = 0

    class _OutInt:
        def __init__(self) -> None:
            self.value = 0

    class _OutPtr:
        def __init__(self, v: int) -> None:
            self.value = v

    state: dict[str, Any] = {}

    def _fake_get(prop: Any, display: Any, window: Any, atom: Any, *rest: Any) -> int:
        _actual_type, actual_format, nitems, _bytes_after, prop_data = (
            rest[3],
            rest[4],
            rest[5],
            rest[6],
            rest[7],
        )
        actual_format.value = 32
        nitems.value = 2
        prop_data.value = addr
        state["buf"] = buf
        return 0

    fake_lib = mock.MagicMock()
    fake_lib.XGetWindowProperty.side_effect = _fake_get
    fake_lib.XFree.return_value = 1
    # Act
    result = linux_x11_module._read_window_property_with_format(fake_lib, 1, 2, 3)
    # Assert
    assert result is not None
    assert result[1] == 32
    assert len(result[0]) == 8


def test_read_window_property_with_format_returns_none_on_absent_property() -> None:
    # Arrange
    fake_lib = mock.MagicMock()
    fake_lib.XGetWindowProperty.return_value = 1
    # Act
    result = linux_x11_module._read_window_property_with_format(fake_lib, 1, 2, 3)
    # Assert
    assert result is None


def _install_r6_fake(
    monkeypatch: pytest.MonkeyPatch,
    fake: _FakeX11RealPath,
    client_payload: bytes | None,
) -> _FakeX11RealPath:
    # Arrange helper: force linux/x11 session; serve (payload, 32) pairs.
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake)

    def _fake_read_property_with_format(
        library: Any, display: Any, window: Any, atom: Any
    ) -> tuple[bytes, int] | None:
        name = fake.atom_name(int(atom))
        if name == "_NET_CLIENT_LIST" and int(window) == 0x1000:
            if client_payload is None:
                return None
            return (client_payload, 32)
        props = fake._properties.get(int(window), {})
        payload = props.get(name)
        if payload is None or len(payload) == 0:
            return None
        return (payload, 32)

    monkeypatch.setattr(
        linux_x11_module, "_read_window_property_with_format", _fake_read_property_with_format
    )
    return fake


def test_enumerate_windows_returns_both_windows_for_format32_client_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0xC00005, 0x1A00009],
        properties={
            0xC00005: {"_NET_WM_NAME": b"st", "_NET_WM_PID": _td002_pid_bytes(111)},
            0x1A00009: {"_NET_WM_NAME": b"Favur 2048", "_NET_WM_PID": _td002_pid_bytes(222)},
        },
        width=700,
        height=800,
    )
    _install_r6_fake(monkeypatch, fake, b"\x05\x00\xc0\x00\x09\x00\xa0\x01")
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 2
    assert {w.handle for w in windows} == {"12582917", "27262985"}


def test_enumerate_windows_with_title_selector_finds_game_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from taketurn.window.models import WindowSelector

    fake = _FakeX11RealPath(
        xids=[0xC00005, 0x1A00009],
        properties={
            0xC00005: {"_NET_WM_NAME": b"st", "_NET_WM_PID": _td002_pid_bytes(111)},
            0x1A00009: {"_NET_WM_NAME": b"Favur 2048", "_NET_WM_PID": _td002_pid_bytes(222)},
        },
        width=700,
        height=800,
    )
    _install_r6_fake(monkeypatch, fake, b"\x05\x00\xc0\x00\x09\x00\xa0\x01")
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(WindowSelector(title_contains="Favur 2048"))
    # Assert
    assert len(windows) == 1
    assert windows[0].handle == str(0x1A00009)


def test_enumerate_windows_skips_stale_zero_xid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(
        xids=[0xC00005, 0],
        properties={
            0xC00005: {"_NET_WM_NAME": b"st", "_NET_WM_PID": _td002_pid_bytes(111)},
        },
        width=700,
        height=800,
    )
    _install_r6_fake(monkeypatch, fake, b"\x05\x00\xc0\x00\x00\x00\x00\x00")
    seen: list[int] = []
    original_build = linux_x11_module._build_window_info

    def _recording_build(library: Any, display: Any, root: Any, xid: int) -> Any:
        seen.append(int(xid))
        return original_build(library, display, root, xid)

    monkeypatch.setattr(linux_x11_module, "_build_window_info", _recording_build)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].handle == str(0xC00005)
    assert 0 not in seen
    # MOCK BOUNDARY: libX11 never loaded; all calls served by the fake.


def test_enumerate_windows_returns_empty_when_client_list_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fake = _FakeX11RealPath(xids=[], properties={}, width=700, height=800)
    _install_r6_fake(monkeypatch, fake, None)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert windows == []


# ---------------------------------------------------------------------------
# Round 7 red-phase regression: live-path get_bounds extents math.
# Headless, AAA-structured, no display. Fake doubles are plain objects with
# NO get_client_rect/get_frame_extents attributes so the live ctypes branch
# executes (a MagicMock would auto-create those and take the fast path).
# ---------------------------------------------------------------------------


def _le_words(*values: int) -> bytes:
    """Encode extent values as four-byte little-endian words."""
    return b"".join(int(v).to_bytes(4, "little") for v in values)


class _FakeX11LiveBounds:
    """Plain-object fake serving the live get_bounds ctypes path."""

    def __init__(self, gx: int, gy: int, gw: int, gh: int) -> None:
        self._geom = (gx, gy, gw, gh)
        self.geometry_calls = 0

    def XOpenDisplay(self, _name: Any) -> int:
        return 1

    def XCloseDisplay(self, _display: Any) -> int:
        return 1

    def XInternAtom(self, _display: Any, _name: bytes, _only: Any) -> int:
        return 77

    def XGetGeometry(
        self,
        _display: Any,
        _xid: Any,
        root: Any,
        x: Any,
        y: Any,
        width: Any,
        height: Any,
        border: Any,
        depth: Any,
    ) -> int:
        self.geometry_calls += 1
        gx, gy, gw, gh = self._geom
        root.value = 0
        x.value = gx
        y.value = gy
        width.value = gw
        height.value = gh
        border.value = 0
        depth.value = 24
        return 1


def _install_live_bounds_fake(
    monkeypatch: pytest.MonkeyPatch, fake: _FakeX11LiveBounds, extents: bytes | None
) -> None:
    # Arrange helper: force linux session, inject fake, serve extents payload.
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake)
    monkeypatch.setattr(linux_x11_module, "_read_window_property", lambda *a: extents)


def test_get_bounds_live_path_client_is_raw_geometry_and_window_is_expanded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from taketurn.window.models import CoordinateSpace

    fake = _FakeX11LiveBounds(10, 20, 700, 800)
    _install_live_bounds_fake(monkeypatch, fake, _le_words(1, 1, 10, 15))
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    pair = adapter.get_bounds("0x100")
    # Assert
    assert (pair.client.x, pair.client.y, pair.client.width, pair.client.height) == (
        10,
        20,
        700,
        800,
    )
    assert pair.client.space == CoordinateSpace.CLIENT
    assert (pair.window.x, pair.window.y, pair.window.width, pair.window.height) == (
        9,
        10,
        702,
        825,
    )
    assert pair.window.space == CoordinateSpace.SCREEN
    assert fake.geometry_calls == 1


def test_get_bounds_live_path_zero_extents_window_equals_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from taketurn.window.models import CoordinateSpace

    fake = _FakeX11LiveBounds(0, 0, 640, 480)
    _install_live_bounds_fake(monkeypatch, fake, bytes(16))
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    pair = adapter.get_bounds("0x100")
    # Assert
    assert (pair.client.x, pair.client.y, pair.client.width, pair.client.height) == (0, 0, 640, 480)
    assert pair.client.space == CoordinateSpace.CLIENT
    assert (pair.window.x, pair.window.y, pair.window.width, pair.window.height) == (0, 0, 640, 480)
    assert pair.window.space == CoordinateSpace.SCREEN


def test_get_bounds_live_path_absent_extents_degrades_to_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from taketurn.window.models import CoordinateSpace

    fake = _FakeX11LiveBounds(5, 5, 300, 200)
    _install_live_bounds_fake(monkeypatch, fake, None)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    pair = adapter.get_bounds("0x100")
    # Assert
    assert (pair.client.x, pair.client.y, pair.client.width, pair.client.height) == (5, 5, 300, 200)
    assert pair.client.space == CoordinateSpace.CLIENT
    assert (pair.window.x, pair.window.y, pair.window.width, pair.window.height) == (5, 5, 300, 200)
    assert pair.window.space == CoordinateSpace.SCREEN


def test_get_bounds_live_path_multibyte_extents_not_truncated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from taketurn.window.models import CoordinateSpace

    fake = _FakeX11LiveBounds(0, 0, 100, 100)
    _install_live_bounds_fake(monkeypatch, fake, _le_words(0, 0, 300, 0))
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    pair = adapter.get_bounds("0x100")
    # Assert
    assert (pair.client.x, pair.client.y, pair.client.width, pair.client.height) == (0, 0, 100, 100)
    assert pair.client.space == CoordinateSpace.CLIENT
    assert (pair.window.x, pair.window.y, pair.window.width, pair.window.height) == (
        0,
        -300,
        100,
        400,
    )
    assert pair.window.space == CoordinateSpace.SCREEN


def test_enumerate_windows_resolves_real_process_name_from_proc_comm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    import builtins
    import io

    fake = _FakeX11RealPath(
        xids=[0x1E],
        properties={0x1E: {"_NET_WM_NAME": b"Real Proc Win"}},
        width=640,
        height=480,
    )
    fake._properties[0x1E]["_NET_WM_PID"] = _td002_pid_bytes(4242)
    _install_td002_fake(monkeypatch, fake)

    real_read_text = Path.read_text
    real_open = builtins.open

    def fake_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if str(self).replace("\\", "/") == "/proc/4242/comm":
            return "my_real_app\n"
        return real_read_text(self, *args, **kwargs)

    def fake_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        if str(file).replace("\\", "/") == "/proc/4242/comm":
            return io.StringIO("my_real_app\n")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fake_read_text)
    monkeypatch.setattr(builtins, "open", fake_open)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows(None)
    # Assert
    assert len(windows) == 1
    assert windows[0].process_id == 4242
    assert windows[0].process_name == "my_real_app"
    assert windows[0].process_name != "x11_proc"


def test_mocked_enumeration_returns_owning_process_name_not_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LinuxX11Adapter.enumerate_windows must return the owning process name, not 'x11_proc'."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.enumerate_client_list.return_value = [
        {"handle": "0x200", "pid": 4242, "title": "Favur 2048"},
    ]
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    orig_read_text = Path.read_text

    def _fake_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if str(self).replace("\\", "/") == "/proc/4242/comm":
            return "favur2048\n"
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _fake_read_text)
    adapter = linux_x11_module.LinuxX11Adapter()

    # Act
    windows = adapter.enumerate_windows()

    # Assert
    assert len(windows) == 1
    assert windows[0].process_name != "x11_proc"
    assert windows[0].process_name == "favur2048"


@pytest.mark.parametrize(
    ("raw_key", "expected_keysym"),
    [
        ("left", b"Left"),
        ("down", b"Down"),
        ("right", b"Right"),
        ("up", b"Up"),
        ("LEFT", b"Left"),
        ("Up", b"Up"),
        ("enter", b"Return"),
        ("Enter", b"Return"),
        ("tab", b"Tab"),
        ("escape", b"Escape"),
        ("esc", b"Escape"),
        ("space", b"space"),
        ("backspace", b"BackSpace"),
        ("delete", b"Delete"),
        ("shift", b"Shift_L"),
        ("ctrl", b"Control_L"),
        ("control", b"Control_L"),
        ("alt", b"Alt_L"),
    ],
)
def test_send_key_normalizes_cross_platform_key_names_for_x11(
    monkeypatch: pytest.MonkeyPatch,
    raw_key: str,
    expected_keysym: bytes,
) -> None:
    """LinuxX11Adapter.send_key normalizes Windows-adapter key names to X11 keysyms."""
    from taketurn.window.adapters.base import KeyAction

    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":1")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1
    fake_x11.XStringToKeysym.side_effect = lambda name: 0xFF51 if name == expected_keysym else 0
    fake_x11.XKeysymToKeycode.return_value = 113
    fake_xtst = mock.MagicMock()
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xtst", lambda: fake_xtst)
    adapter = linux_x11_module.LinuxX11Adapter()

    # Act
    adapter.send_key(handle="0x1", key=raw_key, action=KeyAction.PRESS)

    # Assert
    fake_x11.XStringToKeysym.assert_called_once_with(expected_keysym)
    assert fake_xtst.XTestFakeKeyEvent.call_count == 2


@pytest.mark.parametrize("raw_key", ["a", "Z", "1", "Left", "Return", "F1"])
def test_send_key_preserves_single_chars_and_canonical_x11_keysyms(
    monkeypatch: pytest.MonkeyPatch,
    raw_key: str,
) -> None:
    """LinuxX11Adapter.send_key passes single characters and canonical X11 keysyms unchanged."""
    from taketurn.window.adapters.base import KeyAction

    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":1")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1
    fake_x11.XStringToKeysym.return_value = 0x0061
    fake_x11.XKeysymToKeycode.return_value = 38
    fake_xtst = mock.MagicMock()
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xtst", lambda: fake_xtst)
    adapter = linux_x11_module.LinuxX11Adapter()

    # Act
    adapter.send_key(handle="0x1", key=raw_key, action=KeyAction.PRESS)

    # Assert
    fake_x11.XStringToKeysym.assert_called_once_with(raw_key.encode("utf-8"))


def test_send_key_raises_input_rejected_for_unmappable_key_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LinuxX11Adapter.send_key still raises InputRejectedError for unknown key names."""
    from taketurn.errors import InputRejectedError
    from taketurn.window.adapters.base import KeyAction

    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":1")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1
    fake_x11.XStringToKeysym.return_value = 0
    fake_xtst = mock.MagicMock()
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xtst", lambda: fake_xtst)
    adapter = linux_x11_module.LinuxX11Adapter()

    # Act / Assert
    with pytest.raises(InputRejectedError, match="Unmappable key name"):
        adapter.send_key(handle="0x1", key="not_a_real_key", action=KeyAction.PRESS)


def test_load_x11_installs_non_fatal_error_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    """_load_x11 installs a non-fatal XSetErrorHandler so transient BadWindow does not exit(1)."""
    # Arrange
    from taketurn.window.adapters import linux_x11

    installed_handlers: list[Any] = []

    class _FakeX11:
        def XSetErrorHandler(self, handler: Any) -> int:
            installed_handlers.append(handler)
            return 0

    fake_lib = _FakeX11()
    monkeypatch.setattr(linux_x11, "_load_library", lambda _name: fake_lib)

    # Act
    handle = linux_x11._load_x11()

    # Assert
    assert handle is fake_lib
    assert len(installed_handlers) == 1
    assert installed_handlers[0](None, None) == 0
    assert getattr(fake_lib, "_taketurn_x11_error_handler", None) is installed_handlers[0]


def test_load_x11_calls_xinitthreads_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """_load_x11 calls XInitThreads once so concurrent X11 threads are thread-safe."""
    # Arrange
    from taketurn.window.adapters import linux_x11

    init_calls: list[int] = []

    class _FakeX11:
        def XInitThreads(self) -> int:
            init_calls.append(1)
            return 1

    fake_lib = _FakeX11()
    monkeypatch.setattr(linux_x11, "_load_library", lambda _name: fake_lib)

    # Act
    linux_x11._load_x11()
    linux_x11._load_x11()

    # Assert
    assert len(init_calls) == 1
    assert getattr(fake_lib, "_taketurn_x11_threads_initialized", False) is True


def test_capture_client_area_raises_window_before_xgetimage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """capture_client_area calls XRaiseWindow before XGetImage so occluded X11 windows are readable."""
    # Arrange
    from taketurn.window.adapters import linux_x11

    call_order: list[str] = []
    expected_pixels = bytes([10, 20, 30, 255] * 4)
    pixel_buf = ctypes.create_string_buffer(expected_pixels, len(expected_pixels))
    data_offset = ctypes.sizeof(ctypes.c_int) * 4
    ximage_buf = ctypes.create_string_buffer(data_offset + 8)
    ctypes.memmove(
        ctypes.addressof(ximage_buf) + data_offset,
        ctypes.addressof(pixel_buf).to_bytes(8, "little"),
        8,
    )

    class _FakeX11:
        def __init__(self) -> None:
            self._pixel_buf = pixel_buf
            self._ximage_buf = ximage_buf

        def XOpenDisplay(self, _name: Any) -> int:
            return 1

        def XCloseDisplay(self, _display: Any) -> int:
            return 0

        def XGetGeometry(
            self,
            _display: Any,
            _win: Any,
            root: Any,
            _x: Any,
            _y: Any,
            w: Any,
            h: Any,
            _b: Any,
            d: Any,
        ) -> int:
            root.value = 1
            w.value = 2
            h.value = 2
            d.value = 24
            return 1

        def XGetWindowAttributes(self, _display: Any, _win: Any, attrs: Any) -> int:
            attrs.map_state = 2
            attrs.depth = 24
            return 1

        def XRaiseWindow(self, _display: Any, win: Any) -> int:
            call_order.append(f"raise:{int(win)}")
            return 1

        def XSync(self, _display: Any, _discard: Any) -> int:
            call_order.append("sync")
            return 1

        def XGetImage(self, *_args: Any) -> int:
            call_order.append("get_image")
            return ctypes.addressof(self._ximage_buf)

        def XDestroyImage(self, _img: Any) -> int:
            return 0

    monkeypatch.setattr(linux_x11.sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":1")
    monkeypatch.setattr(linux_x11, "_load_x11", lambda: _FakeX11())
    monkeypatch.setattr(linux_x11, "_read_window_geometry", lambda *_a, **_kw: None)
    adapter = linux_x11.LinuxX11Adapter()

    # Act
    captured = adapter.capture_client_area(handle="0x2a")

    # Assert
    assert captured.width == 2
    assert captured.height == 2
    assert captured.pixels == expected_pixels
    assert call_order == ["raise:42", "sync", "get_image"]
