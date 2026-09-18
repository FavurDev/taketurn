"""Standalone Windows hardware-accelerated capture probe (Sprint 2 Task 2).

Direct3D9 HAL fixture rendering known quadrants; BitBlt -> PrintWindow
PW_RENDERFULLCONTENT -> Windows.Graphics.Capture fallback; black/stale
rejection; millisecond benchmarking; modality + caveats.
Stdlib + ctypes only per ADR-013. No imports from src/ or other probes.
"""

# CHANGELOG:
# - Phase 1 Sprint 2: created hardware-accelerated capture probe with recorded verdicts.
# - Phase 1 Sprint 2 rework: real D3D9 COM fixture, GetDIBits captures, honest fixture line.

from __future__ import annotations

import ctypes
import statistics
import sys
import time
import typing


class CaptureResult:
    """Carries the outcome of a single capture attempt.

    Attributes:
        backend_name: Capture backend name.
        success: True only when pattern verified.
        status: Machine-readable status token.
        width: Image width in pixels.
        height: Image height in pixels.
        raw_bytes: BGRA 32-bit buffer (may be empty).
        error_message: Human-readable detail when not successful.
    """

    def __init__(
        self,
        backend_name: str = "",
        success: bool = False,
        status: str = "",
        width: int = 400,
        height: int = 300,
        raw_bytes: bytes = b"",
        error_message: str = "",
    ) -> None:
        self.backend_name = backend_name
        self.success = success
        self.status = status
        self.width = width
        self.height = height
        self.raw_bytes = raw_bytes
        self.error_message = error_message


class _D3DAdapterIdentifier9(ctypes.Structure):
    """ctypes mirror of D3DADAPTER_IDENTIFIER9 (d3d9.h)."""

    _fields_ = [
        ("Driver", ctypes.c_char * 512),
        ("Description", ctypes.c_char * 512),
        ("DeviceName", ctypes.c_wchar * 32),
        ("DriverVersionLow", ctypes.c_uint32),
        ("DriverVersionHigh", ctypes.c_uint32),
        ("VendorId", ctypes.c_uint32),
        ("DeviceId", ctypes.c_uint32),
        ("SubSysId", ctypes.c_uint32),
        ("Revision", ctypes.c_uint32),
        ("WHQLLevel", ctypes.c_uint32),
    ]


class _D3DPresentParameters(ctypes.Structure):
    """ctypes mirror of D3DPRESENT_PARAMETERS (d3d9.h)."""

    _fields_ = [
        ("BackBufferWidth", ctypes.c_uint),
        ("BackBufferHeight", ctypes.c_uint),
        ("BackBufferFormat", ctypes.c_int),
        ("BackBufferCount", ctypes.c_uint),
        ("MultiSampleType", ctypes.c_int),
        ("MultiSampleQuality", ctypes.c_uint32),
        ("SwapEffect", ctypes.c_int),
        ("hDeviceWindow", ctypes.c_void_p),
        ("Windowed", ctypes.c_int),
        ("EnableAutoDepthStencil", ctypes.c_int),
        ("AutoDepthStencilFormat", ctypes.c_int),
        ("Flags", ctypes.c_uint32),
        ("FullScreen_RefreshRateInHz", ctypes.c_uint),
        ("PresentationInterval", ctypes.c_uint),
    ]


class _Vertex(ctypes.Structure):
    """Transformed + lit vertex (D3DFVF_XYZRHW | D3DFVF_DIFFUSE)."""

    _fields_ = [
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("z", ctypes.c_float),
        ("rhw", ctypes.c_float),
        ("color", ctypes.c_uint32),
    ]


class _Rect(ctypes.Structure):
    """ctypes mirror of Win32 RECT."""

    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _BitmapInfoHeader(ctypes.Structure):
    """ctypes mirror of Win32 BITMAPINFOHEADER."""

    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class _BitmapInfo(ctypes.Structure):
    """ctypes mirror of Win32 BITMAPINFO (header only, 32bpp BI_RGB)."""

    _fields_ = [("bmiHeader", _BitmapInfoHeader), ("bmiColors", ctypes.c_uint32 * 3)]


def _vtable_fn(ptr: int, index: int, argtypes: list, restype):
    """Build a stdcall callable for a COM vtable slot.

    Args:
        ptr: COM interface pointer (address of object).
        index: Zero-based vtable slot.
        argtypes: ctypes argument types (first is the this-pointer).
        restype: ctypes return type.

    Returns:
        Callable invoking the vtable slot.
    """
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
    addr = vtbl.contents[index]
    proto = ctypes.WINFUNCTYPE(restype, *argtypes)  # type: ignore[attr-defined]
    return proto(addr)


