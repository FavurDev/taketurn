"""Spike A capture-reality harness (Phase 4 Sprint 1 Task 4).

Standalone probe driving the public TakeTurn facade to verify accelerated
capture reality (A1) and video-cadence feasibility (A2). Stdlib only.

Dependencies:
    taketurn.TakeTurn, taketurn.errors, probes.spikes._contract.

Used-by:
    Demo carrier ``python probes/spikes/spike_a_capture.py``; headless
    suite ``tests/unit/test_spike_a_harness.py``.

Public interface:
    verify_raw_pixels, measure_cadence, evaluate_feasibility,
    map_capability_error, map_observation_error, execute_spike_a,
    measure_single_session_cadence, write_a2_single_session_verdict,
    execute_single_session_cadence, run.
"""

from __future__ import annotations

import json
import os
import platform
import statistics
import sys
import time
import typing
from pathlib import Path

from taketurn import TakeTurn
from taketurn.errors import CapabilityUnavailableError, ObservationError, TakeTurnError

if __name__ == "__main__" and __package__ in (None, ""):
    _probe_file = Path(__file__).resolve()
    _repo_root = _probe_file.parent.parent.parent
    if str(_repo_root) not in sys.path:
        sys.path.insert(0, str(_repo_root))

from probes.spikes._contract import (
    EvidenceBundle,
    HostConfiguration,
    SpikeFinding,
    SpikeVerdict,
    VerdictLabel,
    format_verdict_line,
    get_evidence_timestamp,
)

BASELINE_GDI_MS = 19.61
QUADRANT_TOLERANCE = 35
_RERUN_WINSTA0 = (
    "Interactive logon to a Windows 11 console session (WinSta0)"
    " and re-run python probes/spikes/spike_a_capture.py"
)


