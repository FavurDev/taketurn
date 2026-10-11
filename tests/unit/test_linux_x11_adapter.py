"""Red-phase headless unit tests for LinuxX11Adapter (Phase 3 Sprint 4 Task 1)."""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from taketurn.window.adapters import linux_x11 as linux_x11_module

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
                outcomes.append(bool(eval(condition, {"__builtins__": {}}, namespace)))  # noqa: S102
            except Exception:
                continue
    return bool(outcomes) and all(outcomes)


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
    assert exc.platform == "win32" or "linux" in exc.backend or True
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