class D3DFixture:
    """Manages native Win32 window and Direct3D9 HAL device rendering a test pattern."""

    def __init__(self, width: int = 400, height: int = 300) -> None:
        """Create fixture state for given client size.

        Args:
            width: Client width in pixels.
            height: Client height in pixels.
        """
        self.width = width
        self.height = height
        self.hwnd: int = 0
        self.d3d: typing.Any = None
        self.device: typing.Any = None
        self.adapter_name: str = ""
        self.driver_version: str = ""
        self.is_hardware_accelerated: bool = False
        self.teardown_note: str = ""
        self._pp: typing.Any = None

    def initialize_d3d(self) -> bool:
        """Create native window + D3D9 HAL device; software fallback with caveat."""
        if sys.platform != "win32":
            return False
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
            d3d9 = ctypes.WinDLL("d3d9")  # type: ignore[attr-defined]
        except OSError:
            return False
        try:
            self._create_window(user32)
            if not self.hwnd:
                return False
            d3d_create = getattr(d3d9, "Direct3DCreate9", None)
            if d3d_create is None:
                return False
            d3d_create.argtypes = [ctypes.c_uint]
            d3d_create.restype = ctypes.c_void_p
            p_d3d = d3d_create(32)
            if not p_d3d:
                return False
            self.d3d = p_d3d
            self._read_adapter()
            if not self._create_device(0x00000040):
                if not self._create_device(0x00000020):
                    return False
                self.adapter_name += " (software vertex processing fallback)"
            self.is_hardware_accelerated = True
            return True
        except OSError:
            return False

    def _create_window(self, user32: typing.Any) -> None:
        """Register window class then create the fixture window.

        Args:
            user32: Win32 user32 DLL handle.
        """
        user32.DefWindowProcW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_size_t,
            ctypes.c_ssize_t,
        ]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t,
            ctypes.c_void_p,
            ctypes.c_uint,  # type: ignore[attr-defined]
            ctypes.c_size_t,
            ctypes.c_ssize_t,
        )
        try:
            proc = WNDPROC(lambda h, m, w, lp: user32.DefWindowProcW(h, m, w, lp))
        except AttributeError:
            self.hwnd = 0
            return
        self._wndproc = proc  # keep alive
        wc_name = "TakeTurnD3DFixtureClass"
        try:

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

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
            kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
            kernel32.GetModuleHandleW.restype = ctypes.c_void_p
            hinst = kernel32.GetModuleHandleW(None)
            wc = _WndClassEx()
            wc.cbSize = ctypes.sizeof(_WndClassEx)
            wc.lpfnWndProc = ctypes.cast(proc, ctypes.c_void_p).value
            wc.hInstance = hinst
            wc.lpszClassName = wc_name
            user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WndClassEx)]
            user32.RegisterClassExW.restype = ctypes.c_ushort
            user32.RegisterClassExW(ctypes.byref(wc))
        except OSError:
            pass
        # WS_POPUP (borderless): window rect == client rect, so GDI captures taken
        # from the window origin align exactly with client coordinates.
        self.hwnd = int(
            user32.CreateWindowExW(
                0,
                wc_name,
                "TakeTurn D3D Fixture",
                0x80000000,
                100,
                100,
                self.width,
                self.height,
                None,
                None,
                None,
                None,
            )
            or 0
        )

    def _read_adapter(self) -> None:
        """Read adapter identifier via IDirect3D9::GetAdapterIdentifier (slot 5).

        Side Effects:
            Sets adapter_name and driver_version attributes.
        """
        try:
            fn = _vtable_fn(
                int(self.d3d),
                5,
                [
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.c_uint,
                    ctypes.POINTER(_D3DAdapterIdentifier9),
                ],
                ctypes.c_long,
            )
            ident = _D3DAdapterIdentifier9()
            hr = fn(int(self.d3d), 0, 0, ctypes.byref(ident))
            if hr != 0:
                self.adapter_name = "GetAdapterIdentifier failed"
                self.driver_version = "unknown"
                return
            desc = (
                bytes(ident.Description).split(b"\x00", 1)[0].decode("ascii", "replace")
            )
            self.adapter_name = desc.strip() or "Unnamed adapter"
            self.driver_version = "%d.%d" % (
                ident.DriverVersionHigh,
                ident.DriverVersionLow,
            )
        except OSError:
            self.adapter_name = "GetAdapterIdentifier failed"
            self.driver_version = "unknown"

    def _create_device(self, flags: int) -> bool:
        """Create the HAL device via IDirect3D9::CreateDevice (slot 16).

        Args:
            flags: Device creation flags (0x40 hardware / 0x20 software fallback).

        Returns:
            True when a real device pointer was created.
        """
        try:
            fn = _vtable_fn(
                int(self.d3d),
                16,
                [
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.c_int,
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.POINTER(_D3DPresentParameters),
                    ctypes.POINTER(ctypes.c_void_p),
                ],
                ctypes.c_long,
            )
            params = _D3DPresentParameters()
            params.BackBufferWidth = self.width
            params.BackBufferHeight = self.height
            params.BackBufferFormat = 22  # D3DFMT_X8R8G8B8
            params.BackBufferCount = 1
            params.MultiSampleType = 0
            params.MultiSampleQuality = 0
            params.SwapEffect = 1  # D3DSWAPEFFECT_DISCARD
            params.hDeviceWindow = self.hwnd
            params.Windowed = 1
            params.EnableAutoDepthStencil = 0
            params.Flags = 0
            params.PresentationInterval = 0
            self._pp = params  # keep alive for IDirect3DDevice9::Reset
            out = ctypes.c_void_p(0)
            hr = fn(
                int(self.d3d),
                0,
                1,
                self.hwnd,
                flags,
                ctypes.byref(params),
                ctypes.byref(out),
            )
            if hr != 0 or not out.value:
                return False
            self.device = out.value
            return True
        except OSError:
            return False

    def render_known_pattern(self) -> None:
        """Render quadrant pattern; no-op when device unavailable (headless-safe)."""
        if self.device is None or sys.platform != "win32":
            return
        try:
            dev = int(self.device)
            begin = _vtable_fn(dev, 41, [ctypes.c_void_p], ctypes.c_long)
            end = _vtable_fn(dev, 42, [ctypes.c_void_p], ctypes.c_long)
            clear = _vtable_fn(
                dev,
                43,
                [
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.c_uint32,
                    ctypes.c_float,
                    ctypes.c_uint32,
                ],
                ctypes.c_long,
            )
            draw_up = _vtable_fn(
                dev,
                83,
                [
                    ctypes.c_void_p,
                    ctypes.c_int,
                    ctypes.c_uint,
                    ctypes.c_void_p,
                    ctypes.c_uint,
                ],
                ctypes.c_long,
            )
            present = _vtable_fn(
                dev,
                17,
                [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p],
                ctypes.c_long,
            )
            set_fvf = _vtable_fn(
                dev, 89, [ctypes.c_void_p, ctypes.c_uint], ctypes.c_long
            )
            if begin(dev) != 0:
                return
            clear(dev, 0, None, 1, 0xFF000000, 1.0, 0)
            set_fvf(dev, 0x004 | 0x040)  # D3DFVF_XYZRHW | D3DFVF_DIFFUSE
            w = float(self.width)
            h = float(self.height)

            def quad(x0: float, y0: float, x1: float, y1: float, color: int) -> None:
                verts = (_Vertex * 6)(
                    _Vertex(x0, y0, 0.5, 1.0, color),
                    _Vertex(x1, y0, 0.5, 1.0, color),
                    _Vertex(x0, y1, 0.5, 1.0, color),
                    _Vertex(x1, y0, 0.5, 1.0, color),
                    _Vertex(x1, y1, 0.5, 1.0, color),
                    _Vertex(x0, y1, 0.5, 1.0, color),
                )
                # D3DPT_TRIANGLELIST (5): verts holds two independent triangles.
                draw_up(dev, 5, 2, verts, ctypes.sizeof(_Vertex))

            quad(0.0, 0.0, w / 2.0, h / 2.0, 0xFFFF0000)
            quad(w / 2.0, 0.0, w, h / 2.0, 0xFF00FF00)
            quad(0.0, h / 2.0, w / 2.0, h, 0xFF0000FF)
            quad(w / 2.0, h / 2.0, w, h, 0xFFFFFF00)
            quad(180.0, 130.0, 220.0, 170.0, 0xFFFFFFFF)
            end(dev)
            present(dev, None, None, None)
        except OSError:
            return

    def show_window(self) -> None:
        """Show the fixture window so rendered pixels reach the screen; no-op off Windows."""
        if not self.hwnd or sys.platform != "win32":
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
            user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.ShowWindow.restype = ctypes.c_int
            user32.UpdateWindow.argtypes = [ctypes.c_void_p]
            user32.UpdateWindow.restype = ctypes.c_int
            user32.ShowWindow(self.hwnd, 5)  # SW_SHOW
            user32.UpdateWindow(self.hwnd)
        except OSError:
            return

    def reset_if_lost(self) -> bool:
        """Reset a lost D3D9 device; True when operational afterwards, no-op off Windows."""
        if self.device is None or self._pp is None or sys.platform != "win32":
            return self.device is not None
        try:
            dev = int(self.device)
            coop = _vtable_fn(
                dev, 3, [ctypes.c_void_p], ctypes.c_long
            )  # TestCooperativeLevel
            hr = coop(dev) & 0xFFFFFFFF
            if hr == 0:
                return True  # operational
            if hr != 0x88760869:  # not D3DERR_DEVICENOTRESET -> cannot reset yet
                return False
            reset = _vtable_fn(
                dev,
                16,
                [
                    ctypes.c_void_p,  # Reset (slot 16)
                    ctypes.POINTER(_D3DPresentParameters),
                ],
                ctypes.c_long,
            )
            return reset(dev, ctypes.byref(self._pp)) == 0
        except OSError:
            return False

    def pump_messages(self) -> None:
        """Pump pending Win32 messages; no-op off Windows."""
        if sys.platform != "win32":
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
            msg = (ctypes.c_byte * 48)()
            while user32.PeekMessageW(msg, None, 0, 0, 1):
                user32.DispatchMessageW(msg)
        except OSError:
            return

    def teardown(self) -> None:
        """Destroy fixture window; never raises (failure recorded as caveat note)."""
        if self.hwnd and sys.platform == "win32":
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
                user32.DestroyWindow(self.hwnd)
            except OSError as err:
                self.teardown_note = "teardown caveat: DestroyWindow failed (%s)" % (
                    err,
                )
        self.hwnd = 0
        self.device = None
        self.d3d = None


