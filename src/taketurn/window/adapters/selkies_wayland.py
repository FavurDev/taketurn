"""Selkies S1 Wayland window platform adapter (FR-1, FR-2, IR-S-004, IR-S-033).

Implements :class:`~taketurn.window.adapters.base.WindowPlatformAdapter` for
the ``selkies-wayland`` container (``labwc`` compositor, Xwayland on
``DISPLAY=:0``, loopback Computer Use API on ``http://127.0.0.1:5000/``).

Features:
    - Loopback-only Computer Use API client via :mod:`.selkies_cu`.
    - Xwayland window enumeration (``xwininfo -root -tree`` on ``DISPLAY=:0``)
      producing deterministic :class:`~taketurn.window.models.WindowInfo`
      identities and geometry.
    - Host-wide input serialization lock (file lock under ``storage_root`` plus
      per-path in-process mutex) always released in a ``finally`` block.
    - Stdlib-only PNG decoding for the 2 fps frame-fallback capture path.
    - Typed :class:`~taketurn.errors.CapabilityUnavailableError` (TT-090)
      refusals for recording tap, audio, and accessibility tree (S1 scope).
"""

# CHANGELOG:
# - Phase 8 Sprint 2 Task 2: Created SelkiesWaylandAdapter (FR-1, FR-2, IR-S-004, IR-S-033).

from __future__ import annotations

import contextlib
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.errors import (
    CapabilityUnavailableError,
    InputRejectedError,
    ObservationError,
    WindowNotFoundError,
)
from taketurn.window.adapters.base import (
    AdapterCapabilityProfile,
    BoundsPair,
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowAdapterError,
)
from taketurn.window.adapters.selkies_cu import (
    DEFAULT_CU_BASE_URL,
    CuClient,
    CuTransport,
)
from taketurn.window.models import (
    Bounds,
    CapturedImage,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)

_PNG_SIGNATURE: bytes = b"\x89PNG\r\n\x1a\n"
_DEFAULT_DISPLAY: str = ":0"
_DEFAULT_FALLBACK_FPS: float = 2.0
_LOCK_FILENAME: str = "selkies-input.lock"
_UNKNOWN_PID_SENTINEL: int = 2147483647
_DEFAULT_LOCK_TIMEOUT_S: float = 30.0
_XPROP_PID_RE = re.compile(r"_NET_WM_PID\([^)]*\)\s*=\s*(\d+)")
_ROOT_GEOM_RE = re.compile(
    r"^\s*xwininfo:\s+Window id:\s+0x[0-9a-fA-F]+.*?\b(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", re.MULTILINE
)

_UNSUPPORTED_CAPABILITIES: tuple[tuple[str, str], ...] = (
    (
        "recording_tap",
        "Selkies S1 does not ship the pixelflux recording tap "
        "(/tmp/pixelflux_record absent in S0 discovery); deferred to 1.1.",
    ),
    ("audio", "Selkies S1 does not ship audio capture; deferred to 1.1."),
    (
        "accessibility_tree",
        "Selkies S1 does not ship accessibility tree inspection; deferred to 1.1.",
    ),
)

_XWININFO_LINE_RE = re.compile(
    r"^\s*(0x[0-9a-fA-F]+)\s+"
    r'(?:"([^"]*)"|\(has no name\)):\s+'
    r'\((?:"([^"]*)"|\(none\))\s+(?:"([^"]*)"|\(none\))\)\s+'
    r"(\d+)x(\d+)([+-]\d+)([+-]\d+)"
)


def _unsupported_capability_evidence(feature: str) -> str | None:
    """Return S1 refusal evidence for ``feature``, or None if not in the S1 refusal set."""
    for name, evidence in _UNSUPPORTED_CAPABILITIES:
        if name == feature:
            return evidence
    return None


