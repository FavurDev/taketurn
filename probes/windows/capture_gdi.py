"""Standalone Windows GDI client-area capture probe (Sprint 2 Task 1).

Captures a benign Tkinter fixture window via the Win32 GDI chain
(GetDC/GetClientRect + CreateCompatibleDC + CreateCompatibleBitmap +
SelectObject + BitBlt + GetDIBits), verifies the rendered pattern while
rejecting black/stale frames, and records execution modality.

Stdlib only per ADR-013.
"""

# CHANGELOG:
# - Phase 1 Sprint 2: created GDI client-area capture probe with recorded verdicts.

import ctypes
import dataclasses
import sys
import time
import tkinter
import typing

API_CHAIN = (
    "GetDC/GetClientRect + CreateCompatibleDC + CreateCompatibleBitmap"
    " + SelectObject + BitBlt + GetDIBits"
)
SRCCOPY = 0x00CC0020
SM_REMOTESESSION = 0x1000
UOI_NAME = 2
GA_ROOT = 2
BG_COLOR = (34, 139, 34)
FG_COLOR = (255, 215, 0)


class RECT(ctypes.Structure):
    """Win32 RECT structure."""

    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    """Win32 BITMAPINFOHEADER structure."""

    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class BITMAPINFO(ctypes.Structure):
    """Win32 BITMAPINFO structure (header only, 32-bit BI_RGB)."""

    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]


class _DummyDLL:
    """Fallback handle when Win32 DLLs are unavailable (headless CI)."""

    def __getattr__(self, name: str) -> typing.Any:
        def _missing(*args: typing.Any, **kwargs: typing.Any) -> typing.Any:
            raise OSError(f"Win32 entry {name} unavailable on this platform")

        return _missing


def _load(name: str) -> typing.Any:
    try:
        return ctypes.WinDLL(name, use_last_error=True)  # type: ignore[attr-defined]
    except Exception:
        return _DummyDLL()


def _bind(handle: typing.Any, name: str, argtypes: list, restype: typing.Any) -> None:
    """Bind a Win32 entry point; tolerate missing entries on exotic handles."""
    try:
        func = getattr(handle, name)
    except AttributeError:
        print(f"NOTE: {name} unavailable; skipping bind", file=sys.stderr)
        return
    try:
        func.argtypes = argtypes
        func.restype = restype
    except Exception as err:
        print(f"NOTE: bind {name} failed ({err}); continuing", file=sys.stderr)


user32: typing.Any = _load("user32")
gdi32: typing.Any = _load("gdi32")

HWND = ctypes.c_void_p
HDC = ctypes.c_void_p
HBITMAP = ctypes.c_void_p
HGDIOBJ = ctypes.c_void_p
BOOL = ctypes.c_int

_bind(user32, "GetClientRect", [HWND, ctypes.POINTER(RECT)], BOOL)
_bind(user32, "GetDC", [HWND], HDC)
_bind(user32, "ReleaseDC", [HWND, HDC], ctypes.c_int)
_bind(user32, "GetAncestor", [HWND, ctypes.c_uint], HWND)
_bind(user32, "GetSystemMetrics", [ctypes.c_int], ctypes.c_int)
_bind(user32, "GetProcessWindowStation", [], HWND)
_bind(
    user32,
    "GetUserObjectInformationW",
    [HWND, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_uint)],
    BOOL,
)
_bind(gdi32, "CreateCompatibleDC", [HDC], HDC)
_bind(gdi32, "CreateCompatibleBitmap", [HDC, ctypes.c_int, ctypes.c_int], HBITMAP)
_bind(gdi32, "SelectObject", [HDC, HGDIOBJ], HGDIOBJ)
_bind(
    gdi32,
    "BitBlt",
    [
        HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint32,
    ],
    BOOL,
)
_bind(
    gdi32,
    "GetDIBits",
    [
        HDC,
        HBITMAP,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.POINTER(BITMAPINFO),
        ctypes.c_uint,
    ],
    ctypes.c_int,
)
_bind(gdi32, "DeleteObject", [HGDIOBJ], BOOL)
_bind(gdi32, "DeleteDC", [HDC], BOOL)


@dataclasses.dataclass
class CaptureResult:
    """Immutable record of a GDI capture attempt.

    Attributes:
        ok: True on successful capture, False on failure.
        api_chain: Concrete Win32 API chain used for capture.
        elapsed_ms: Per-capture cost in milliseconds.
        width: Captured client width in pixels.
        height: Captured client height in pixels.
        modality: Execution modality marker.
        buffer: Raw top-down BGRA bytes on success, None on failure.
        error: Failure reason on failure, None on success.
    """

    ok: bool
    api_chain: str = API_CHAIN
    elapsed_ms: float = 0.0
    width: int = 0
    height: int = 0
    modality: str = "unknown"
    buffer: bytes | None = None
    error: str | None = None