def _client_size(hwnd: int, fallback_w: int, fallback_h: int) -> tuple[int, int]:
    """Return the client width/height for hwnd via GetClientRect.

    Args:
        hwnd: Target window handle.
        fallback_w: Width used when the rect query fails.
        fallback_h: Height used when the rect query fails.

    Returns:
        (width, height) tuple in pixels.
    """
    if sys.platform != "win32" or not hwnd:
        return (fallback_w, fallback_h)
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        rect = _Rect()
        user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Rect)]
        user32.GetClientRect.restype = ctypes.c_int
        if user32.GetClientRect(hwnd, ctypes.byref(rect)):
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w > 0 and h > 0:
                return (w, h)
    except OSError:
        pass
    return (fallback_w, fallback_h)


def _read_dibits(hdc_mem: int, hbmp: int, width: int, height: int) -> bytes:
    """Read pixels from a GDI bitmap via GetDIBits.

    Args:
        hdc_mem: Memory DC holding the bitmap.
        hbmp: Bitmap handle to read.
        width: Image width in pixels.
        height: Image height in pixels.

    Returns:
        BGRA 32-bit buffer (zero-filled when the call fails).
    """
    buf = (ctypes.c_byte * (width * height * 4))()
    try:
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined]
        bmi = _BitmapInfo()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        gdi32.GetDIBits.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.POINTER(_BitmapInfo),
            ctypes.c_uint,
        ]
        gdi32.GetDIBits.restype = ctypes.c_int
        gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buf, ctypes.byref(bmi), 0)
    except OSError:
        pass
    return bytes(buf)