class _HostLockRegistry:
    """Process-local per-path mutex registry layered over OS file locks.

    Windows ``msvcrt.locking`` fails with ``OSError`` when two threads in the
    same process contend on the same byte range. Holding a per-path
    ``threading.Lock`` first guarantees in-process serialization and prevents
    infinite spin loops while the OS file lock still serializes across
    separate processes.
    """

    _guard: ClassVar[threading.Lock] = threading.Lock()
    _locks: ClassVar[dict[str, threading.Lock]] = {}

    @classmethod
    def get(cls, lock_path: Path) -> threading.Lock:
        """Return the process-local mutex for ``lock_path``."""
        key = str(lock_path.resolve())
        with cls._guard:
            lock = cls._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                cls._locks[key] = lock
            return lock


@contextlib.contextmanager
def _acquire_host_input_lock(
    lock_path: Path,
    timeout_s: float = _DEFAULT_LOCK_TIMEOUT_S,
) -> Iterator[None]:
    """Acquire the host-wide OS file lock and always release it in ``finally``.

    Acquires a per-path in-process ``threading.Lock`` before the OS file lock so
    same-process threads serialize cleanly on Windows, and bounds the Windows
    ``msvcrt.locking`` retry loop with ``timeout_s`` so contention cannot spin
    forever.

    Args:
        lock_path: Path to the lock file under ``storage_root``.
        timeout_s: Maximum seconds to wait for lock acquisition before raising
            :class:`WindowAdapterError`.

    Yields:
        Control while the caller holds exclusive host-wide input access.
    """
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    thread_lock = _HostLockRegistry.get(lock_path)
    if not thread_lock.acquire(timeout=timeout_s):
        err = TimeoutError(
            f"Timed out after {timeout_s}s waiting for in-process input lock {lock_path}"
        )
        raise WindowAdapterError(err, str(err)) from err
    try:
        fh = lock_path.open("a+b")
        locked_os = False
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0, os.SEEK_END)
                if fh.tell() == 0:
                    fh.write(b"\x00")
                    fh.flush()
                deadline = time.monotonic() + timeout_s
                while True:
                    fh.seek(0)
                    try:
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        locked_os = True
                        break
                    except OSError as exc:
                        if time.monotonic() >= deadline:
                            err = TimeoutError(
                                f"Timed out after {timeout_s}s waiting for host input lock {lock_path}: {exc}"
                            )
                            raise WindowAdapterError(err, str(err)) from exc
                        time.sleep(0.002)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                locked_os = True
            yield
        finally:
            try:
                if locked_os:
                    if sys.platform == "win32":
                        import msvcrt

                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            finally:
                fh.close()
    finally:
        thread_lock.release()


@dataclass(frozen=True)
class _ParsedWindowEntry:
    """Internal parsed xwininfo entry pairing WindowInfo with screen geometry."""

    info: WindowInfo
    x: int
    y: int
    width: int
    height: int
    pid_known: bool = False


def _parse_root_geometry(output: str) -> Bounds | None:
    """Extract root window geometry from ``xwininfo -root -tree`` output if present."""
    match = _ROOT_GEOM_RE.search(output)
    if match is None:
        return None
    width, height, x, y = (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        int(match.group(4)),
    )
    if width <= 0 or height <= 0:
        return None
    return Bounds(x=x, y=y, width=width, height=height, space=CoordinateSpace.SCREEN)