def verify_raw_pixels(
    pixels: bytes,
    width: int,
    height: int,
    expected_quadrants: dict[str, tuple[int, int, int]] | None = None,
    pixel_format: str = "BGRA",
) -> tuple[bool, str, dict[str, float]]:
    """Inspect a raw pixel buffer with stdlib arithmetic.

    Args:
        pixels: Raw BGRA (or RGBA) byte buffer, 4 bytes per pixel.
        width: Frame width in pixels.
        height: Frame height in pixels.
        expected_quadrants: Optional map of sample-point name to
            expected (R, G, B) tuple for content-match checks.
        pixel_format: Either "BGRA" or "RGBA" channel ordering.

    Returns:
        Tuple of (matched, reason, metrics) where metrics carries
        mean_r/mean_g/mean_b/black_ratio.
    """
    total_pixels = width * height
    if len(pixels) < total_pixels * 4:
        return False, "BUFFER_TRUNCATED", {}
    if pixel_format == "BGRA":
        offset_b, offset_g, offset_r = 0, 1, 2
    else:
        offset_r, offset_g, offset_b = 0, 1, 2
    zero_count = 0
    sum_r = 0
    sum_g = 0
    sum_b = 0
    stride = 4
    for i in range(total_pixels):
        base = i * stride
        b = pixels[base + offset_b]
        g = pixels[base + offset_g]
        r = pixels[base + offset_r]
        if r == 0 and g == 0 and b == 0:
            zero_count += 1
        sum_r += r
        sum_g += g
        sum_b += b
    mean_r = sum_r / total_pixels
    mean_g = sum_g / total_pixels
    mean_b = sum_b / total_pixels
    black_ratio = zero_count / total_pixels
    metrics = {"mean_r": mean_r, "mean_g": mean_g, "mean_b": mean_b, "black_ratio": black_ratio}
    if black_ratio >= 0.99:
        return False, "BLACK_FRAME_REJECTED", metrics
    if expected_quadrants is not None:
        samples = {
            "top_left": (width // 4, height // 4),
            "top_right": (3 * width // 4, height // 4),
            "bottom_left": (width // 4, 3 * height // 4),
            "bottom_right": (3 * width // 4, 3 * height // 4),
            "center": (width // 2, height // 2),
        }
        for name, coord in samples.items():
            if name not in expected_quadrants:
                continue
            expected = expected_quadrants[name]
            off = (coord[1] * width + coord[0]) * stride
            actual_b = pixels[off + offset_b]
            actual_g = pixels[off + offset_g]
            actual_r = pixels[off + offset_r]
            dist = max(
                abs(actual_r - expected[0]),
                abs(actual_g - expected[1]),
                abs(actual_b - expected[2]),
            )
            if dist > QUADRANT_TOLERANCE:
                return False, "CONTENT_MISMATCH", metrics
        return True, "CONFIRMED_MATCH", metrics
    if mean_r + mean_g + mean_b < 5.0:
        return False, "UNIFORM_DARK_REJECTED", metrics
    return True, "VERIFIED_NON_BLACK", metrics


def measure_cadence(
    capture_callable: typing.Callable[[], tuple[float, bytes]],
    sample_count: int = 30,
) -> dict[str, typing.Any]:
    """Run sequential captures, releasing each buffer immediately.

    Args:
        capture_callable: Zero-arg callable returning
            (adapter_cost_ms, raw_buffer) per capture.
        sample_count: Number of timed samples to collect.

    Returns:
        Cadence table with sample_count, completed/dropped counts,
        adapter and end-to-end latency statistics, and effective FPS.
    """
    adapter_latencies: list[float] = []
    e2e_latencies: list[float] = []
    dropped = 0
    try:
        capture_callable()
    except (TakeTurnError, OSError):
        pass
    for _ in range(sample_count):
        loop_start = time.perf_counter()
        try:
            adapter_cost_ms, raw_buffer = capture_callable()
            loop_end = time.perf_counter()
            e2e_cost_ms = (loop_end - loop_start) * 1000.0
            adapter_latencies.append(adapter_cost_ms)
            e2e_latencies.append(e2e_cost_ms)
            del raw_buffer
        except (TakeTurnError, OSError):
            dropped += 1
            loop_end = time.perf_counter()
            e2e_latencies.append((loop_end - loop_start) * 1000.0)
    total_sec = sum(e2e_latencies) / 1000.0
    return {
        "sample_count": sample_count,
        "completed_samples": len(adapter_latencies),
        "dropped_samples": dropped,
        "adapter_median_ms": statistics.median(adapter_latencies) if adapter_latencies else 0.0,
        "adapter_min_ms": min(adapter_latencies) if adapter_latencies else 0.0,
        "adapter_max_ms": max(adapter_latencies) if adapter_latencies else 0.0,
        "e2e_median_ms": statistics.median(e2e_latencies) if e2e_latencies else 0.0,
        "e2e_min_ms": min(e2e_latencies) if e2e_latencies else 0.0,
        "e2e_max_ms": max(e2e_latencies) if e2e_latencies else 0.0,
        "effective_fps": len(e2e_latencies) / total_sec if total_sec > 0 else 0.0,
    }


def evaluate_feasibility(
    gdi_median_ms: float,
    accel_median_ms: float | None,
    baseline_gdi_ms: float = 19.61,
    observer_caveats: list[str] | None = None,
) -> tuple[VerdictLabel, list[str]]:
    """Categorize cadence against the GDI baseline.

    Args:
        gdi_median_ms: Median ordinary-capture latency in milliseconds.
        accel_median_ms: Median accelerated-capture latency, or None
            when accelerated capture is unavailable.
        baseline_gdi_ms: GDI baseline threshold in milliseconds.
        observer_caveats: Optional pre-existing caveat strings.

    Returns:
        Tuple of (VerdictLabel, caveats) with FEASIBLE,
        FEASIBLE_WITH_CAVEATS, or NOT_FEASIBLE.
    """
    caveats = list(observer_caveats) if observer_caveats else []
    if accel_median_ms is None:
        caveats.append(
            "Accelerated capture unavailable; feasibility evaluated on ordinary GDI capture path alone"
        )
        primary = gdi_median_ms
    else:
        primary = accel_median_ms
    if primary <= 0.0:
        caveats.append("Cadence measurement returned zero or invalid latency samples")
        return VerdictLabel.NOT_FEASIBLE, caveats
    if primary <= baseline_gdi_ms * 1.25:
        if caveats:
            return VerdictLabel.FEASIBLE_WITH_CAVEATS, caveats
        return VerdictLabel.FEASIBLE, caveats
    if primary <= 50.0:
        caveats.append(
            "Cadence exceeds baseline GDI (19.61 ms) but sustains interactive rate (> 20 FPS)"
        )
        return VerdictLabel.FEASIBLE_WITH_CAVEATS, caveats
    caveats.append("Per-capture latency exceeds 50 ms threshold (sustained FPS below 20)")
    return VerdictLabel.NOT_FEASIBLE, caveats


def _host_config(interactive: bool) -> HostConfiguration:
    """Build the host configuration record for a spike verdict.

    Args:
        interactive: Whether an interactive desktop is available.

    Returns:
        HostConfiguration describing the current host.
    """
    return HostConfiguration(
        os_name=platform.system(),
        os_build=platform.version(),
        cpu=platform.processor() or "unknown",
        gpu="unknown",
        display_topology=(),
        interactive_desktop=interactive,
    )


def map_capability_error(
    err: CapabilityUnavailableError, evidence_refs: list[str] | tuple[str, ...]
) -> SpikeVerdict:
    """Map a capability refusal to a NEGATIVE_RESULT verdict.

    Args:
        err: CapabilityUnavailableError carrying capability, operation,
            code, and evidence fields verbatim.
        evidence_refs: Evidence artifact paths backing the verdict.

    Returns:
        SpikeVerdict with NEGATIVE_RESULT preserving refusal fields.
    """
    refs = tuple(evidence_refs) if evidence_refs else ("probes/spikes/reports/spike_a/report.md",)
    diag = (
        f"Capability unavailable: {err.capability} op={err.operation} [{err.code}] {err.evidence}"
    )
    return SpikeVerdict(
        spike_id="A",
        question_id="A1-accelerated-capture",
        question="Does accelerated capture overturn the Phase 1 R2 negative result?",
        verdict=VerdictLabel.NEGATIVE_RESULT,
        evidence_refs=refs,
        host_config=_host_config(False),
        diagnostic_verbatim=diag,
        contract_change="no change required",
        absorbing_phase="none",
    )


def map_observation_error(
    err: ObservationError, evidence_refs: list[str] | tuple[str, ...]
) -> SpikeVerdict:
    """Map an observation failure to a NEGATIVE_RESULT verdict.

    Args:
        err: ObservationError carrying the failure reason verbatim.
        evidence_refs: Evidence artifact paths backing the verdict.

    Returns:
        SpikeVerdict with NEGATIVE_RESULT preserving the reason.
    """
    refs = tuple(evidence_refs) if evidence_refs else ("probes/spikes/reports/spike_a/report.md",)
    diag = f"Observation error: {err.reason}"
    return SpikeVerdict(
        spike_id="A",
        question_id="A1-accelerated-capture",
        question="Does accelerated capture overturn the Phase 1 R2 negative result?",
        verdict=VerdictLabel.NEGATIVE_RESULT,
        evidence_refs=refs,
        host_config=_host_config(False),
        diagnostic_verbatim=diag,
        contract_change="no change required",
        absorbing_phase="none",
    )


def _write_limited_evidence(base_dir: Path | str, diagnostic: str) -> list[str]:
    """Write the ENVIRONMENT_LIMITED evidence bundle to disk.

    Args:
        base_dir: Repository root the permitted evidence root resolves under.
        diagnostic: Verbatim diagnostic text embedded in both artifacts.

    Returns:
        Relative artifact paths written by the bundle.
    """
    bundle = EvidenceBundle(
        spike_id="A",
        question_id="A1-accelerated-capture",
        artifacts={
            "spike_a/report.md": "# Spike A report\n\n" + diagnostic + "\n",
            "spike_a/diagnostic.txt": diagnostic,
        },
        root="probes/spikes/reports",
    )
    return bundle.write(base_dir=base_dir)


def _decode_png_rgba(png_bytes: bytes) -> tuple[bytes, int, int]:
    """Decode a PNG (8-bit RGB/RGBA) to raw BGRA-ordered bytes using stdlib only.

    Name refers to the PNG RGB/RGBA color type; the returned buffer is
    BGRA-ordered to match verify_raw_pixels.

    Args:
        png_bytes: Encoded PNG bytes with 8-bit RGB or RGBA color type.

    Returns:
        Tuple of raw BGRA-ordered pixel bytes, image width, and image height.
    """
    import struct
    import zlib

    def _chunks(data: bytes) -> dict[bytes, list[bytes]]:
        out: dict[bytes, list[bytes]] = {}
        pos = 8
        while pos + 8 <= len(data):
            (length,) = struct.unpack(">I", data[pos : pos + 4])
            ctype = data[pos + 4 : pos + 8]
            cdata = data[pos + 8 : pos + 8 + length]
            out.setdefault(ctype, []).append(cdata)
            pos += 8 + length + 4
        return out

    chunks = _chunks(png_bytes)
    ihdr = chunks[b"IHDR"][0]
    width, height, depth, ctype, _, _, _ = struct.unpack(">IIBBBBB", ihdr)
    raw = zlib.decompress(b"".join(chunks[b"IDAT"]))
    channels = 4 if ctype == 6 else 3
    stride = width * channels
    pixels = bytearray(width * height * 4)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        f = raw[pos]
        pos += 1
        line = bytearray(raw[pos : pos + stride])
        pos += stride
        if f == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        for x in range(width):
            if channels == 4:
                r, g, b, a = line[x * 4], line[x * 4 + 1], line[x * 4 + 2], line[x * 4 + 3]
            else:
                r, g, b, a = line[x * 3], line[x * 3 + 1], line[x * 3 + 2], 255
            o = (y * width + x) * 4
            pixels[o] = b
            pixels[o + 1] = g
            pixels[o + 2] = r
            pixels[o + 3] = a
        prev = line
    return bytes(pixels), width, height


def _encode_png_rgba(pixels: bytes, width: int, height: int) -> bytes:
    """Encode raw BGRA bytes to a PNG using stdlib only.

    Name refers to the PNG RGBA color type written; the input buffer is
    BGRA-ordered to match verify_raw_pixels.

    Args:
        pixels: Raw BGRA-ordered pixel bytes (width * height * 4).
        width: Image width in pixels.
        height: Image height in pixels.

    Returns:
        Encoded PNG bytes.
    """
    import struct
    import zlib

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        import binascii

        return (
            struct.pack(">I", len(data))
            + ctype
            + data
            + struct.pack(">I", binascii.crc32(ctype + data) & 4294967295)
        )

    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            o = (y * width + x) * 4
            b, g, r, a = pixels[o], pixels[o + 1], pixels[o + 2], pixels[o + 3]
            raw.extend((r, g, b, a))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _chunk(b"IEND", b"")
    )


def _is_detached_refusal(err: BaseException) -> bool:
    """Classify a refusal as detached-session (no interactive desktop).

    Args:
        err: Refusal error carrying capability, operation, and message
            attributes naming the unavailable surface.

    Returns:
        True when the refusal names interactive-desktop/WinSta0
        unavailability (e.g. FOCUS_WINDOW detached-session refusal).
    """
    parts = [
        str(getattr(err, "capability", "") or ""),
        str(getattr(err, "operation", "") or ""),
        str(getattr(err, "message", "") or ""),
        str(err),
    ]
    blob = " ".join(parts).lower()
    markers = (
        "interactive desktop",
        "winsta0",
        "detached",
        "session 0",
        "session0",
        "session_attached",
        "headless",
        "no foreground",
        "foreground rights",
    )
    return any(marker in blob for marker in markers)


def _write_visual_proof(visual_root: Path | str, png_bytes: bytes | None, note: str) -> str | None:
    """Write the visual-proof artifact; note-only when no real frame exists.

    Never synthesizes a placeholder PNG.

    Args:
        visual_root: Base directory anchoring the visual-proof bundle.
        png_bytes: Encoded real frame, or None when no frame was captured.
        note: Diagnostic note always written to the frame .txt file.

    Returns:
        The written PNG path when a real frame was captured, else None.
    """
    note_path = Path(str(visual_root)) / "visual-proof" / "phase-4-sprint-1-spike-a-frame.txt"
    note_path.parent.mkdir(parents=True, exist_ok=True)
    note_path.write_text(note + "\n", encoding="utf-8")
    if not png_bytes:
        return None
    bundle = EvidenceBundle(
        spike_id="A",
        question_id="A1-accelerated-capture",
        artifacts={"phase-4-sprint-1-spike-a-frame.png": png_bytes},
        root="visual-proof",
    )
    written = bundle.write(base_dir=visual_root)
    return written[0]


def _build_verdict(
    question_id: str,
    question: str,
    label: VerdictLabel,
    refs: tuple[str, ...],
    host: HostConfiguration,
    diagnostic: str,
    absorbing: str,
    rerun: str | None = None,
) -> SpikeVerdict:
    """Build a Spike A verdict with shared defaults.

    Args:
        question_id: Spike question identifier (e.g. A1, A2).
        question: Human-readable spike question text.
        label: Verdict label to record.
        refs: Evidence reference paths attached to the verdict.
        host: Host configuration the verdict was recorded on.
        diagnostic: Verbatim diagnostic carried into the verdict.
        absorbing: Owning phase absorbing any follow-up.
        rerun: Rerun instructions, when the close requires them.

    Returns:
        The constructed SpikeVerdict.
    """
    return SpikeVerdict(
        spike_id="A",
        question_id=question_id,
        question=question,
        verdict=label,
        evidence_refs=refs,
        host_config=host,
        diagnostic_verbatim=diagnostic,
        rerun_instructions=rerun,
        contract_change="no change required",
        absorbing_phase=absorbing,
    )


def _load_live_adapter() -> typing.Any:
    """Lazily load the live WindowsAdapter via importlib.

    Avoids a static private import so headless collection stays clean.

    Architecture exception (MEDIUM-005): the public TakeTurn facade
    exposes no adapter factory, so the harness resolves the platform
    adapter dynamically. The headless suite guards the literal module
    string ``taketurn.window.adapters.windows`` explicitly.

    Returns:
        A live WindowsAdapter instance.
    """
    import importlib

    module = importlib.import_module("taketurn.window.adapters.windows")
    return module.WindowsAdapter()


def _interactive_available(override: bool | None) -> tuple[bool, str]:
    """Probe whether an interactive WinSta0 desktop is available.

    Args:
        override: Forced availability when not None; None probes the host.

    Returns:
        Tuple of availability flag and reason string (empty when available).
    """
    if override is not None:
        if not override:
            return False, "Session 0 non-interactive service window station"
        return True, ""
    if sys.platform != "win32":
        return False, "WinSta0 interactive desktop session unavailable on host."
    # IMPLEMENTATION DECISION: probe WinSta0 via ctypes in addition to
    # SESSIONNAME, because services/batch contexts may carry a SESSIONNAME
    # yet lack an interactive desktop. Rationale: cheap guarded probe.
    # Alternatives: SESSIONNAME-only (prior, bypassed honest close).
    try:
        import ctypes as _ctypes

        _user32 = _ctypes.windll.user32
        if not _user32.GetForegroundWindow() and not os.environ.get("SESSIONNAME", ""):
            return False, "WinSta0 interactive desktop session unavailable on host."
    except (OSError, AttributeError):
        pass
    if os.environ.get("SESSIONNAME", "") == "":
        return False, "WinSta0 interactive desktop session unavailable on host."
    return True, ""


def _run_live_a1_capture(
    tt: TakeTurn,
    accelerated_title_query: str | None,
    expected_quadrants: dict[str, tuple[int, int, int]] | None,
) -> tuple[VerdictLabel, str, bytes | None, int, int, str]:
    """Capture one live frame and content-verify it with real pixels.

    Args:
        tt: Live TakeTurn facade owning the window session.
        accelerated_title_query: Optional accelerated-target query.
        expected_quadrants: Optional expected quadrant map; when None the
            verifier can only return VERIFIED_NON_BLACK (never CONFIRMED).

    Returns:
        Tuple of (label, diagnostic, png bytes, width, height, note).
    """
    png_bytes: bytes | None = None
    frame_w = 0
    frame_h = 0
    capture_note = "no frame captured"
    a1_label = VerdictLabel.NEGATIVE_RESULT
    a1_diag = "Accelerated target unavailable on this host."
    try:
        adapter = _load_live_adapter()
        windows = adapter.enumerate_windows(None)
        query = (accelerated_title_query or "").strip().lower()
        target = None
        for info in windows:
            title = str(getattr(info, "title", "") or "")
            if query and query in title.lower():
                target = info
                break
        if target is None and not query:
            for info in windows:
                if getattr(info, "is_visible", True):
                    target = info
                    break
        if target is None:
            a1_diag = "No visible top-level window matched query %r." % (accelerated_title_query,)
        else:
            handle = str(getattr(target, "handle", ""))
            pid = int(getattr(target, "process_id", 0) or 0)
            session = tt.window.attach(platform="windows", pid=pid, handle=handle, adapter=adapter)
            try:
                tt.window.bind(session, {"handle": handle})
                obs = tt.observe.capture(session, label="spike-a", inline_bytes=True)
                raw_image = getattr(obs, "image_bytes", None)
                if raw_image:
                    png_bytes = bytes(raw_image)
                    rgba, frame_w, frame_h = _decode_png_rgba(png_bytes)
                    verified, reason, metrics = verify_raw_pixels(
                        rgba, frame_w, frame_h, expected_quadrants=expected_quadrants
                    )
                    capture_note = "verified=%s reason=%s metrics=%s" % (verified, reason, metrics)
                    if verified and reason == "CONFIRMED_MATCH":
                        a1_label = VerdictLabel.CONFIRMED
                        a1_diag = "Live capture verified: %s." % (reason,)
                    elif verified:
                        a1_label = VerdictLabel.NEGATIVE_RESULT
                        a1_diag = "Live capture non-black but unmatched: %s." % (reason,)
                    else:
                        a1_label = VerdictLabel.NEGATIVE_RESULT
                        a1_diag = "Live capture refused by verifier: %s." % (reason,)
                else:
                    a1_diag = "Capture returned no image bytes."
            finally:
                try:
                    tt.window.close(session)
                except TakeTurnError:
                    pass
    except CapabilityUnavailableError as err:
        a1_diag = "capability=%s operation=%s: %s" % (
            getattr(err, "capability", "?"),
            getattr(err, "operation", "?"),
            getattr(err, "message", str(err)),
        )
        if _is_detached_refusal(err):
            a1_label = VerdictLabel.ENVIRONMENT_LIMITED
            a1_diag = "%s Rerun: %s" % (a1_diag, _RERUN_WINSTA0)
        else:
            a1_label = VerdictLabel.NEGATIVE_RESULT
    except ObservationError as err:
        a1_diag = str(getattr(err, "message", str(err)))
        if _is_detached_refusal(err):
            a1_label = VerdictLabel.ENVIRONMENT_LIMITED
            a1_diag = "%s Rerun: %s" % (a1_diag, _RERUN_WINSTA0)
        else:
            a1_label = VerdictLabel.NEGATIVE_RESULT
    except TakeTurnError as err:
        a1_diag = "TakeTurn refusal: %s" % (getattr(err, "message", str(err)),)
        if _is_detached_refusal(err):
            a1_label = VerdictLabel.ENVIRONMENT_LIMITED
            a1_diag = "%s Rerun: %s" % (a1_diag, _RERUN_WINSTA0)
        else:
            a1_label = VerdictLabel.NEGATIVE_RESULT
    return a1_label, a1_diag, png_bytes, frame_w, frame_h, capture_note


def _run_cadence_a2(
    tt: TakeTurn, count: int
) -> tuple[dict[str, typing.Any], VerdictLabel, str, str | None]:
    """Measure live cadence and classify A2 feasibility honestly.

    Args:
        tt: Live TakeTurn facade owning cadence sessions.
        count: Cadence sample count for the A2 measurement.

    Returns:
        Tuple of (table, label, diagnostic, rerun-or-None).
    """

    def _live_capture() -> tuple[float, bytes]:
        session = None
        try:
            adapter = _load_live_adapter()
            windows = adapter.enumerate_windows(None)
            info = next((w for w in windows if getattr(w, "is_visible", True)), None)
            if info is None:
                raise ObservationError(backend="windows", reason="no visible window for cadence")
            handle = str(getattr(info, "handle", ""))
            pid = int(getattr(info, "process_id", 0) or 0)
            session = tt.window.attach(platform="windows", pid=pid, handle=handle, adapter=adapter)
            tt.window.bind(session, {"handle": handle})
            start = time.perf_counter()
            obs = tt.observe.capture(session, label="spike-a-cadence", inline_bytes=True)
            adapter_cost = (time.perf_counter() - start) * 1000.0
            raw_image = bytes(getattr(obs, "image_bytes", b"") or b"")
            return adapter_cost, raw_image
        finally:
            if session is not None:
                try:
                    tt.window.close(session)
                except TakeTurnError:
                    pass

    table = measure_cadence(_live_capture, sample_count=count)
    completed = int(table.get("completed_samples", 0))
    if completed == 0:
        a2_label = VerdictLabel.ENVIRONMENT_LIMITED
        a2_diag = (
            "Cadence measurement returned zero samples; no feasibility inference possible. Rerun: "
            + _RERUN_WINSTA0
        )
        return table, a2_label, a2_diag, _RERUN_WINSTA0
    feasibility, caveats = evaluate_feasibility(
        table["adapter_median_ms"], None, observer_caveats=["public facade wall-clock"]
    )
    a2_diag = "samples=%d adapter_median_ms=%.2f e2e_median_ms=%.2f caveats=%s" % (
        table["completed_samples"],
        table["adapter_median_ms"],
        table["e2e_median_ms"],
        "; ".join(caveats),
    )
    return table, feasibility, a2_diag, None


def execute_spike_a(
    accelerated_title_query: str | None = None,
    sample_count: int = 30,
    report_root: Path | str = ".",
    visual_root: Path | str = ".",
    interactive_check_override: bool | None = None,
    expected_quadrants: dict[str, tuple[int, int, int]] | None = None,
) -> tuple[SpikeVerdict, SpikeVerdict, list[SpikeFinding]]:
    """Run the Spike A harness and return verdicts plus findings.

    Args:
        accelerated_title_query: Optional accelerated-target query.
        sample_count: Cadence sample count for the A2 measurement.
        report_root: Directory root for the evidence bundle.
        visual_root: Directory root for visual-proof artifacts.
        interactive_check_override: Optional forced interactive flag.
        expected_quadrants: Optional expected quadrant map enabling a
            genuine CONFIRMED_MATCH on the live path.

    Returns:
        Tuple of (A1 verdict, A2 verdict, findings list).
    """
    _ = (accelerated_title_query, sample_count, visual_root)
    interactive, detail = _interactive_available(interactive_check_override)
    if not interactive:
        diag_a = detail
        diag_b = "Cadence benchmark requires interactive desktop for window presentation. " + detail
        rerun = _RERUN_WINSTA0
        refs = tuple(_write_limited_evidence(report_root, diag_a + "\n" + diag_b))
        host = _host_config(False)
        a1 = SpikeVerdict(
            spike_id="A",
            question_id="A1-accelerated-capture",
            question="Does accelerated capture overturn the Phase 1 R2 negative result?",
            verdict=VerdictLabel.ENVIRONMENT_LIMITED,
            evidence_refs=refs,
            host_config=host,
            diagnostic_verbatim=diag_a,
            rerun_instructions=rerun,
            contract_change="no change required",
            absorbing_phase="none",
        )
        a2 = SpikeVerdict(
            spike_id="A",
            question_id="A2-video-feasibility",
            question="Is per-interaction video capture feasible?",
            verdict=VerdictLabel.ENVIRONMENT_LIMITED,
            evidence_refs=refs,
            host_config=host,
            diagnostic_verbatim=diag_b,
            rerun_instructions=rerun,
            contract_change="no change required",
            absorbing_phase="Phase 6",
        )
        print(format_verdict_line(a1))
        print(format_verdict_line(a2))
        findings = [
            SpikeFinding.from_verdict("FINDING-SPIKE-A-A1", a1),
            SpikeFinding.from_verdict("FINDING-SPIKE-A-A2", a2),
        ]
        return a1, a2, findings
    count = max(1, int(sample_count))
    tt = TakeTurn(storage_root=str(Path(str(report_root)) / "spike_a_storage"))
    try:
        host = _host_config(True)
        a1_label, a1_diag, png_bytes, frame_w, frame_h, capture_note = _run_live_a1_capture(
            tt, accelerated_title_query, expected_quadrants
        )
        table, a2_label, a2_diag, a2_rerun = _run_cadence_a2(tt, count)
        if a1_label == VerdictLabel.ENVIRONMENT_LIMITED:
            a2_label = VerdictLabel.ENVIRONMENT_LIMITED
            a2_diag = "%s Rerun: %s" % (a1_diag, _RERUN_WINSTA0)
            a2_rerun = _RERUN_WINSTA0
        visual_path = _write_visual_proof(visual_root, png_bytes, capture_note)
        visual_display = visual_path if visual_path is not None else "none (no frame captured)"
        report_text = (
            "A1: %s\nA2: %s\nsamples=%d adapter_median_ms=%.2f e2e_median_ms=%.2f\n"
            "frame=%dx%d visual=%s\nnote=%s\n"
            % (
                a1_diag,
                a2_diag,
                table["completed_samples"],
                table["adapter_median_ms"],
                table["e2e_median_ms"],
                frame_w,
                frame_h,
                visual_display,
                capture_note,
            )
        )
        refs = tuple(_write_limited_evidence(report_root, report_text))
        if visual_path is not None:
            refs = refs + (visual_path,)
        a1_rerun = _RERUN_WINSTA0 if a1_label == VerdictLabel.ENVIRONMENT_LIMITED else None
        a1 = _build_verdict(
            "A1-accelerated-capture",
            "Does accelerated capture overturn the Phase 1 R2 negative result?",
            a1_label,
            refs,
            host,
            a1_diag,
            "none",
            rerun=a1_rerun,
        )
        a2 = _build_verdict(
            "A2-video-feasibility",
            "Is per-interaction video capture feasible?",
            a2_label,
            refs,
            host,
            a2_diag,
            "Phase 6",
            rerun=a2_rerun,
        )
        findings = [
            SpikeFinding.from_verdict("FINDING-SPIKE-A-A1", a1),
            SpikeFinding.from_verdict("FINDING-SPIKE-A-A2", a2),
        ]
        return a1, a2, findings
    finally:
        tt.shutdown()


def measure_single_session_cadence(
    tt: TakeTurn,
    sample_count: int = 30,
    window_query: str = "TakeTurn Fixture",
) -> tuple[dict[str, float], list[float], str | None]:
    """Measure single-session capture latency and cadence on a single bound session.

    Args:
        tt: Live TakeTurn facade owning the window session.
        sample_count: Number of consecutive frame captures to measure.
        window_query: Window title query used for attach.

    Returns:
        Tuple of (metrics, latencies_ms, failure_reason).
    """
    # DEVIATION FROM BLUEPRINT LITERAL TEXT: the blueprint pseudocode names
    # attach_window(query=...) / capture(session=...) / close_session(session=...),
    # but the frozen TakeTurn facade exposes attach_window(title_contains=...),
    # capture(session_id, ...) positionally, and close(session_id). The single
    # attach + N captures + finally-close structure is preserved exactly.
    start_total = time.perf_counter()
    latencies_ms: list[float] = []
    session_id: typing.Any = None
    try:
        session_id = tt.window.attach_window(
            title_contains=window_query, adapter=_load_live_adapter()
        )
        if session_id is None:
            return {}, [], "FAILED_TO_ATTACH_WINDOW"
        for _ in range(1, int(sample_count) + 1):
            t0 = time.perf_counter()
            tt.observe.capture(session_id, "cadence_frame", False)
            t1 = time.perf_counter()
            latencies_ms.append((t1 - t0) * 1000.0)
        end_total = time.perf_counter()
        total_seconds = end_total - start_total
        if not latencies_ms:
            return {}, [], "ZERO_SAMPLES_CAPTURED"
        sorted_latencies = sorted(latencies_ms)
        p50_ms = statistics.median(sorted_latencies)
        if len(sorted_latencies) >= 20:
            p95_ms = statistics.quantiles(sorted_latencies, n=100)[94]
        else:
            p95_idx = min(int(len(sorted_latencies) * 0.95), len(sorted_latencies) - 1)
            p95_ms = sorted_latencies[p95_idx]
        effective_fps = len(latencies_ms) / total_seconds if total_seconds > 0 else 0.0
        metrics = {
            "p50_ms": float(p50_ms),
            "p95_ms": float(p95_ms),
            "effective_fps": float(effective_fps),
            "completed_samples": float(len(latencies_ms)),
            "total_duration_s": float(total_seconds),
        }
        return metrics, latencies_ms, None
    except (TakeTurnError, Exception) as err:
        return {}, latencies_ms, str(err)
    finally:
        if session_id is not None:
            try:
                tt.window.close(session_id)
            except Exception:
                pass


def write_a2_single_session_verdict(
    report_root: Path | str,
    verdict_label: VerdictLabel,
    metrics: dict[str, float] | None,
    diagnostic: str,
    rerun_instructions: str | None = None,
) -> SpikeVerdict:
    """Construct ADR-402 SpikeVerdict and persist JSON to reports/spike_a/a2_single_session.json.

    Args:
        report_root: Directory root anchoring the verdict file.
        verdict_label: Verdict label to record.
        metrics: Measured cadence metrics, or None for environment-limited.
        diagnostic: Verbatim diagnostic text.
        rerun_instructions: Rerun instructions for environment-limited verdicts.

    Returns:
        The constructed SpikeVerdict.
    """
    base = Path(report_root)
    if base.name == "spike_a":
        target_file = base / "a2_single_session.json"
    else:
        target_file = base / "spike_a" / "a2_single_session.json"
    target_file.parent.mkdir(parents=True, exist_ok=True)
    is_interactive = verdict_label != VerdictLabel.ENVIRONMENT_LIMITED
    host = _host_config(is_interactive)
    if (
        metrics is not None
        and len(metrics) > 0
        and verdict_label != VerdictLabel.ENVIRONMENT_LIMITED
    ):
        measured_payload: dict[str, float] | None = {
            "p50_ms": float(metrics["p50_ms"]),
            "p95_ms": float(metrics["p95_ms"]),
            "effective_fps": float(metrics["effective_fps"]),
        }
    else:
        measured_payload = None
    ts_iso = get_evidence_timestamp()
    verdict_record = SpikeVerdict(
        spike_id="A",
        question_id="A2-single-session-cadence",
        question=(
            "What is the single-session capture latency (p50/p95) and achievable cadence (fps)"
            " via public observe.capture?"
        ),
        verdict=verdict_label,
        evidence_refs=("probes/spikes/reports/spike_a/a2_single_session.json",),
        host_config=host,
        measured=measured_payload,
        diagnostic_verbatim=diagnostic,
        rerun_instructions=rerun_instructions,
        contract_change="no change required",
        absorbing_phase="Phase 6",
        recorded_at=ts_iso,
    )
    serialized = {
        "spike_id": verdict_record.spike_id,
        "question_id": verdict_record.question_id,
        "question": verdict_record.question,
        "verdict": (
            verdict_record.verdict.value
            if hasattr(verdict_record.verdict, "value")
            else str(verdict_record.verdict)
        ),
        "evidence_refs": list(verdict_record.evidence_refs),
        "host_config": {
            "os_name": host.os_name,
            "os_build": host.os_build,
            "cpu": host.cpu,
            "gpu": host.gpu,
            "interactive_desktop": host.interactive_desktop,
            "display_topology": list(host.display_topology),
            "captured_at": host.captured_at,
            "python_version": host.python_version,
        },
        "measured": dict(measured_payload) if measured_payload is not None else None,
        "diagnostic_verbatim": verdict_record.diagnostic_verbatim,
        "rerun_instructions": verdict_record.rerun_instructions,
        "contract_change": verdict_record.contract_change,
        "absorbing_phase": verdict_record.absorbing_phase,
        "recorded_at": verdict_record.recorded_at,
    }
    target_file.write_text(json.dumps(serialized, indent=2, sort_keys=True), encoding="utf-8")
    return verdict_record


def execute_single_session_cadence(
    sample_count: int = 30,
    report_root: Path | str = "probes/spikes/reports",
    window_query: str = "TakeTurn Fixture",
) -> SpikeVerdict:
    """Execute the single-session cadence re-measure and return the constructed SpikeVerdict.

    Args:
        sample_count: Number of consecutive frame captures to measure.
        report_root: Directory root anchoring the verdict file.
        window_query: Window title query used for attach.

    Returns:
        The constructed SpikeVerdict.
    """
    is_interactive, refusal_reason = _interactive_available(None)
    if not is_interactive:
        return write_a2_single_session_verdict(
            report_root,
            VerdictLabel.ENVIRONMENT_LIMITED,
            None,
            "Interactive desktop unavailable: " + refusal_reason,
            _RERUN_WINSTA0,
        )
    temp_storage = Path(str(report_root)) / "spike_a_storage"
    tt = TakeTurn(storage_root=str(temp_storage))
    try:
        metrics, _latencies, failure_reason = measure_single_session_cadence(
            tt, sample_count, window_query
        )
        if failure_reason is not None:
            if (
                _is_detached_refusal(typing.cast(typing.Any, failure_reason))
                or failure_reason == "ZERO_SAMPLES_CAPTURED"
            ):
                return write_a2_single_session_verdict(
                    report_root,
                    VerdictLabel.ENVIRONMENT_LIMITED,
                    None,
                    "Cadence run environment limited: " + failure_reason,
                    _RERUN_WINSTA0,
                )
            return write_a2_single_session_verdict(
                report_root,
                VerdictLabel.NEGATIVE_RESULT,
                None,
                "Cadence measurement failed: " + failure_reason,
                None,
            )
        fps = metrics["effective_fps"]
        p95 = metrics["p95_ms"]
        if fps >= 10.0 and p95 <= 100.0:
            label = VerdictLabel.CONFIRMED
            diag = (
                "CONFIRMED: sustained "
                + str(fps)
                + " fps (>=10.0) with p95 "
                + str(p95)
                + " ms (<=100.0)"
            )
        else:
            label = VerdictLabel.NEGATIVE_RESULT
            diag = (
                "NEGATIVE_RESULT: effective_fps="
                + str(fps)
                + " (target >=10.0), p95_ms="
                + str(p95)
                + " (target <=100.0)"
            )
        return write_a2_single_session_verdict(report_root, label, metrics, diag, None)
    finally:
        tt.shutdown()


def run(argv: list[str] | None = None) -> int:
    """Entry point for the Spike A harness.

    Args:
        argv: Optional argument list; defaults to sys.argv[1:].

    Returns:
        Process exit code (0 on success).

    Raises:
        TakeTurnError: Live-path refusal surface is captured into
            verdict diagnostics, not raised; unexpected errors
            propagate to the caller.
    """
    args = argv if argv is not None else sys.argv[1:]
    if "--remeasure" in args:
        verdict = execute_single_session_cadence(sample_count=30)
        print(format_verdict_line(verdict), flush=True)
        return 0
    a1, a2, _findings = execute_spike_a()
    print(format_verdict_line(a1), flush=True)
    print(format_verdict_line(a2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