def capture_bitblt(hwnd: int) -> CaptureResult:
    """Attempt window client capture via GDI BitBlt.

    Args:
        hwnd: Target window handle (0 means no window).

    Returns:
        CaptureResult with VERIFIED or a negative-result status.
    """
    width, height = _client_size(hwnd, 400, 300)
    if sys.platform != "win32" or not hwnd:
        return CaptureResult(
            "BitBlt", False, "ENVIRONMENT_LIMITED", width, height, b"", "no window"
        )
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined]
        hdc_win = user32.GetDC(hwnd)
        if not hdc_win:
            return CaptureResult(
                "BitBlt", False, "GETDC_FAILED", width, height, b"", "GetDC failed"
            )
        hdc_mem = 0
        hbmp = 0
        hbmp_old = 0
        try:
            hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
            hbmp = gdi32.CreateCompatibleBitmap(hdc_win, width, height)
            if not hdc_mem or not hbmp:
                return CaptureResult(
                    "BitBlt",
                    False,
                    "CALL_FAILED",
                    width,
                    height,
                    b"",
                    "compatible DC/bitmap failed",
                )
            hbmp_old = gdi32.SelectObject(hdc_mem, hbmp)
            blt_ok = gdi32.BitBlt(
                hdc_mem, 0, 0, width, height, hdc_win, 0, 0, 0x00CC0020
            )
            raw = _read_dibits(hdc_mem, hbmp, width, height)
            if not blt_ok:
                return CaptureResult(
                    "BitBlt", False, "CALL_FAILED", width, height, raw, "BitBlt failed"
                )
        finally:
            try:
                if hbmp_old:
                    gdi32.SelectObject(hdc_mem, hbmp_old)
                if hbmp:
                    gdi32.DeleteObject(hbmp)
                if hdc_mem:
                    gdi32.DeleteDC(hdc_mem)
            except OSError:
                pass
            try:
                user32.ReleaseDC(hwnd, hdc_win)
            except OSError:
                pass
        if is_black_frame(raw):
            return CaptureResult(
                "BitBlt", False, "BLACK_FRAME_REJECTED", width, height, raw, ""
            )
        ok, _ = verify_captured_pattern(raw, width, height, _default_quadrants())
        if ok:
            return CaptureResult("BitBlt", True, "VERIFIED", width, height, raw, "")
        return CaptureResult(
            "BitBlt", False, "CONTENT_MISMATCH", width, height, raw, ""
        )
    except OSError as err:
        return CaptureResult(
            "BitBlt", False, "ENVIRONMENT_LIMITED", width, height, b"", str(err)
        )