def _parse_xwininfo_entries(
    output: str,
    pid_resolver: Callable[[str], int | None] | None = None,
) -> list[_ParsedWindowEntry]:
    """Parse ``xwininfo -root -tree`` output into named window entries with geometry."""
    entries: list[_ParsedWindowEntry] = []
    seen_handles: set[str] = set()
    for line in output.splitlines():
        match = _XWININFO_LINE_RE.match(line)
        if not match:
            continue
        handle, title, wm_instance, wm_class, w_s, h_s, x_s, y_s = match.groups()
        if title is None or not title:
            continue
        width = int(w_s)
        height = int(h_s)
        if width <= 0 or height <= 0:
            continue
        x = int(x_s)
        y = int(y_s)
        norm_handle = handle.lower()
        if norm_handle in seen_handles:
            continue
        seen_handles.add(norm_handle)
        proc_name = wm_class or wm_instance or None
        resolved_pid = pid_resolver(norm_handle) if pid_resolver is not None else None
        if resolved_pid is not None and resolved_pid > 0:
            pid_known = True
            process_id = resolved_pid
        else:
            pid_known = False
            process_id = _UNKNOWN_PID_SENTINEL
        info = WindowInfo(
            handle=norm_handle,
            process_id=process_id,
            process_name=proc_name,
            title=title,
            client_size=Size(width=width, height=height),
            is_visible=(x + width > 0 and y + height > 0),
            is_minimized=False,
        )
        entries.append(
            _ParsedWindowEntry(
                info=info,
                x=x,
                y=y,
                width=width,
                height=height,
                pid_known=pid_known,
            )
        )
    entries.sort(key=lambda e: int(e.info.handle, 16))
    return entries


def parse_xwininfo_tree(
    output: str,
    pid_resolver: Callable[[str], int | None] | None = None,
) -> list[WindowInfo]:
    """Parse ``xwininfo -root -tree`` text into deterministic WindowInfo records.

    Args:
        output: Raw stdout text from ``xwininfo -root -tree``.
        pid_resolver: Optional callable mapping a normalized handle to an owning
            PID (``int | None``).

    Returns:
        List of :class:`~taketurn.window.models.WindowInfo` sorted by handle.
    """
    return [entry.info for entry in _parse_xwininfo_entries(output, pid_resolver=pid_resolver)]