def detect_execution_modality() -> str:
    """Detect interactive vs detached Windows session.

    Returns:
        Modality string starting with interactive, detached, or unknown.
    """
    try:
        is_remote = user32.GetSystemMetrics(SM_REMOTESESSION)
    except Exception:
        is_remote = 0
    try:
        h_winsta = user32.GetProcessWindowStation()
    except Exception:
        return "unknown (GetProcessWindowStation failed)"
    if not h_winsta:
        return "unknown"
    try:
        buf = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_uint()
        success = user32.GetUserObjectInformationW(
            h_winsta, UOI_NAME, buf, 512, ctypes.byref(needed)
        )
    except Exception:
        return "unknown (GetUserObjectInformationW failed)"
    if not success:
        return "unknown (GetUserObjectInformationW failed)"
    name = buf.value
    if name.lower().startswith("winsta0"):
        if is_remote:
            return f"interactive (remote RDP session: {name})"
        return f"interactive (local console session: {name})"
    return f"detached (non-interactive station: {name})"


def is_black_frame(
    buffer: bytes, width: int, height: int, non_zero_ratio_threshold: float = 0.005
) -> bool:
    """Check whether a BGRA frame is black/unrendered.

    Args:
        buffer: Raw BGRA bytes (top-down).
        width: Frame width in pixels.
        height: Frame height in pixels.
        non_zero_ratio_threshold: Max lit-pixel ratio still considered black.

    Returns:
        True if the frame is black or undersized.
    """
    if len(buffer) < width * height * 4:
        return True
    non_zero = 0
    for i in range(0, width * height * 4, 4):
        if buffer[i] > 5 or buffer[i + 1] > 5 or buffer[i + 2] > 5:
            non_zero += 1
    return (non_zero / (width * height)) <= non_zero_ratio_threshold


def verify_rendered_pattern(
    buffer: bytes,
    width: int,
    height: int,
    expected_bg_color: tuple[int, int, int],
    expected_fg_color: tuple[int, int, int],
    tolerance: int = 15,
) -> bool:
    """Verify the fixture pattern (bg corners + fg center).

    Args:
        buffer: Raw BGRA bytes (top-down).
        width: Frame width in pixels.
        height: Frame height in pixels.
        expected_bg_color: Expected (R, G, B) background.
        expected_fg_color: Expected (R, G, B) foreground.
        tolerance: Per-channel tolerance.

    Returns:
        True if the known pattern is present.
    """
    if is_black_frame(buffer, width, height):
        return False
    for x, y in ((5, 5), (width - 6, 5)):
        i = (y * width + x) * 4
        b, g, r = buffer[i], buffer[i + 1], buffer[i + 2]
        if (
            abs(b - expected_bg_color[2]) > tolerance
            or abs(g - expected_bg_color[1]) > tolerance
            or abs(r - expected_bg_color[0]) > tolerance
        ):
            return False
    ci = (height // 2 * width + width // 2) * 4
    cb, cg, cr = buffer[ci], buffer[ci + 1], buffer[ci + 2]
    if (
        abs(cb - expected_fg_color[2]) <= tolerance
        and abs(cg - expected_fg_color[1]) <= tolerance
        and abs(cr - expected_fg_color[0]) <= tolerance
    ):
        return True
    return False


def capture_window_client_area(hwnd: int) -> CaptureResult:
    """Capture a window client area via the GDI BitBlt chain.

    Args:
        hwnd: Target top-level window handle.

    Returns:
        CaptureResult with pixel buffer on success.

    Raises:
        OSError: If any Win32 step fails (callers may catch).
    """
    rect = RECT()
    if not user32.GetClientRect(hwnd, rect):
        return CaptureResult(ok=False, error="Invalid client dimensions: 0x0")
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return CaptureResult(
            ok=False, error=f"Invalid client dimensions: {width}x{height}"
        )
    hdc_src = 0
    hdc_mem = 0
    hbm = 0
    old_hbm = 0
    start = time.perf_counter()
    try:
        hdc_src = user32.GetDC(hwnd)
        if not hdc_src:
            raise OSError("GetDC failed")
        hdc_mem = gdi32.CreateCompatibleDC(hdc_src)
        if not hdc_mem:
            raise OSError("CreateCompatibleDC failed")
        hbm = gdi32.CreateCompatibleBitmap(hdc_src, width, height)
        if not hbm:
            raise OSError("CreateCompatibleBitmap failed")
        old_hbm = gdi32.SelectObject(hdc_mem, hbm)
        if not gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_src, 0, 0, SRCCOPY):
            raise OSError("BitBlt failed")
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        bmi.bmiHeader.biSizeImage = width * height * 4
        pixel_buffer = (ctypes.c_ubyte * (width * height * 4))()
        lines = gdi32.GetDIBits(
            hdc_mem, hbm, 0, height, pixel_buffer, ctypes.byref(bmi), 0
        )
        if lines != height:
            raise OSError("GetDIBits failed to copy all scanlines")
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return CaptureResult(
            ok=True,
            elapsed_ms=elapsed_ms,
            width=width,
            height=height,
            buffer=bytes(pixel_buffer),
        )
    finally:
        if old_hbm and hdc_mem:
            try:
                gdi32.SelectObject(hdc_mem, old_hbm)
            except Exception:
                pass
        if hbm:
            try:
                gdi32.DeleteObject(hbm)
            except Exception:
                pass
        if hdc_mem:
            try:
                gdi32.DeleteDC(hdc_mem)
            except Exception:
                pass
        if hdc_src:
            try:
                user32.ReleaseDC(hwnd, hdc_src)
            except Exception:
                pass