def capture_printwindow(hwnd: int) -> CaptureResult:
    """Attempt window client capture via PrintWindow with PW_RENDERFULLCONTENT.

    Args:
        hwnd: Target window handle (0 means no window).

    Returns:
        CaptureResult with VERIFIED or a negative-result status.
    """
    name = "PrintWindow_PW_RENDERFULLCONTENT"
    width, height = _client_size(hwnd, 400, 300)
    if sys.platform != "win32" or not hwnd:
        return CaptureResult(
            name, False, "ENVIRONMENT_LIMITED", width, height, b"", "no window"
        )
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined]
        hdc_screen = user32.GetDC(None)
        hdc_mem = 0
        hbmp = 0
        hbmp_old = 0
        try:
            hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
            hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
            if not hdc_mem or not hbmp:
                return CaptureResult(
                    name,
                    False,
                    "CALL_FAILED",
                    width,
                    height,
                    b"",
                    "compatible DC/bitmap failed",
                )
            hbmp_old = gdi32.SelectObject(hdc_mem, hbmp)
            pw_ok = user32.PrintWindow(hwnd, hdc_mem, 0x00000002)
            raw = _read_dibits(hdc_mem, hbmp, width, height)
            if not pw_ok:
                return CaptureResult(
                    name, False, "CALL_FAILED", width, height, raw, "PrintWindow failed"
                )
        finally:
            try:
                if hbmp_old:
                    gdi32.SelectObject(hdc_mem, hbmp_old)
                if hbmp:
                    gdi32.DeleteObject(hbmp)
                if hdc_mem:
                    gdi32.DeleteDC(hdc_mem)
            except OSError:
                pass
            try:
                user32.ReleaseDC(None, hdc_screen)
            except OSError:
                pass
        if is_black_frame(raw):
            return CaptureResult(
                name, False, "BLACK_FRAME_REJECTED", width, height, raw, ""
            )
        ok, _ = verify_captured_pattern(raw, width, height, _default_quadrants())
        if ok:
            return CaptureResult(name, True, "VERIFIED", width, height, raw, "")
        return CaptureResult(name, False, "CONTENT_MISMATCH", width, height, raw, "")
    except OSError as err:
        return CaptureResult(
            name, False, "ENVIRONMENT_LIMITED", width, height, b"", str(err)
        )


def capture_wgc(hwnd: int) -> CaptureResult:
    """Attempt capture via Windows.Graphics.Capture / Desktop Duplication probe.

    Args:
        hwnd: Target window handle (unused; honesty probe only).

    Returns:
        CaptureResult, always a negative-result status via ctypes-only path.
    """
    name = "Windows.Graphics.Capture"
    if sys.platform != "win32":
        return CaptureResult(
            name, False, "UNSUPPORTED_OS_BUILD", 400, 300, b"", "non-Windows"
        )
    try:
        build = sys.getwindowsversion().build  # type: ignore[attr-defined]
    except AttributeError:
        return CaptureResult(
            name, False, "UNSUPPORTED_OS_BUILD", 400, 300, b"", "unknown build"
        )
    if build < 17134:
        return CaptureResult(
            name, False, "UNSUPPORTED_OS_BUILD", 400, 300, b"", "build %s" % (build,)
        )
    # ctypes-only WinRT probing is impractical -- record honestly.
    return CaptureResult(
        name,
        False,
        "ENVIRONMENT_LIMITED_CTYPES_ONLY",
        400,
        300,
        b"",
        "WinRT activation unavailable via stdlib ctypes",
    )


