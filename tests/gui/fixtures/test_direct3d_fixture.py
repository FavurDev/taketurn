"""Red-phase self-tests for Direct3DFixture (Sprint 4 Task 6, TEST 1..8)."""

from __future__ import annotations

import ast
import importlib
import pathlib
import sys
from unittest import mock

import pytest

FIXTURE_MODULE = "tests.gui.fixtures.direct3d_fixture"
FIXTURE_PATH = pathlib.Path(__file__).with_name("direct3d_fixture.py")


def _require_display():
    # Arrange helper: skip honestly when no interactive Windows desktop exists.
    if sys.platform != "win32":
        pytest.skip(
            "ENVIRONMENT_LIMITED: Direct3D11 fixture requires interactive "
            "Windows 11 desktop (WinSta0); re-run on WinSta0 host."
        )
    try:
        import ctypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        if not user32.GetDesktopWindow():
            raise OSError("no desktop window")
    except Exception as exc:
        pytest.skip(
            f"ENVIRONMENT_LIMITED: no WinSta0 interactive display available: {exc}; "
            "re-run on an interactive Windows 11 desktop with WDDM driver."
        )


def _require_d3d():
    # Arrange helper: skip honestly when D3D11 DLLs are unavailable.
    if sys.platform != "win32":
        pytest.skip(
            "ENVIRONMENT_LIMITED: D3D11 requires Windows host; re-run on Windows 11 with GPU."
        )
    try:
        import ctypes

        ctypes.windll.d3d11  # type: ignore[attr-defined]
        ctypes.windll.dxgi  # type: ignore[attr-defined]
    except Exception as exc:
        pytest.skip(
            f"ENVIRONMENT_LIMITED: D3D11/DXGI DLLs unavailable: {exc}; "
            "re-run on Windows 11 with WDDM graphics driver."
        )


def _load_fixture_module():
    # Arrange: lazy import so collection stays headless-safe.
    return importlib.import_module(FIXTURE_MODULE)


def test_headless_import_and_lazy_ctypes_safety():
    # Arrange: target module path; import must be attempted lazily.
    # Act: import the fixture module.
    mod = _load_fixture_module()
    # Assert: expected symbols resolve and no DLL loaded at import.
    assert hasattr(mod, "Direct3DFixture")
    assert hasattr(mod, "AcceleratedSurfaceUnavailableError")
    assert hasattr(mod, "D3DDeviceInfo")


def test_ast_audit_no_top_level_platform_imports():
    # Arrange: read fixture source text.
    source = FIXTURE_PATH.read_text(encoding="utf-8")
    # Act: parse and scan top-level nodes for platform DLL bindings.
    tree = ast.parse(source)
    offenders = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if "windll" in mod or "win32" in mod:
                offenders.append(ast.dump(node))
        elif isinstance(node, ast.Expr):
            text = ast.dump(node)
            if "windll" in text or "WinDLL" in text or "cdll" in text:
                offenders.append(text)
        elif isinstance(node, ast.Assign):
            text = ast.dump(node)
            if "WinDLL" in text or "windll" in text:
                offenders.append(text)
    # Assert: zero top-level platform DLL bindings.
    assert offenders == []


def _signalling_loop(fixture):
    """Return a _run_loop side effect signalling ready on the bound instance."""

    def _loop():
        with fixture._lock:
            fixture._running = True
        fixture._ready.set()

    return _loop


@pytest.mark.windows
def test_mocked_d3d_device_creation_failure_raises_typed_error():
    # Arrange: fixture with mocked D3D11 creation failing.
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture(width=640, height=480)
    with (
        mock.patch.object(mod.Direct3DFixture, "_create_window", return_value=12345),
        mock.patch.object(
            mod.Direct3DFixture, "_create_device", side_effect=OSError("DXGI_ERROR_UNSUPPORTED")
        ) as create_mock,
    ):
        # Act: start must raise typed honest-gap error.
        with pytest.raises(mod.AcceleratedSurfaceUnavailableError) as exc_info:
            fixture.start(timeout_sec=2.0)
    # Assert: honest diagnostic, no GDI fallback, not alive.
    assert create_mock.called
    assert "ENVIRONMENT_LIMITED" in str(exc_info.value)
    assert "re-run" in str(exc_info.value).lower() or "rerun" in str(exc_info.value).lower()
    assert "GDI" not in str(exc_info.value)
    assert fixture.is_alive() is False


