"""Red-phase tests for PrintWindow capture fallback chain (Gauntlet 4a3c800c)."""

from __future__ import annotations

import pytest

from taketurn.window.adapters import windows_capture
from taketurn.window.adapters import windows_types as _types


def _bounds(handle: str):
    from types import SimpleNamespace

    return SimpleNamespace(client=SimpleNamespace(width=4, height=4))


def _lit_bgra(w: int = 4, h: int = 4) -> bytes:
    buf = bytearray()
    for i in range(w * h):
        buf += bytes([10 + i, 20 + i, 30 + i, 255])
    return bytes(buf)


class _FakeGdi:
    def __init__(self, pixels: bytes, bitblt_ret: int = 1):
        self.pixels = pixels
        self.bitblt_calls = 0
        self.bitblt_ret = bitblt_ret

    def CreateCompatibleDC(self, hdc):  # noqa: N802
        return 11

    def CreateCompatibleBitmap(self, hdc, w, h):  # noqa: N802
        return 22

    def SelectObject(self, dc, bmp):  # noqa: N802
        return 33

    def BitBlt(self, *a, **k):  # noqa: N802
        self.bitblt_calls += 1
        return self.bitblt_ret

    def GetDIBits(self, *a, **k):  # noqa: N802
        import ctypes

        # args: (mem_dc, bitmap, 0, cap_h, buffer, byref(bmi), 0)
        buf = a[4]
        n = len(self.pixels)
        try:
            ctypes.memmove(buf, self.pixels, n)
        except Exception:
            pass
        return 4

    def DeleteObject(self, o):  # noqa: N802
        return True

    def DeleteDC(self, dc):  # noqa: N802
        return True


class _FakeUser32:
    def __init__(self, pw_results: list, gdi: _FakeGdi):
        self.pw_results = list(pw_results)
        self.pw_calls: list = []
        self.gdi = gdi

    def IsWindow(self, hwnd):  # noqa: N802
        return True

    def GetDC(self, hwnd):  # noqa: N802
        return 44

    def PrintWindow(self, hwnd, dc, flags):  # noqa: N802
        self.pw_calls.append(flags)
        return self.pw_results.pop(0) if self.pw_results else 0

    def ReleaseDC(self, hwnd, hdc):  # noqa: N802
        return True


def test_printwindow_success_selected_over_bitblt(monkeypatch):
    # Arrange
    from taketurn.window.adapters.windows_capture import capture_gdi_impl

    gdi = _FakeGdi(_lit_bgra())
    user32 = _FakeUser32([1], gdi)
    monkeypatch.setattr(_types, "_load_user32", lambda: user32)
    monkeypatch.setattr(_types, "_load_gdi32", lambda: gdi)
    # Act
    pixels, w, h = capture_gdi_impl(1234, "win_1", None, _bounds)
    # Assert
    assert (w, h) == (4, 4)
    assert pixels == _lit_bgra()
    assert gdi.bitblt_calls == 0


def test_printwindow_black_pixels_falls_back_to_bitblt(monkeypatch):
    # Arrange
    from taketurn.window.adapters.windows_capture import capture_gdi_impl

    black = bytes(4 * 4 * 4)
    gdi = _FakeGdi(black)
    user32 = _FakeUser32([1, 1], gdi)
    monkeypatch.setattr(_types, "_load_user32", lambda: user32)
    monkeypatch.setattr(_types, "_load_gdi32", lambda: gdi)
    orig_bgra = getattr(windows_capture, "_is_substantive_bgra", None)
    calls = {"n": 0}

    def fake_substantive(raw, w, h, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return False
        return True

    if orig_bgra is not None:
        monkeypatch.setattr(windows_capture, "_is_substantive_bgra", fake_substantive)
    else:
        # red phase: helper does not exist yet; force failure path visibility
        pytest.fail("ModuleNotFoundError: _is_substantive_bgra not implemented")
    # Act
    gdi.pixels = _lit_bgra()
    pixels, w, h = capture_gdi_impl(1234, "win_1", None, _bounds)
    # Assert
    assert user32.pw_calls[0] == 2
    assert gdi.bitblt_calls >= 1
    assert pixels == _lit_bgra()


def test_printwindow_failure_falls_back_to_bitblt(monkeypatch):
    # Arrange
    from taketurn.window.adapters.windows_capture import capture_gdi_impl

    gdi = _FakeGdi(_lit_bgra())
    user32 = _FakeUser32([0, 0], gdi)
    monkeypatch.setattr(_types, "_load_user32", lambda: user32)
    monkeypatch.setattr(_types, "_load_gdi32", lambda: gdi)
    # Act
    pixels, w, h = capture_gdi_impl(1234, "win_1", None, _bounds)
    # Assert
    assert user32.pw_calls == [2, 0]
    assert gdi.bitblt_calls == 1
    assert pixels == _lit_bgra()


def test_bitblt_blank_does_not_shadow_substantive_legacy(monkeypatch):
    # Arrange
    from taketurn.window.adapters.windows_capture import capture_gdi_impl

    legacy = _lit_bgra()
    blank = bytes(4 * 4 * 4)

    class _SeqGdi(_FakeGdi):
        def __init__(self) -> None:
            super().__init__(legacy)
            self.reads = 0

        def GetDIBits(self, *a, **k):  # noqa: N802
            import ctypes

            self.reads += 1
            buf = a[4]
            payload = legacy if self.reads <= 2 else blank
            try:
                ctypes.memmove(buf, payload, len(payload))
            except Exception:
                pass
            return 4

    gdi = _SeqGdi()
    user32 = _FakeUser32([1, 1], gdi)
    monkeypatch.setattr(_types, "_load_user32", lambda: user32)
    monkeypatch.setattr(_types, "_load_gdi32", lambda: gdi)
    orig = windows_capture._is_substantive_bgra
    states = {"n": 0}

    def seq_substantive(raw, w, h, *a, **k):
        states["n"] += 1
        if states["n"] == 1:
            return False
        if states["n"] == 2:
            return True
        return orig(raw, w, h, *a, **k)

    monkeypatch.setattr(windows_capture, "_is_substantive_bgra", seq_substantive)
    # Act
    pixels, w, h = capture_gdi_impl(1234, "win_1", None, _bounds)
    # Assert
    assert pixels == legacy
    assert gdi.bitblt_calls == 1


def test_substantive_bgra_rejects_uniform_and_accepts_variance():
    # Arrange
    from taketurn.window.adapters.windows_capture import _is_substantive_bgra

    black = bytes(4 * 4 * 4)
    red = bytes([0, 0, 255, 255] * 16)
    lit = _lit_bgra()
    # Act / Assert
    assert _is_substantive_bgra(black, 4, 4) is False
    assert _is_substantive_bgra(red, 4, 4) is False
    assert _is_substantive_bgra(lit, 4, 4) is True
    assert _is_substantive_bgra(b"\x00\x01", 4, 4) is False