def _default_quadrants() -> dict[str, tuple[int, int, int]]:
    """Return expected quadrant RGB mapping.

    Returns:
        Mapping of quadrant names to RGB tuples.
    """
    return {
        "top_left": (255, 0, 0),
        "top_right": (0, 255, 0),
        "bottom_left": (0, 0, 255),
        "bottom_right": (255, 255, 0),
        "center": (255, 255, 255),
    }


def is_black_frame(pixel_bytes: bytes, threshold_ratio: float = 0.99) -> bool:
    """Return True if pixels are uniform black (RGB 0,0,0).

    Args:
        pixel_bytes: BGRA 32-bit buffer (4 bytes per pixel).
        threshold_ratio: Fraction of black pixels required.

    Returns:
        True when black-pixel fraction meets the threshold.
    """
    if not pixel_bytes:
        return True
    total = len(pixel_bytes) // 4
    if total == 0:
        return True
    black = 0
    for i in range(total):
        off = i * 4
        if (
            pixel_bytes[off] == 0
            and pixel_bytes[off + 1] == 0
            and pixel_bytes[off + 2] == 0
        ):
            black += 1
    return (black / total) >= threshold_ratio


def is_stale_frame(frame_a: bytes, frame_b: bytes) -> bool:
    """Return True if two sequential dynamic frames are identical.

    Args:
        frame_a: First frame buffer.
        frame_b: Second frame buffer.

    Returns:
        True when buffers are byte-identical.
    """
    return frame_a == frame_b


def _pixel_at(pixel_bytes: bytes, width: int, x: int, y: int) -> tuple[int, int, int]:
    """Read RGB pixel from BGRA buffer.

    Args:
        pixel_bytes: BGRA 32-bit buffer.
        width: Image width in pixels.
        x: Horizontal coordinate.
        y: Vertical coordinate.

    Returns:
        RGB tuple at the given coordinate.
    """
    off = (y * width + x) * 4
    b = pixel_bytes[off]
    g = pixel_bytes[off + 1]
    r = pixel_bytes[off + 2]
    return (r, g, b)


def _close(a: tuple[int, int, int], b: tuple[int, int, int], tol: int = 30) -> bool:
    """Compare RGB colors within tolerance.

    Args:
        a: First RGB color.
        b: Second RGB color.
        tol: Per-channel tolerance.

    Returns:
        True when all channels match within tolerance.
    """
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def verify_captured_pattern(
    pixel_bytes: bytes,
    width: int,
    height: int,
    expected_quadrants: dict[str, tuple[int, int, int]],
) -> tuple[bool, str]:
    """Verify known color quadrants in captured image buffer.

    Args:
        pixel_bytes: BGRA 32-bit buffer.
        width: Image width in pixels.
        height: Image height in pixels.
        expected_quadrants: Mapping top_left/top_right/bottom_left/bottom_right/center to RGB.

    Returns:
        (True, "ALL_QUADRANTS_AND_CENTER_MATCHED") on match else (False, "QUADRANT_MISMATCH").
    """
    pts = {
        "top_left": (int(width * 0.25), int(height * 0.25)),
        "top_right": (int(width * 0.75), int(height * 0.25)),
        "bottom_left": (int(width * 0.25), int(height * 0.75)),
        "bottom_right": (int(width * 0.75), int(height * 0.75)),
        "center": (int(width * 0.50), int(height * 0.50)),
    }
    for key, (x, y) in pts.items():
        expected = expected_quadrants.get(key)
        if expected is None:
            return (False, "QUADRANT_MISMATCH")
        actual = _pixel_at(pixel_bytes, width, x, y)
        if not _close(actual, tuple(expected)):
            return (False, "QUADRANT_MISMATCH")
    return (True, "ALL_QUADRANTS_AND_CENTER_MATCHED")