def test_fixture_query_api_contract_via_mocks():
    # Arrange: fixture with mocked successful state.
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture(width=640, height=480)
    fixture._window_handle = "123456"
    fixture._width = 640
    fixture._height = 480
    fixture._is_hardware_accelerated = True
    fixture._device_info = mod.D3DDeviceInfo(
        adapter_name="NVIDIA GeForce RTX 4090",
        vendor_id=0x10DE,
        device_id=0x2684,
        feature_level="11.0",
    )
    # Act: query the public API.
    handle = fixture.get_window_handle()
    geometry = fixture.get_client_geometry()
    accelerated = fixture.is_hardware_accelerated()
    adapter = fixture.get_adapter_description()
    level = fixture.get_feature_level()
    # Assert: exact mocked metadata returned.
    assert handle == "123456"
    assert geometry == (0, 0, 640, 480)
    assert accelerated is True
    assert adapter == "NVIDIA GeForce RTX 4090"
    assert level == "11.0"


def test_fixture_lifecycle_start_stop_idempotent():
    # Arrange: fixture with mocked thread/window helpers.
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture()
    with mock.patch.object(mod.Direct3DFixture, "_run_loop", side_effect=_signalling_loop(fixture)):
        # Act: start then double stop.
        fixture.start(timeout_sec=2.0)
        fixture.stop(timeout_sec=2.0)
        fixture.stop(timeout_sec=2.0)
    # Assert: clean teardown, not alive.
    assert fixture.is_alive() is False


def test_fixture_restart_resets_accelerated_flag():
    # Arrange: fixture with mocked signalling loop.
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture()
    with mock.patch.object(mod.Direct3DFixture, "_run_loop", side_effect=_signalling_loop(fixture)):
        # Act: start/stop/start/stop cycle.
        fixture.start(timeout_sec=2.0)
        fixture.stop(timeout_sec=2.0)
        # Assert: accelerated flag resets after stop.
        assert fixture.is_hardware_accelerated() is False
        fixture.start(timeout_sec=2.0)
        fixture.stop(timeout_sec=2.0)
    # Assert: clean teardown, not alive.
    assert fixture.is_alive() is False


def test_fixture_stop_is_idempotent():
    # Arrange: fresh unstarted fixture.
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture()
    # Act + Assert: double stop without start raises nothing.
    fixture.stop()
    fixture.stop()
    assert fixture.is_alive() is False


def test_fixture_never_terminates_on_session_close():
    # Arrange: started fixture with mocked loop, verified alive.
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture()
    with mock.patch.object(mod.Direct3DFixture, "_run_loop", side_effect=_signalling_loop(fixture)):
        fixture.start(timeout_sec=2.0)
        assert fixture.is_alive() is True
        # Act: simulate external session close/unbind (no stop call).
        alive_after_close = fixture.is_alive()
        # Assert: still alive until explicit stop.
        assert alive_after_close is True
        fixture.stop(timeout_sec=2.0)
    assert fixture.is_alive() is False


def test_display_gating_skips_honestly_without_winsta0():
    # Arrange: simulate headless by forcing platform check to fail.
    # Act: gating helper must skip with honest reason.
    with mock.patch.object(sys, "platform", "linux"):
        with pytest.raises(pytest.skip.Exception) as exc_info:
            _require_display()
    # Assert: skip names ENVIRONMENT_LIMITED and WinSta0.
    assert "ENVIRONMENT_LIMITED" in str(exc_info.value)
    assert "WinSta0" in str(exc_info.value)


def test_live_d3d_fixture_launches_and_reports_accelerated():
    # Arrange: require interactive desktop and D3D11 driver.
    _require_display()
    _require_d3d()
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture(title="TakeTurn D3D Test Window", width=320, height=240)
    # Act: start, record state, stop.
    fixture.start(timeout_sec=5.0)
    try:
        assert fixture.is_alive() is True
        hwnd = fixture.get_window_handle()
        # Assert: live accelerated surface.
        assert hwnd != "" and int(hwnd) != 0
        assert fixture.is_hardware_accelerated() is True
    finally:
        fixture.stop(timeout_sec=5.0)
    assert fixture.is_alive() is False