def _paeth_predictor(a: int, b: int, c: int) -> int:
    """Compute PNG Paeth filter predictor."""
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_rgba(png_bytes: bytes) -> tuple[int, int, bytes]:
    """Decode an 8-bit PNG byte stream into ``(width, height, rgba_bytes)``.

    Stdlib-only implementation supporting grayscale (0), RGB (2),
    grayscale+alpha (4), and RGBA (6) non-interlaced PNGs with filter types 0-4.

    Args:
        png_bytes: Raw PNG file bytes.

    Returns:
        Tuple of ``(width, height, rgba32_bytes)``.

    Raises:
        ObservationError: If the bytes are not a valid supported PNG.
    """
    if len(png_bytes) < 24 or png_bytes[:8] != _PNG_SIGNATURE:
        raise ObservationError(
            backend="selkies-wayland",
            reason="invalid_png: Selkies CU API returned bytes without a valid PNG signature",
        )
    offset = 8
    width = 0
    height = 0
    bit_depth = 0
    color_type = 0
    idat_parts: list[bytes] = []
    total_len = len(png_bytes)
    while offset + 8 <= total_len:
        try:
            length, chunk_type = struct.unpack(">I4s", png_bytes[offset : offset + 8])
        except struct.error as exc:
            raise ObservationError(
                backend="selkies-wayland",
                reason=f"invalid_png: Malformed PNG chunk header: {exc}",
            ) from exc
        offset += 8
        if offset + length + 4 > total_len:
            raise ObservationError(
                backend="selkies-wayland",
                reason=f"invalid_png: Truncated PNG chunk {chunk_type!r} (declared length {length})",
            )
        chunk_data = png_bytes[offset : offset + length]
        offset += length + 4  # skip data + CRC
        if chunk_type == b"IHDR":
            if len(chunk_data) < 13:
                raise ObservationError(
                    backend="selkies-wayland",
                    reason="invalid_png: Truncated PNG IHDR chunk",
                )
            try:
                width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(
                    ">IIBBBBB", chunk_data[:13]
                )
            except struct.error as exc:
                raise ObservationError(
                    backend="selkies-wayland",
                    reason=f"invalid_png: Malformed PNG IHDR chunk: {exc}",
                ) from exc
            if bit_depth != 8 or interlace != 0:
                raise ObservationError(
                    backend="selkies-wayland",
                    reason=f"unsupported_png: Unsupported PNG bit_depth={bit_depth} interlace={interlace}",
                )
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk_data)
        elif chunk_type == b"IEND":
            break

    if width <= 0 or height <= 0 or not idat_parts:
        raise ObservationError(
            backend="selkies-wayland",
            reason="invalid_png: PNG missing IHDR or IDAT data",
        )

    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    bpp = channels_map.get(color_type)
    if bpp is None:
        raise ObservationError(
            backend="selkies-wayland",
            reason=f"unsupported_png: Unsupported PNG color_type={color_type}",
        )

    try:
        raw = zlib.decompress(b"".join(idat_parts))
    except zlib.error as exc:
        raise ObservationError(
            backend="selkies-wayland",
            reason=f"invalid_png: Failed to decompress PNG IDAT stream: {exc}",
        ) from exc
    row_bytes = width * bpp
    expected_len = height * (1 + row_bytes)
    if len(raw) < expected_len:
        raise ObservationError(
            backend="selkies-wayland",
            reason="invalid_png: Decompressed PNG IDAT too short",
        )

    prev_row = bytearray(row_bytes)
    row_out = width * 4
    rgba = bytearray(height * row_out)
    opaque_alpha = b"\xff" * width
    pos = 0
    out_pos = 0
    for _ in range(height):
        filt = raw[pos]
        pos += 1
        cur = bytearray(raw[pos : pos + row_bytes])
        pos += row_bytes
        if filt == 1:  # Sub
            for i in range(bpp, row_bytes):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif filt == 2:  # Up
            for i in range(row_bytes):
                cur[i] = (cur[i] + prev_row[i]) & 0xFF
        elif filt == 3:  # Average
            for i in range(row_bytes):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((left + prev_row[i]) >> 1)) & 0xFF
        elif filt == 4:  # Paeth
            for i in range(row_bytes):
                left = cur[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                up_left = prev_row[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        elif filt != 0:
            raise ObservationError(
                backend="selkies-wayland",
                reason=f"invalid_png: Unknown PNG filter {filt}",
            )

        row_end = out_pos + row_out
        if color_type == 6:
            rgba[out_pos:row_end] = cur
        elif color_type == 2:
            rgba[out_pos:row_end:4] = cur[0::3]
            rgba[out_pos + 1 : row_end : 4] = cur[1::3]
            rgba[out_pos + 2 : row_end : 4] = cur[2::3]
            rgba[out_pos + 3 : row_end : 4] = opaque_alpha
        elif color_type == 0:
            rgba[out_pos:row_end:4] = cur
            rgba[out_pos + 1 : row_end : 4] = cur
            rgba[out_pos + 2 : row_end : 4] = cur
            rgba[out_pos + 3 : row_end : 4] = opaque_alpha
        elif color_type == 4:
            gray = cur[0::2]
            rgba[out_pos:row_end:4] = gray
            rgba[out_pos + 1 : row_end : 4] = gray
            rgba[out_pos + 2 : row_end : 4] = gray
            rgba[out_pos + 3 : row_end : 4] = cur[1::2]
        out_pos = row_end
        prev_row = cur

    return width, height, bytes(rgba)


def _crop_rgba(
    rgba: bytes,
    img_w: int,
    img_h: int,
    x: int,
    y: int,
    w: int,
    h: int,
) -> tuple[int, int, bytes]:
    """Crop an RGBA32 buffer to the clamped rectangle ``(x, y, w, h)``."""
    x0 = max(0, min(x, img_w - 1))
    y0 = max(0, min(y, img_h - 1))
    x1 = max(x0 + 1, min(x + w, img_w))
    y1 = max(y0 + 1, min(y + h, img_h))
    out_w = x1 - x0
    out_h = y1 - y0
    if x0 == 0 and y0 == 0 and out_w == img_w and out_h == img_h:
        return img_w, img_h, rgba
    out = bytearray(out_w * out_h * 4)
    src_stride = img_w * 4
    dst_stride = out_w * 4
    for row in range(out_h):
        src_start = (y0 + row) * src_stride + x0 * 4
        dst_start = row * dst_stride
        out[dst_start : dst_start + dst_stride] = rgba[src_start : src_start + dst_stride]
    return out_w, out_h, bytes(out)


class SelkiesWaylandAdapter:
    """WindowPlatformAdapter for Selkies Wayland (labwc + Xwayland + CU API).

    Args:
        storage_root: Directory for the host-wide input lock file. Defaults to
            the system temporary directory when omitted.
        cu_base_url: Loopback Computer Use API URL (default ``http://127.0.0.1:5000/``).
        cu_transport: Optional injectable transport for :class:`CuClient`.
        display: Optional explicit Xwayland DISPLAY override for ``xwininfo``/``xprop``/``xdotool``.
            When omitted (``None``), inherits a non-blank ``DISPLAY`` from ``os.environ`` and
            falls back to ``":0"`` when unset or blank.
        frame_fallback_fps: Frame-fallback capture rate in Hz (IR-S-033 default 2.0).
        command_runner: Optional injectable subprocess runner ``(argv, env) -> str``
            for window enumeration and focus commands.
    """

    def __init__(
        self,
        storage_root: Path | None = None,
        cu_base_url: str = DEFAULT_CU_BASE_URL,
        cu_transport: CuTransport | None = None,
        display: str | None = None,
        frame_fallback_fps: float = _DEFAULT_FALLBACK_FPS,
        command_runner: Callable[[list[str], dict[str, str]], str] | None = None,
        monotonic_fn: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        if frame_fallback_fps <= 0:
            raise ValueError(f"frame_fallback_fps must be positive, got {frame_fallback_fps}")
        self._storage_root: Path = (
            Path(storage_root)
            if storage_root is not None
            else Path(tempfile.gettempdir()) / "taketurn"
        )
        self._lock_path: Path = self._storage_root / _LOCK_FILENAME
        self._cu: CuClient = CuClient(base_url=cu_base_url, transport=cu_transport)
        self._display: str | None = display
        self._frame_fallback_fps: float = float(frame_fallback_fps)
        self._min_frame_interval_s: float = 1.0 / self._frame_fallback_fps
        self._last_capture_monotonic: float | None = None
        self._monotonic: Callable[[], float] = (
            monotonic_fn if monotonic_fn is not None else time.monotonic
        )
        self._sleep: Callable[[float], None] = sleep_fn if sleep_fn is not None else time.sleep
        self._command_runner: Callable[[list[str], dict[str, str]], str] = (
            command_runner if command_runner is not None else self._run_x_command
        )
        self._entries_by_handle: dict[str, _ParsedWindowEntry] = {}
        self._root_bounds: Bounds | None = None

    @property
    def lock_path(self) -> Path:
        """Return the host-wide input lock file path."""
        return self._lock_path

    @property
    def frame_fallback_fps(self) -> float:
        """Return the configured IR-S-033 frame-fallback rate in Hz."""
        return self._frame_fallback_fps

    def _x_env(self) -> dict[str, str]:
        """Build an environment dictionary with ``DISPLAY`` resolved for Xwayland."""
        env = dict(os.environ)
        if self._display is not None:
            env["DISPLAY"] = self._display
        elif not env.get("DISPLAY", "").strip():
            env["DISPLAY"] = _DEFAULT_DISPLAY
        return env

    def _run_x_command(self, argv: list[str], env: dict[str, str]) -> str:
        """Run an Xwayland CLI command (``xwininfo`` / ``xdotool``) and return stdout."""
        try:
            proc = subprocess.run(
                argv,
                env=env,
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
            )
        except OSError as exc:
            raise WindowAdapterError(exc, f"Failed to execute {argv[0]}: {exc}") from exc
        if proc.returncode != 0:
            err = RuntimeError(
                f"{argv[0]} exited with code {proc.returncode}: {proc.stderr.strip()}"
            )
            raise WindowAdapterError(err, str(err)) from err
        return proc.stdout

    def require_capability(self, feature: str) -> None:
        """Validate whether a Selkies feature is supported in S1.

        Raises :class:`~taketurn.errors.CapabilityUnavailableError` (TT-090) for
        S1-deferred features (``recording_tap``, ``audio``, ``accessibility_tree``).

        Args:
            feature: Feature name being requested.

        Raises:
            CapabilityUnavailableError: If ``feature`` is unsupported in Selkies S1.
        """
        evidence = _unsupported_capability_evidence(feature)
        if evidence is not None:
            raise CapabilityUnavailableError(
                capability=feature,
                platform="linux",
                backend="selkies-wayland",
                operation=feature,
                verdict="NEGATIVE_RESULT",
                evidence=evidence,
            )

    def capability_profile(self) -> AdapterCapabilityProfile:
        """Return the honest Selkies S1 capability profile."""
        records: dict[Capability, CapabilityRecord] = {
            Capability.CAPTURE_GDI: CapabilityRecord(
                Capability.CAPTURE_GDI,
                True,
                "OK",
                "Selkies Computer Use API screenshot/zoom 2 fps frame fallback (IR-S-033)",
                "docs/evidence/stage-1/selkies-s0-discovery.md",
            ),
            Capability.CAPTURE_ACCELERATED: CapabilityRecord(
                Capability.CAPTURE_ACCELERATED,
                False,
                "NEGATIVE_RESULT",
                "Recording tap (/tmp/pixelflux_record) absent in Selkies S1; deferred to 1.1",
                "docs/evidence/stage-1/selkies-s0-discovery.md",
            ),
            Capability.ENUMERATE_WINDOWS: CapabilityRecord(
                Capability.ENUMERATE_WINDOWS,
                True,
                "OK",
                "Xwayland window enumeration via xwininfo -root -tree on DISPLAY=:0",
                "docs/evidence/stage-1/selkies-s0-discovery.md",
            ),
            Capability.FOCUS_WINDOW: CapabilityRecord(
                Capability.FOCUS_WINDOW,
                True,
                "OK",
                "Xwayland focus via xdotool windowactivate on DISPLAY=:0",
                "docs/evidence/stage-1/selkies-s0-discovery.md",
            ),
            Capability.ELEVATED_TARGET_INPUT: CapabilityRecord(
                Capability.ELEVATED_TARGET_INPUT,
                False,
                "NEGATIVE_RESULT",
                "Not applicable on Linux Selkies Wayland",
                "docs/evidence/stage-1/selkies-s0-discovery.md",
            ),
            Capability.INPUT_BASIC: CapabilityRecord(
                Capability.INPUT_BASIC,
                True,
                "OK",
                "Selkies Computer Use API input injection serialized by host-wide input lock (IR-S-004)",
                "docs/evidence/stage-1/selkies-s0-discovery.md",
            ),
        }
        return AdapterCapabilityProfile(
            platform="linux",
            backend="selkies-wayland",
            records=records,
            notes=[
                "Capability.CAPTURE_GDI is the shared non-accelerated capture token in "
                "taketurn.capabilities.Capability and maps to the Selkies CU API 2 fps "
                "screenshot/zoom frame fallback (IR-S-033); no Win32 GDI is used."
            ],
        )

    def _resolve_window_pid(self, handle: str) -> int | None:
        """Query ``_NET_WM_PID`` for ``handle`` via ``xprop``; return None if unavailable."""
        try:
            stdout = self._command_runner(["xprop", "-id", handle, "_NET_WM_PID"], self._x_env())
        except WindowAdapterError:
            return None
        match = _XPROP_PID_RE.search(stdout)
        if match is None:
            return None
        pid = int(match.group(1))
        return pid if pid > 0 else None

    def _refresh_entries(self) -> list[_ParsedWindowEntry]:
        """Query Xwayland ``xwininfo -root -tree`` and update the handle geometry cache."""
        stdout = self._command_runner(["xwininfo", "-root", "-tree"], self._x_env())
        root_bounds = _parse_root_geometry(stdout)
        if root_bounds is not None:
            self._root_bounds = root_bounds
        entries = _parse_xwininfo_entries(stdout, pid_resolver=self._resolve_window_pid)
        self._entries_by_handle = {e.info.handle: e for e in entries}
        return entries

    def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
        """Enumerate Xwayland windows on ``DISPLAY=:0`` and filter by ``selector``."""
        entries = self._refresh_entries()
        results: list[WindowInfo] = []
        for entry in entries:
            info = entry.info
            if selector is not None:
                if selector.handle is not None and info.handle.lower() != selector.handle.lower():
                    continue
                if selector.process_id is not None and (
                    not entry.pid_known or info.process_id != selector.process_id
                ):
                    continue
                if selector.title_contains is not None and (
                    info.title is None or selector.title_contains.lower() not in info.title.lower()
                ):
                    continue
                if selector.process_name is not None and (
                    info.process_name is None
                    or selector.process_name.lower() not in info.process_name.lower()
                ):
                    continue
            results.append(info)
        return results

    def _lookup_entry(self, handle: str) -> _ParsedWindowEntry:
        """Resolve a window handle from cache or by refreshing Xwayland enumeration."""
        norm = handle.lower()
        entry = self._entries_by_handle.get(norm)
        if entry is None:
            self._refresh_entries()
            entry = self._entries_by_handle.get(norm)
        if entry is None:
            raise WindowNotFoundError(WindowSelector(handle=handle))
        return entry

    def get_bounds(self, handle: str) -> BoundsPair:
        """Return screen and client bounds for ``handle``."""
        entry = self._lookup_entry(handle)
        window_bounds = Bounds(
            x=entry.x,
            y=entry.y,
            width=entry.width,
            height=entry.height,
            space=CoordinateSpace.SCREEN,
        )
        client_bounds = Bounds(
            x=0,
            y=0,
            width=entry.width,
            height=entry.height,
            space=CoordinateSpace.CLIENT,
        )
        return BoundsPair(client=client_bounds, window=window_bounds)

    def is_alive(self, handle: str) -> bool:
        """Return True if ``handle`` is currently listed in Xwayland."""
        try:
            self._refresh_entries()
        except WindowAdapterError:
            return False
        return handle.lower() in self._entries_by_handle

    def is_renderable(self, handle: str) -> bool:
        """Return True if ``handle`` is alive and visible."""
        if not self.is_alive(handle):
            return False
        entry = self._entries_by_handle.get(handle.lower())
        return bool(entry is not None and entry.info.is_visible)

    def focus_once(self, handle: str) -> bool:
        """Attempt a single best-effort focus of ``handle`` via ``xdotool``."""
        try:
            self._command_runner(["xdotool", "windowactivate", handle], self._x_env())
            return True
        except WindowAdapterError:
            return False

    def send_key(self, handle: str, key: str, action: KeyAction) -> None:
        """Send a keyboard event via the CU API under the host-wide input lock.

        Args:
            handle: Target window handle.
            key: Key name understood by the Selkies CU API.
            action: Key action (``"press"``, ``"down"``, or ``"up"``).

        Raises:
            InputRejectedError: If ``key`` is empty.
            WindowAdapterError: On CU API transport failure.
        """
        if not key:
            raise InputRejectedError(key_repr=key, reason="empty_key: Key name must be non-empty")
        with _acquire_host_input_lock(self._lock_path):
            if action is KeyAction.DOWN:
                self._cu.hold_key(key, duration=0.1)
            elif action is KeyAction.UP:
                self._cu.key(key)
            else:
                self._cu.key(key)

    def send_pointer(
        self,
        handle: str,
        point: ScreenPoint,
        action: PointerAction,
        button: str | None = None,
        scroll_delta: int = 0,
    ) -> None:
        """Send a pointer event via the CU API under the host-wide input lock.

        Args:
            handle: Target window handle.
            point: Screen-space pointer coordinates.
            action: Pointer action verb.
            button: Optional mouse button name (``"left"``, ``"right"``, ``"middle"``).
            scroll_delta: Scroll wheel delta (positive = up, negative = down).
        """
        with _acquire_host_input_lock(self._lock_path):
            if action is PointerAction.MOVE:
                self._cu.mouse_move(point.x, point.y)
            elif action is PointerAction.DOWN:
                self._cu.left_mouse_down(point.x, point.y)
            elif action is PointerAction.UP:
                self._cu.left_mouse_up(point.x, point.y)
            elif action is PointerAction.DOUBLE_CLICK:
                self._cu.double_click(point.x, point.y)
            elif action is PointerAction.SCROLL:
                direction = "up" if scroll_delta >= 0 else "down"
                amount = max(1, abs(scroll_delta)) if scroll_delta != 0 else 1
                self._cu.scroll(point.x, point.y, direction=direction, amount=amount)
            elif button == "right":
                self._cu.right_click(point.x, point.y)
            elif button == "middle":
                self._cu.middle_click(point.x, point.y)
            else:
                self._cu.left_click(point.x, point.y)

    def capture_client_area(
        self,
        handle: str,
        region: Bounds | None = None,
    ) -> CapturedImage:
        """Capture the client area of ``handle`` via the CU API frame-fallback path.

        Enforces the IR-S-033 ``frame_fallback_fps`` pacing interval between
        captures, validates ``handle`` liveness (raising :class:`WindowNotFoundError`
        for unknown or stale handles), and decodes the PNG with the stdlib-only
        decoder into an ``RGBA32`` :class:`CapturedImage`.

        Args:
            handle: Target window handle.
            region: Optional client-space crop rectangle.

        Returns:
            Decoded :class:`~taketurn.window.models.CapturedImage`.
        """
        entry = self._lookup_entry(handle)
        if self._last_capture_monotonic is not None:
            elapsed = self._monotonic() - self._last_capture_monotonic
            remaining = self._min_frame_interval_s - elapsed
            if remaining > 0:
                self._sleep(remaining)

        started = time.perf_counter()
        png_bytes = self._cu.screenshot()
        img_w, img_h, rgba = _decode_png_rgba(png_bytes)

        crop_x = entry.x + (region.x if region is not None else 0)
        crop_y = entry.y + (region.y if region is not None else 0)
        crop_w = region.width if region is not None else entry.width
        crop_h = region.height if region is not None else entry.height
        img_w, img_h, rgba = _crop_rgba(rgba, img_w, img_h, crop_x, crop_y, crop_w, crop_h)

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self._last_capture_monotonic = self._monotonic()
        return CapturedImage(
            width=img_w,
            height=img_h,
            stride=img_w * 4,
            pixel_format="RGBA32",
            pixels=rgba,
            backend="selkies-wayland",
            captured_at_ms=int(time.time() * 1000),
            cost_ms=elapsed_ms,
        )

    def dpi_scale(self, handle: str) -> float:
        """Return the display DPI scale factor (1.0 in Selkies Wayland)."""
        self._lookup_entry(handle)
        return 1.0

    def monitor_of(self, handle: str) -> MonitorInfo:
        """Return the primary virtual monitor descriptor for ``handle``."""
        self._lookup_entry(handle)
        bounds = (
            self._root_bounds
            if self._root_bounds is not None
            else Bounds(x=0, y=0, width=1920, height=1080, space=CoordinateSpace.SCREEN)
        )
        return MonitorInfo(
            monitor_id="WL-1",
            bounds=bounds,
            dpi_scale=1.0,
            is_primary=True,
        )

    def desired_error_type(self) -> type[Exception]:
        """Return the exception type raised for Selkies adapter failures."""
        return WindowAdapterError

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        """Spawn a derived error class combining WindowAdapterError and origin.

        Args:
            origin_type: Origin exception class to combine with.

        Returns:
            New error class named ``SelkiesWaylandAdapterError_<OriginName>``.
        """
        return type(
            f"SelkiesWaylandAdapterError_{origin_type.__name__}",
            (WindowAdapterError, origin_type),
            {},
        )