def calculate_timing_statistics(samples_ms: list[float]) -> dict[str, float]:
    """Calculate min, median, and max cost in ms.

    Args:
        samples_ms: Latency samples in milliseconds.

    Returns:
        Dict with min_ms/median_ms/max_ms (rounded 2dp) and samples_count.
    """
    if not samples_ms:
        return {"min_ms": 0.0, "median_ms": 0.0, "max_ms": 0.0, "samples_count": 0}
    return {
        "min_ms": round(min(samples_ms), 2),
        "median_ms": round(statistics.median(samples_ms), 2),
        "max_ms": round(max(samples_ms), 2),
        "samples_count": len(samples_ms),
    }


def benchmark_capture_cost(
    capture_func: typing.Callable[[], typing.Any], sample_count: int = 20
) -> dict[str, float]:
    """Collect repeated capture durations with warm-up; return timing stats.

    Args:
        capture_func: Zero-argument capture callable.
        sample_count: Number of timed samples.

    Returns:
        Dict with min_ms/median_ms/max_ms, samples_count, and skipped_samples.
    """
    skipped = 0
    try:
        capture_func()
    except OSError:
        skipped += 1
    samples: list[float] = []
    for _ in range(sample_count):
        t0 = time.perf_counter()
        try:
            capture_func()
        except OSError:
            skipped += 1
        samples.append((time.perf_counter() - t0) * 1000.0)
    stats = calculate_timing_statistics(samples)
    stats["skipped_samples"] = skipped
    return stats


def format_fixture_line(device_created: bool, adapter: str, driver: str) -> str:
    """Format the fixture acceleration line honestly from real device state.

    Args:
        device_created: True only when a real HAL device was created.
        adapter: Adapter description (may be empty when unknown).
        driver: Driver version string (may be empty when unknown).

    Returns:
        FIXTURE_ACCELERATION line: OK only with a device, else ENVIRONMENT_LIMITED.
    """
    adapter_name = adapter or "unknown adapter"
    driver_ver = driver or "unknown driver"
    if device_created:
        return (
            "FIXTURE_ACCELERATION: Direct3D9 HAL -> OK (device=D3DDEVTYPE_HAL, "
            "adapter=%s, driver=%s)" % (adapter_name, driver_ver)
        )
    return (
        "FIXTURE_ACCELERATION: Direct3D9 HAL -> ENVIRONMENT_LIMITED "
        "(no HAL device; adapter=%s, driver=%s)" % (adapter_name, driver_ver)
    )


def format_verdict_lines(
    backend_results: dict[str, CaptureResult],
    working_backend: str,
    timing_stats: dict[str, float],
    modality: str,
    gpu_caveats: list[str],
) -> list[str]:
    """Format standardized verdict lines for stdout.

    Args:
        backend_results: Per-backend CaptureResult mapping.
        working_backend: Name of verified backend or "" when none.
        timing_stats: Dict with min_ms/median_ms/max_ms/samples_count.
        modality: "interactive" or "detached".
        gpu_caveats: GPU/driver caveat strings.

    Returns:
        Ordered verdict line strings.
    """
    lines: list[str] = []
    device_created = bool(working_backend) or any(
        getattr(r, "success", False) for r in backend_results.values()
    )
    lines.append(
        format_fixture_line(device_created, "unknown adapter", "unknown driver")
    )
    for backend in [
        "BitBlt",
        "PrintWindow_PW_RENDERFULLCONTENT",
        "Windows.Graphics.Capture",
    ]:
        res = backend_results.get(backend)
        status = res.status if res is not None else "NOT_ATTEMPTED"
        if status == "BLACK_FRAME_REJECTED":
            lines.append(
                "CAPTURE_BACKEND: %s -> BLACK_FRAME_REJECTED "
                "(M1 VC5 negative result recorded)" % (backend,)
            )
        elif status == "VERIFIED":
            lines.append(
                "CAPTURE_BACKEND: %s -> OK (pattern verified, M1 VC5 match)"
                % (backend,)
            )
        else:
            lines.append(
                "CAPTURE_BACKEND: %s -> NEGATIVE_RESULT (%s, M1 VC5 negative result recorded)"
                % (backend, status)
            )
    if working_backend:
        lines.append("WORKING_BACKEND: %s" % (working_backend,))
        stats = timing_stats or {}
        lines.append(
            "CAPTURE_LATENCY_MS: min=%s ms, median=%s ms, max=%s ms (sample=%s)"
            % (
                stats.get("min_ms", 0.0),
                stats.get("median_ms", 0.0),
                stats.get("max_ms", 0.0),
                stats.get("samples_count", 0),
            )
        )
    else:
        lines.append(
            "WORKING_BACKEND: NONE (All probed backends rejected or unsupported)"
        )
    lines.append("EXECUTION_MODALITY: %s" % (modality,))
    for caveat in gpu_caveats:
        lines.append("ENVIRONMENT_CAVEAT: %s" % (caveat,))
    if working_backend:
        lines.append("VERDICT: ALL_AXES_PASSED")
    else:
        lines.append("VERDICT: NEGATIVE_RESULT_RECORDED")
    return lines