def format_verdict(
    api_name: str,
    status: str,
    cost_ms: float,
    modality: str,
    limitations: str,
    content_status: str,
) -> str:
    """Format the observable per-axis verdict line.

    Args:
        api_name: Concrete API chain used.
        status: OK or FAIL.
        cost_ms: Per-capture cost in milliseconds.
        modality: Execution modality marker.
        limitations: Known limitations string.
        content_status: Content verification outcome.

    Returns:
        Formatted verdict string.
    """
    return (
        f"CLIENT_AREA_CAPTURE: {api_name} -> {status}"
        f" (cost: {cost_ms:.2f} ms, content: {content_status},"
        f" modality: {modality}, limitations: {limitations})"
    )


def run_probe() -> int:
    """Create the fixture, capture, verify, and print the verdict.

    Returns:
        Exit code 0 on pattern-verified capture, 1 otherwise.
    """
    modality = detect_execution_modality()
    if modality.startswith("detached"):
        print(
            "WARNING: Running in detached session. Interactive fixture window"
            " rendering may be throttled or invisible by OS compositor."
        )
    root = tkinter.Tk()
    root.title("TakeTurn_GDI_Capture_Fixture")
    root.geometry("300x200")
    root.configure(bg="#228B22")
    label = tkinter.Label(root, bg="#FFD700", width=10, height=5)
    label.place(relx=0.5, rely=0.5, anchor="center")
    root.update_idletasks()
    root.update()
    time.sleep(0.1)
    try:
        hwnd = int(user32.GetAncestor(root.winfo_id(), GA_ROOT))
    except Exception:
        hwnd = int(root.winfo_id())
    if not hwnd:
        hwnd = int(root.winfo_id())
    try:
        result = capture_window_client_area(hwnd)
        if not result.ok:
            verdict = format_verdict(
                API_CHAIN,
                "FAIL",
                result.elapsed_ms,
                modality,
                "none",
                f"Capture failed: {result.error}",
            )
            print(verdict)
            return 1
        assert result.buffer is not None
        if is_black_frame(result.buffer, result.width, result.height):
            verdict = format_verdict(
                API_CHAIN,
                "FAIL",
                result.elapsed_ms,
                modality,
                "none",
                "ObservationError: black frame detected",
            )
            print(verdict)
            return 1
        if not verify_rendered_pattern(
            result.buffer, result.width, result.height, BG_COLOR, FG_COLOR
        ):
            verdict = format_verdict(
                API_CHAIN,
                "FAIL",
                result.elapsed_ms,
                modality,
                "none",
                "ObservationError: stale or mismatched frame detected",
            )
            print(verdict)
            return 1
        print(
            format_verdict(
                API_CHAIN, "OK", result.elapsed_ms, modality, "none", "pattern verified"
            )
        )
        return 0
    except Exception as err:
        print(
            format_verdict(
                API_CHAIN, "FAIL", 0.0, modality, "none", f"Capture failed: {err}"
            )
        )
        return 1
    finally:
        try:
            root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(run_probe())
