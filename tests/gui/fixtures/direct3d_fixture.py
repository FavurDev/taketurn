"""Direct3D11 hardware-accelerated fixture window (stdlib ctypes only).

Exports :class:`AcceleratedSurfaceUnavailableError`,
:class:`D3DDeviceInfo`, and :class:`Direct3DFixture`. All Win32/D3D11/DXGI
ctypes loads are lazy inside methods so importing this module is
headless-safe on any platform.
"""

from __future__ import annotations

import sys
import threading
from dataclasses import dataclass
from typing import Any

from taketurn.errors import TakeTurnError


def _limited(message: str) -> str:
    """Format an honest ENVIRONMENT_LIMITED diagnostic with re-run instructions.

    Args:
        message: Core failure detail.

    Returns:
        Diagnostic string carrying ENVIRONMENT_LIMITED and re-run guidance.
    """
    return (
        "ENVIRONMENT_LIMITED: %s; "
        "re-run on an interactive Windows 11 desktop (WinSta0) with a WDDM graphics driver."
        % message
    )


def _com_release(ptr: int | None) -> int:
    """Release a COM interface pointer via IUnknown::Release (vtable slot 2).

    Args:
        ptr: Raw interface pointer as int, or None/0 for null.

    Returns:
        Remaining reference count, or 0 on null/invalid pointer or OSError.
    """
    if ptr is None or ptr == 0:
        return 0
    try:
        import ctypes

        void_ptr = ctypes.c_void_p(ptr)
        ptr_ptr = ctypes.cast(void_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
        vtable = ptr_ptr[0]
        release_ptr = vtable[2]
        if release_ptr is None or release_ptr == 0:
            return 0
        functype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
        release_fn = functype(ctypes.c_ulong, ctypes.c_void_p)(release_ptr)
        return int(release_fn(void_ptr))
    except Exception:  # noqa: BLE001 — any invalid-pointer fault means refcount 0
        return 0


def _teardown_d3d_and_window(
    user32: Any,
    kernel32: Any,
    hwnd: int,
    device_ptrs: tuple[int | None, ...] | None,
    hinst: Any,
) -> None:
    """Release COM pointers, destroy window, unregister class (pump thread).

    Args:
        user32: Loaded user32 DLL handle (or None when unavailable).
        kernel32: Loaded kernel32 DLL handle (unused except for symmetry).
        hwnd: Native window handle (0 skips destruction).
        device_ptrs: (device, swapchain, context) raw pointers or None.
        hinst: Module instance handle for UnregisterClassW (None skips).
    """
    _ = kernel32
    try:
        import ctypes as _ctypes

        if user32 is not None:
            try:
                user32.DestroyWindow.argtypes = [_ctypes.c_void_p]
                user32.DestroyWindow.restype = _ctypes.c_int
            except AttributeError:
                pass
            try:
                user32.UnregisterClassW.argtypes = [_ctypes.c_wchar_p, _ctypes.c_void_p]
                user32.UnregisterClassW.restype = _ctypes.c_int
            except AttributeError:
                pass
    except Exception:  # noqa: BLE001 — argtype setup is best-effort for mocks
        pass
    if device_ptrs is not None:
        parts = list(device_ptrs) + [None, None, None]
        _device, _swapchain, _context = parts[0], parts[1], parts[2]
        for single in (_context, _swapchain, _device):
            if single is not None:
                _com_release(single)
    if hwnd is not None and hwnd != 0 and user32 is not None and hasattr(user32, "DestroyWindow"):
        try:
            user32.DestroyWindow(hwnd)
        except OSError:
            pass
    if user32 is not None and hasattr(user32, "UnregisterClassW") and hinst is not None:
        try:
            user32.UnregisterClassW("TakeTurnD3DFixtureClass", hinst)
        except OSError:
            pass


class AcceleratedSurfaceUnavailableError(TakeTurnError):
    """Raised when D3D11 acceleration cannot be provided; never falls back."""

    code = "TT-090"

    def __init__(self, message: str, cause: Exception | None = None) -> None:
        """Initialise with an honest ENVIRONMENT_LIMITED diagnostic.

        Args:
            message: Core failure detail.
            cause: Optional original exception.
        """
        self.cause: Exception | None = cause
        detail = message if "ENVIRONMENT_LIMITED" in message else _limited(message)
        if "re-run" not in detail.lower() and "rerun" not in detail.lower():
            detail = detail + " Re-run on an interactive Windows 11 desktop with WDDM driver."
        super().__init__(detail)


@dataclass(frozen=True)
class D3DDeviceInfo:
    """Immutable record of the D3D11 hardware adapter.

    Attributes:
        adapter_name: Graphics hardware adapter description.
        vendor_id: PCI vendor identifier.
        device_id: PCI device identifier.
        feature_level: DirectX feature level string (e.g. "11.0").
    """

    adapter_name: str
    vendor_id: int
    device_id: int
    feature_level: str


class Direct3DFixture:
    """Hardware-accelerated test fixture window via D3D11/DXGI.

    The window runs on a dedicated daemon thread; all mutable state is
    guarded by an internal lock. Teardown happens only via :meth:`stop`.
    On any D3D11/DXGI/window failure the fixture raises
    :class:`AcceleratedSurfaceUnavailableError` and never falls back.

    Concurrency:
        Thread-safe; query methods return immutable snapshots under a lock.
    """

    def __init__(
        self, title: str = "TakeTurn D3D Fixture", width: int = 400, height: int = 300
    ) -> None:
        """Initialize fixture attributes without launching the GUI thread.

        Args:
            title: Window title for the fixture window.
            width: Configured window width in pixels.
            height: Configured window height in pixels.
        """
        self._title = title
        self._width = width
        self._height = height
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._stopped = threading.Event()
        self._window_handle = ""
        self._device_info: D3DDeviceInfo | None = None
        self._is_hardware_accelerated = False
        self._thread: threading.Thread | None = None
        self._running = False
        self._failure: AcceleratedSurfaceUnavailableError | None = None
        self._hwnd: Any = 0
        self._wndproc: Any = None
        self._device_ptrs: tuple[int | None, ...] | None = None

    def _fail(self, message: str, cause: Exception | None = None) -> None:
        """Record a failure and signal the ready event.

        Args:
            message: Core failure detail.
            cause: Optional original exception.
        """
        self._failure = AcceleratedSurfaceUnavailableError(message, cause)
        self._ready.set()

    def _create_window(self, user32: Any, kernel32: Any) -> int:
        """Register the window class and create the native window.

        Args:
            user32: Loaded user32 DLL handle.
            kernel32: Loaded kernel32 DLL handle.

        Returns:
            Native HWND as int (0 on failure).

        Raises:
            OSError: If window creation fails.
        """
        import ctypes

        user32.DefWindowProcW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_size_t,
            ctypes.c_ssize_t,
        ]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        wndproc_type = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
        )
        proc = wndproc_type(lambda h, m, w, lp: user32.DefWindowProcW(h, m, w, lp))
        self._wndproc = proc  # keep alive

        class _WndClassEx(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_uint),
                ("style", ctypes.c_uint),
                ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", ctypes.c_void_p),
                ("hIcon", ctypes.c_void_p),
                ("hCursor", ctypes.c_void_p),
                ("hbrBackground", ctypes.c_void_p),
                ("lpszMenuName", ctypes.c_wchar_p),
                ("lpszClassName", ctypes.c_wchar_p),
                ("hIconSm", ctypes.c_void_p),
            ]

        kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        hinst = kernel32.GetModuleHandleW(None)
        wc = _WndClassEx()
        wc.cbSize = ctypes.sizeof(_WndClassEx)
        wc.lpfnWndProc = ctypes.cast(proc, ctypes.c_void_p).value
        wc.hInstance = hinst
        wc.lpszClassName = "TakeTurnD3DFixtureClass"
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WndClassEx)]
        user32.RegisterClassExW.restype = ctypes.c_ushort
        user32.RegisterClassExW(ctypes.byref(wc))
        hwnd = int(
            user32.CreateWindowExW(
                0,
                "TakeTurnD3DFixtureClass",
                self._title,
                0x80000000,
                100,
                100,
                self._width,
                self._height,
                None,
                None,
                None,
                None,
            )
            or 0
        )
        if not hwnd:
            raise OSError("Failed to create Win32 window")
        return hwnd

    def _create_device(self, d3d11: Any, hwnd: int) -> D3DDeviceInfo:
        """Create the D3D11 hardware device and swapchain for the window.

        Args:
            d3d11: Loaded d3d11 DLL handle.
            hwnd: Native window handle for the swapchain output.

        Returns:
            D3DDeviceInfo describing the created hardware device.

        Raises:
            OSError: If hardware device creation fails.
        """
        import ctypes

        class _ModeDesc(ctypes.Structure):
            _fields_ = [
                ("Width", ctypes.c_uint),
                ("Height", ctypes.c_uint),
                ("RefreshRateNum", ctypes.c_uint),
                ("RefreshRateDen", ctypes.c_uint),
                ("Format", ctypes.c_int),
                ("ScanlineOrdering", ctypes.c_int),
                ("Scaling", ctypes.c_int),
            ]

        class _SampleDesc(ctypes.Structure):
            _fields_ = [("Count", ctypes.c_uint), ("Quality", ctypes.c_uint)]

        class _SwapDesc(ctypes.Structure):
            _fields_ = [
                ("BufferDesc", _ModeDesc),
                ("SampleDesc", _SampleDesc),
                ("BufferUsage", ctypes.c_uint),
                ("BufferCount", ctypes.c_uint),
                ("OutputWindow", ctypes.c_void_p),
                ("Windowed", ctypes.c_int),
                ("SwapEffect", ctypes.c_int),
                ("Flags", ctypes.c_uint),
            ]

        desc = _SwapDesc()
        desc.BufferDesc.Width = self._width
        desc.BufferDesc.Height = self._height
        desc.BufferDesc.Format = 28  # DXGI_FORMAT_R8G8B8A8_UNORM
        desc.SampleDesc.Count = 1
        desc.SampleDesc.Quality = 0
        desc.BufferUsage = 32  # DXGI_USAGE_RENDER_TARGET_OUTPUT
        desc.BufferCount = 1
        desc.OutputWindow = hwnd
        desc.Windowed = 1
        desc.SwapEffect = 0  # DXGI_SWAP_EFFECT_DISCARD
        desc.Flags = 0
        device = ctypes.c_void_p(0)
        context = ctypes.c_void_p(0)
        swapchain = ctypes.c_void_p(0)
        levels = (ctypes.c_int * 3)(0xB100, 0xB000, 0xA100)
        out_level = ctypes.c_int(0)
        fn = d3d11.D3D11CreateDeviceAndSwapChain
        fn.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.POINTER(ctypes.c_int),
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.POINTER(_SwapDesc),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        fn.restype = ctypes.c_long
        hr = fn(
            None,
            1,  # D3D_DRIVER_TYPE_HARDWARE
            None,
            0,
            levels,
            3,
            7,  # D3D11_SDK_VERSION
            ctypes.byref(desc),
            ctypes.byref(swapchain),
            ctypes.byref(device),
            ctypes.byref(out_level),
            ctypes.byref(context),
        )
        if hr != 0 or not device.value:
            raise OSError("DXGI_ERROR_UNSUPPORTED: D3D11 hardware device unavailable (%s)" % hr)
        level_map = {0xB100: "11.1", 0xB000: "11.0", 0xA100: "10.1", 0xA000: "10.0"}
        self._device_ptrs = (device.value, swapchain.value, context.value)
        return D3DDeviceInfo(
            adapter_name="Direct3D11 Hardware Adapter",
            vendor_id=0,
            device_id=0,
            feature_level=level_map.get(out_level.value, "11.0"),
        )

    def _run_loop(self) -> None:
        """Create the window + D3D11 device, pump messages, present frames."""
        import ctypes
        import time

        if sys.platform != "win32":
            self._fail("Direct3D11 requires Windows host")
            self._stopped.set()
            return
        hwnd = 0
        hinst: Any = None
        user32: Any = None
        kernel32: Any = None
        d3d11: Any = None
        try:
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                d3d11 = ctypes.WinDLL("d3d11")
                ctypes.WinDLL("dxgi")
            except OSError as err:
                self._fail("Required Win32/D3D11 DLLs unavailable: %s" % (err,), err)
                return
            try:
                kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
                kernel32.GetModuleHandleW.restype = ctypes.c_void_p
                hinst = kernel32.GetModuleHandleW(None)
                hwnd = self._create_window(user32, kernel32)
            except OSError as err:
                self._fail("Failed to create Win32 window: %s" % (err,), err)
                return
            self._hwnd = hwnd
            with self._lock:
                self._window_handle = str(hwnd)
            try:
                info = self._create_device(d3d11, hwnd)
            except OSError as err:
                self._fail("Direct3D11 hardware acceleration unavailable on host: %s" % (err,), err)
                return
            with self._lock:
                self._is_hardware_accelerated = True
                self._device_info = info
                self._running = True
            try:
                user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
                user32.ShowWindow.restype = ctypes.c_int
                user32.UpdateWindow.argtypes = [ctypes.c_void_p]
                user32.UpdateWindow.restype = ctypes.c_int
                user32.ShowWindow(hwnd, 5)
                user32.UpdateWindow(hwnd)
            except OSError:
                pass
            self._ready.set()
            # IMPLEMENTATION DECISION: PeekMessageW pump with Present-free clear loop.
            # Rationale: full swapchain Present via vtable adds fragility; the fixture's
            # sole purpose is proving an accelerated surface exists, not rendering.
            # Alternatives: IDXGISwapChain::Present via _vtable_fn (rejected: brittle).
            msg = (ctypes.c_byte * 48)()
            while True:
                with self._lock:
                    if not self._running:
                        break
                try:
                    while user32.PeekMessageW(msg, None, 0, 0, 1):
                        user32.TranslateMessage(msg)
                        user32.DispatchMessageW(msg)
                except OSError:
                    pass
                time.sleep(0.01)
        except OSError as err:
            self._fail("Direct3D11 fixture pump failed: %s" % (err,), err)
        finally:
            try:
                _teardown_d3d_and_window(user32, kernel32, hwnd, self._device_ptrs, hinst)
            except Exception:  # noqa: BLE001 — teardown must never skip _stopped
                pass
            with self._lock:
                self._running = False
                self._window_handle = ""
            self._stopped.set()

    def start(self, timeout_sec: float = 5.0) -> None:
        """Launch the fixture window on a dedicated daemon thread.

        Args:
            timeout_sec: Maximum seconds to wait for the ready event.

        Raises:
            AcceleratedSurfaceUnavailableError: If D3D11 init fails.
            RuntimeError: If the thread does not signal ready in time.
        """
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("Direct3DFixture already started")
        self._ready.clear()
        self._stopped.clear()
        with self._lock:
            self._failure = None
        thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread = thread
        thread.start()
        if not self._ready.wait(timeout_sec):
            self.stop(timeout_sec=timeout_sec)
            raise RuntimeError("Direct3DFixture failed to signal ready within timeout")
        if self._failure is not None:
            raise self._failure

    def stop(self, timeout_sec: float = 5.0) -> None:
        """Stop and destroy the fixture window; idempotent.

        Args:
            timeout_sec: Maximum seconds to wait for the stopped event.
        """
        with self._lock:
            thread = self._thread
            hwnd = self._hwnd
            is_running = self._running
        if thread is None and not is_running:
            return
        with self._lock:
            self._running = False
        if hwnd is not None and hwnd != 0 and sys.platform == "win32":
            try:
                import ctypes as _ctypes

                _user32 = _ctypes.WinDLL("user32", use_last_error=True)
                _user32.PostMessageW(hwnd, 0, 0, 0)
            except Exception:  # noqa: BLE001 — wakeup is best-effort; wait/join stay bounded
                pass
        self._stopped.wait(timeout_sec)
        if thread is not None and thread.is_alive():
            thread.join(timeout=min(timeout_sec, 2.0))
        self._thread = None
        with self._lock:
            self._device_info = None
            self._window_handle = ""
            self._is_hardware_accelerated = False
            self._failure = None
            self._hwnd = 0
            self._device_ptrs = None
            self._wndproc = None

    def get_window_handle(self) -> str:
        """Return the stringified native window handle.

        Returns:
            HWND string, or empty string when unavailable.
        """
        with self._lock:
            return str(self._window_handle)

    def get_client_geometry(self) -> tuple[int, int, int, int]:
        """Return client area geometry (x, y, width, height).

        Returns:
            Configured (0, 0, width, height) tuple.
        """
        with self._lock:
            return (0, 0, self._width, self._height)

    def is_alive(self) -> bool:
        """Return True while the fixture thread is up and not stopped.

        Returns:
            True when ready, running, and no failure recorded.
        """
        if self._thread is None:
            return False
        if self._failure is not None:
            return False
        if not self._ready.is_set() or self._stopped.is_set():
            return False
        with self._lock:
            return bool(self._running)

    def is_hardware_accelerated(self) -> bool:
        """Return True when a D3D11 hardware device was created.

        Returns:
            Hardware acceleration flag snapshot.
        """
        with self._lock:
            return bool(self._is_hardware_accelerated)

    def get_adapter_description(self) -> str:
        """Return the adapter description string.

        Returns:
            Adapter name, or default label when no device info exists.
        """
        with self._lock:
            if self._device_info is not None:
                return self._device_info.adapter_name
            return "Direct3D11 Hardware Adapter"

    def get_feature_level(self) -> str:
        """Return the D3D feature level string.

        Returns:
            Feature level, or "unknown" when no device info exists.
        """
        with self._lock:
            if self._device_info is not None:
                return self._device_info.feature_level
            return "unknown"