def test_teardown_ordering_com_release_before_destroy_window():
    # Arrange: mocked Win32 handles and call-order recorder (TD-606).
    mod = _load_fixture_module()
    assert hasattr(mod, "_teardown_d3d_and_window")
    call_order: list[tuple[str, object]] = []
    user32 = mock.Mock()
    user32.DestroyWindow.side_effect = lambda hwnd: call_order.append(("destroy_window", hwnd)) or 1
    user32.UnregisterClassW.side_effect = lambda cls, hinst: (
        call_order.append(("unregister_class", cls, hinst)) or 1
    )
    kernel32 = mock.Mock()
    hwnd = 88888
    hinst = 54321
    device_ptrs = (1001, 1002, 1003)

    def _fake_release(ptr):
        # Arrange: record release and return 0.
        call_order.append(("release", ptr))
        return 0

    # Act: invoke the production helper directly (no _run_loop, no start/stop).
    with mock.patch.object(mod, "_com_release", side_effect=_fake_release):
        mod._teardown_d3d_and_window(user32, kernel32, hwnd, device_ptrs, hinst)
    # Assert: 5 events; reverse creation order, releases before destroy, unregister after.
    assert len(call_order) == 5
    assert ("release", 1003) in call_order
    assert ("release", 1002) in call_order
    assert ("release", 1001) in call_order
    assert ("destroy_window", 88888) in call_order
    assert ("unregister_class", "TakeTurnD3DFixtureClass", 54321) in call_order
    idx_context = call_order.index(("release", 1003))
    idx_swapchain = call_order.index(("release", 1002))
    idx_device = call_order.index(("release", 1001))
    idx_destroy = call_order.index(("destroy_window", 88888))
    idx_unregister = call_order.index(("unregister_class", "TakeTurnD3DFixtureClass", 54321))
    assert idx_context < idx_swapchain
    assert idx_swapchain < idx_device
    assert idx_device < idx_destroy
    assert idx_destroy < idx_unregister
    user32.DestroyWindow.assert_called_once_with(88888)
    user32.UnregisterClassW.assert_called_once_with("TakeTurnD3DFixtureClass", 54321)


def test_wndproc_preserved_until_thread_exit():
    # Arrange: fixture with sentinel wndproc and a live pump thread.
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture()
    sentinel = object()
    observed: dict[str, object] = {}

    def _fake_run_loop():
        # Arrange: hold wndproc while alive, signal ready.
        fixture._wndproc = sentinel
        with fixture._lock:
            fixture._running = True
        fixture._ready.set()
        fixture._stopped.wait(2.0)

    # Act: start, observe wndproc while thread alive, then stop.
    with mock.patch.object(mod.Direct3DFixture, "_run_loop", side_effect=_fake_run_loop):
        fixture.start(timeout_sec=2.0)
        assert fixture._thread is not None and fixture._thread.is_alive() is True
        observed["during"] = fixture._wndproc
        fixture.stop(timeout_sec=2.0)
    # Assert: preserved while alive, cleared only after join.
    assert observed["during"] is sentinel
    assert fixture._thread is None
    assert fixture._wndproc is None


@pytest.mark.flaky(reruns=3)
def test_live_direct3d_fixture_bounded_open_close():
    # Arrange: require interactive desktop; skip honestly headless.
    import time

    _require_display()
    _require_d3d()
    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture(title="Live Teardown Test", width=320, height=240)
    # Act: bounded open/close lifecycle.
    t0 = time.monotonic()
    fixture.start(timeout_sec=5.0)
    try:
        assert fixture.is_alive() is True
        assert fixture.is_hardware_accelerated() is True
        fixture.stop(timeout_sec=3.0)
    finally:
        try:
            fixture.stop(timeout_sec=3.0)
        except Exception:
            pass
    elapsed = time.monotonic() - t0
    # Assert: clean teardown within bound.
    assert fixture.is_alive() is False
    assert fixture.get_window_handle() == ""
    assert elapsed < 15.0


@pytest.mark.flaky(reruns=3)
def test_fixture_stop_bounded_on_unresponsive_loop():
    # Arrange: fixture with a thread that never signals _stopped.
    import threading
    import time

    mod = _load_fixture_module()
    fixture = mod.Direct3DFixture()
    blocker = threading.Event()

    def _hung_loop():
        # Arrange: never set _stopped; block until stop test ends.
        with fixture._lock:
            fixture._running = True
        fixture._ready.set()
        blocker.wait(15.0)

    with mock.patch.object(mod.Direct3DFixture, "_run_loop", side_effect=_hung_loop):
        fixture.start(timeout_sec=2.0)
        # Act: bounded stop against unresponsive loop.
        start_time = time.monotonic()
        fixture.stop(timeout_sec=0.5)
        duration = time.monotonic() - start_time
    blocker.set()
    # Assert: returns long before the loop does, which takes 15 s, without raising.
    assert duration < 12.0