def detect_modality() -> str:
    """Detect interactive vs detached session via SM_REMOTESESSION.

    Returns:
        'interactive' or 'detached'.
    """
    if sys.platform != "win32":
        return "detached"
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        remote = int(user32.GetSystemMetrics(0x1000))
        return "detached" if remote else "interactive"
    except OSError:
        return "detached"


def run_probe() -> int:
    """Probe entry point coordinating fixture, captures, benchmarks, and verdicts.

    Returns:
        Process exit code (0 on verdict printed, 1 on probe failure).
    """
    modality = detect_modality()
    caveats: list[str] = []
    backend_results: dict[str, CaptureResult] = {}
    working = ""
    stats: dict[str, float] = {}
    adapter = "unknown adapter"
    driver = "unknown driver"
    device_created = False
    try:
        fixture = D3DFixture()
        if sys.platform == "win32":
            ok = fixture.initialize_d3d()
            if ok:
                device_created = True
                adapter = fixture.adapter_name or adapter
                driver = fixture.driver_version or driver
                caveats.append("GPU: %s; Driver: %s" % (adapter, driver))
                if fixture.adapter_name.endswith(
                    "(software vertex processing fallback)"
                ):
                    caveats.append("software vertex processing fallback used")
                fixture.render_known_pattern()
                fixture.show_window()
                fixture.pump_messages()
                time.sleep(0.5)  # let DWM present the frame before capture
                for _ in range(20):  # wait for / reset a lost device
                    if fixture.reset_if_lost():
                        break
                    time.sleep(0.1)
                    fixture.pump_messages()
                else:
                    caveats.append(
                        "D3D9 device lost and not resettable in this session"
                    )
                fixture.render_known_pattern()
                fixture.pump_messages()
                backend_results["BitBlt"] = capture_bitblt(fixture.hwnd)
                backend_results["PrintWindow_PW_RENDERFULLCONTENT"] = (
                    capture_printwindow(fixture.hwnd)
                )
                backend_results["Windows.Graphics.Capture"] = capture_wgc(fixture.hwnd)
                for name in [
                    "BitBlt",
                    "PrintWindow_PW_RENDERFULLCONTENT",
                    "Windows.Graphics.Capture",
                ]:
                    res = backend_results[name]
                    if res.success and res.status == "VERIFIED":
                        working = name
                        break
                if working == "BitBlt":
                    stats = benchmark_capture_cost(
                        lambda: capture_bitblt(fixture.hwnd), 20
                    )
                elif working == "PrintWindow_PW_RENDERFULLCONTENT":
                    stats = benchmark_capture_cost(
                        lambda: capture_printwindow(fixture.hwnd), 20
                    )
                fixture.teardown()
                if fixture.teardown_note:
                    caveats.append(fixture.teardown_note)
            else:
                caveats.append(
                    "ENVIRONMENT_LIMITED: D3D9 fixture unavailable (headless or no GPU)"
                )
                backend_results = {
                    "BitBlt": CaptureResult("BitBlt", False, "ENVIRONMENT_LIMITED"),
                    "PrintWindow_PW_RENDERFULLCONTENT": CaptureResult(
                        "PrintWindow_PW_RENDERFULLCONTENT", False, "ENVIRONMENT_LIMITED"
                    ),
                    "Windows.Graphics.Capture": capture_wgc(0),
                }
        else:
            caveats.append("ENVIRONMENT_LIMITED: non-Windows platform; no D3D fixture")
            backend_results = {
                "BitBlt": CaptureResult("BitBlt", False, "ENVIRONMENT_LIMITED"),
                "PrintWindow_PW_RENDERFULLCONTENT": CaptureResult(
                    "PrintWindow_PW_RENDERFULLCONTENT", False, "ENVIRONMENT_LIMITED"
                ),
                "Windows.Graphics.Capture": capture_wgc(0),
            }
    except Exception as err:
        print("PROBE_FAILURE: %s" % (err,), file=sys.stderr)
        return 1
    lines = format_verdict_lines(backend_results, working, stats, modality, caveats)
    # Enrich fixture line with real adapter info while preserving honesty.
    lines[0] = format_fixture_line(device_created, adapter, driver)
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(run_probe())
