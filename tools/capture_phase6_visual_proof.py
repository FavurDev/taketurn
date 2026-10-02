"""Phase 6 Sprint 4 Task 4 visual-proof artifact generator (VC-4.4, M4 exit proof).

Stdlib-only script driving a live bounded TkinterFixture plus an in-process
loopback MCP fixture through TakeTurn's public runtime to produce the
visual-proof/phase-6/ artifact set: before/after observation PNGs for 3
mixed-sequence runs, recorded frame PNGs, and an authoritative manifest.json
whose operation IDs come straight from each run's timeline.json.

Public functions (imported by tests/gui/test_phase6_visual_proof.py):
    validate_png_bytes(png_bytes)
    capture_phase6_visual_proof(output_dir, runs_count=3)
    main()

All taketurn/tests imports live inside functions so this module stays
stdlib-only at import time (mirroring tools/capture_sprint4_visual_proof.py).
"""

from __future__ import annotations

import datetime
import json
import os
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_T2_TYPED_TEXT = "HELLO-T2"


def _paeth_predictor(a: int, b: int, c: int) -> int:
    """Return the RFC 2083 Paeth predictor for three neighboring bytes."""
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter_scanlines(raw: bytes, width: int, height: int, bytes_per_pixel: int) -> bytes:
    """Reverse PNG per-row filters (None/Sub/Up/Average/Paeth) per RFC 2083.

    Args:
        raw: Decompressed IDAT bytes including per-row filter bytes.
        width: Image width in pixels.
        height: Image height in pixels.
        bytes_per_pixel: Bytes per pixel (3 for RGB, 4 for RGBA).

    Returns:
        Reconstructed pixel bytes without filter bytes.

    Raises:
        ValueError: On unknown filter type or length mismatch.
    """
    stride = 1 + width * bytes_per_pixel
    if len(raw) != stride * height:
        raise ValueError("IDAT scanline length mismatch")
    out = bytearray(width * bytes_per_pixel * height)
    prev = bytearray(width * bytes_per_pixel)
    for y in range(height):
        row_start = y * stride
        ftype = raw[row_start]
        if ftype > 4:
            raise ValueError(f"Unsupported PNG filter type: {ftype}")
        filt = raw[row_start + 1 : row_start + stride]
        recon = bytearray(width * bytes_per_pixel)
        for i in range(len(recon)):
            f = filt[i]
            a = recon[i - bytes_per_pixel] if i >= bytes_per_pixel else 0
            b = prev[i]
            c = prev[i - bytes_per_pixel] if i >= bytes_per_pixel else 0
            if ftype == 0:
                val = f
            elif ftype == 1:
                val = (f + a) & 0xFF
            elif ftype == 2:
                val = (f + b) & 0xFF
            elif ftype == 3:
                val = (f + ((a + b) >> 1)) & 0xFF
            else:
                val = (f + _paeth_predictor(a, b, c)) & 0xFF
            recon[i] = val
        out[y * width * bytes_per_pixel : (y + 1) * width * bytes_per_pixel] = recon
        prev = recon
    return bytes(out)


def validate_png_bytes(png_bytes: bytes) -> tuple[int, int]:
    """Validate PNG signature, IHDR dimensions, and non-blank IDAT payload.

    Scanline rows are unfiltered per RFC 2083 (filter types 0-4) before
    variance and lit-ratio computation.

    Args:
        png_bytes: Complete PNG file bytes.

    Returns:
        Tuple of (width, height) parsed from the IHDR chunk.

    Raises:
        ValueError: If the payload is too small, has a bad signature, has a
            non-IHDR first chunk, non-positive dimensions, an unsupported
            bit depth or color type, or a uniform/under-illuminated IDAT
            stream.
    """
    if len(png_bytes) < 8:
        raise ValueError("Payload too small for PNG")
    if png_bytes[:8] != _PNG_SIGNATURE:
        raise ValueError("Invalid PNG signature")
    pos = 8
    if len(png_bytes) < 26:
        raise ValueError("Payload too small for IHDR")
    (length,) = struct.unpack(">I", png_bytes[pos : pos + 4])
    chunk_type = png_bytes[pos + 4 : pos + 8]
    if chunk_type != b"IHDR":
        raise ValueError("First chunk must be IHDR")
    if length != 13:
        raise ValueError("Invalid IHDR chunk length")
    width, height, _bit_depth, _color_type = struct.unpack(">IIBB", png_bytes[pos + 8 : pos + 18])
    if width <= 0 or height <= 0:
        raise ValueError("Invalid dimensions in IHDR")
    if _bit_depth != 8 or _color_type not in (2, 6):
        raise ValueError("Unsupported PNG format: bit_depth must be 8 and color_type RGB/RGBA")
    pos += 12 + length
    idat = bytearray()
    while pos + 8 <= len(png_bytes):
        (chunk_len,) = struct.unpack(">I", png_bytes[pos : pos + 4])
        ctype = png_bytes[pos + 4 : pos + 8]
        data = png_bytes[pos + 8 : pos + 8 + chunk_len]
        if ctype == b"IDAT":
            idat.extend(data)
        elif ctype == b"IEND":
            break
        pos += 12 + chunk_len
    if not idat:
        raise ValueError("Missing IDAT stream")
    try:
        pixels = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise ValueError(f"IDAT stream does not decompress: {exc}") from exc
    bytes_per_pixel = 4 if _color_type == 6 else 3
    recon = _unfilter_scanlines(pixels, width, height, bytes_per_pixel)
    first_rgb: tuple[int, int, int] | None = None
    has_variance = False
    lit_count = 0
    total_pixels = width * height
    for y in range(height):
        row_start = y * width * bytes_per_pixel
        for x in range(width):
            px = row_start + x * bytes_per_pixel
            r = recon[px + 0]
            g = recon[px + 1]
            b = recon[px + 2]
            rgb = (r, g, b)
            if first_rgb is None:
                first_rgb = rgb
            elif not has_variance and rgb != first_rgb:
                has_variance = True
            if r > 5 or g > 5 or b > 5:
                lit_count += 1
    if not has_variance:
        raise ValueError("Uniform-color image payload detected: frame is monochromatic")
    if (lit_count / total_pixels) < 0.005:
        raise ValueError("Under-illuminated frame detected: less than 0.5% lit pixels")
    return width, height


def _desktop_available() -> bool:
    """Probe for an interactive WinSta0 desktop without pytest dependency.

    Returns:
        True when a WinSta0 desktop window exists and tkinter can
        create a root window; False on non-Windows platforms or when
        either probe raises.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes
    except ImportError:
        return False
    try:
        if not ctypes.windll.user32.GetDesktopWindow():
            return False
    except (OSError, AttributeError, ValueError):
        return False
    try:
        import tkinter
    except ImportError:
        return False
    try:
        root = tkinter.Tk()
        root.withdraw()
        root.update()
        root.destroy()
    except (tkinter.TclError, OSError, RuntimeError):
        return False
    return True


def _wait_until(predicate: Any, timeout_sec: float = 5.0) -> bool:
    """Poll a predicate until truthy or timeout.

    Args:
        predicate: Zero-argument callable polled every 50 ms.
        timeout_sec: Maximum wait in seconds before giving up.

    Returns:
        True when the predicate turned truthy within the timeout,
        otherwise the final predicate value coerced to bool.
    """
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return bool(predicate())


def _focus_and_settle(tt: Any, session_id: Any, timeout_sec: float = 10.0) -> bool:
    """Focus the session window and settle briefly.

    Args:
        tt: TakeTurn runtime instance exposing ``window.focus``.
        session_id: Attached session identifier to focus.
        timeout_sec: Maximum wait in seconds for focus to succeed.

    Returns:
        True when focus succeeded within the timeout, False otherwise.
    """
    deadline = time.monotonic() + timeout_sec
    focused = False
    while time.monotonic() < deadline:
        try:
            if tt.window.focus(session_id):
                focused = True
                break
        except (RuntimeError, OSError, ValueError, AttributeError) as exc:
            print(f"focus attempt failed: {exc}", file=sys.stderr)
        time.sleep(0.1)
    time.sleep(0.3)
    return focused


def _record_mixed_sequence_with_observations(
    tt: Any, session_id: Any, bx: int, by: int, record_frames: bool
) -> tuple[Any, Any, Any]:
    """Record the 9-op mixed sequence with before/after observation screenshots.

    Args:
        tt: TakeTurn runtime instance.
        session_id: Attached session identifier.
        bx: Button client coordinate X.
        by: Button client coordinate Y.
        record_frames: Enables frame recording when True (run 1 only).

    Returns:
        Tuple of (interaction, ack_before, ack_after).
    """
    from taketurn.sequence.model import EvidencePolicy, RecordingPolicy

    if record_frames:
        recording = RecordingPolicy(frames=True, frame_interval_ms=250, video="if_available")
    else:
        recording = RecordingPolicy(frames=False, video="off")
    builder = tt.interact(
        session_id,
        evidence=EvidencePolicy(retention="always"),
        recording=recording,
    )
    ack_before = builder.observe.screenshot(label="before")
    builder.instrument.call("echo_tool", arguments={"message": "hello-t2"}, timeout_ms=5000)
    builder.window.click(at={"x": bx, "y": by}, button="left")
    builder.window.type_text(_T2_TYPED_TEXT)
    hold_acks = builder.hold_key("shift", duration_ms=400)
    assert len(hold_acks) == 3
    builder.wait(500)
    ack_after = builder.observe.screenshot(label="after")
    return builder.run(), ack_before, ack_after


def capture_phase6_visual_proof(output_dir: Path | str, runs_count: int = 3) -> dict[str, Any]:
    """Execute mixed-sequence runs and emit the visual-proof artifact set.

    Args:
        output_dir: Destination path for visual-proof artifacts.
        runs_count: Number of consecutive mixed-sequence runs (default 3).

    Returns:
        Dictionary containing the parsed manifest data.

    Raises:
        RuntimeError: If the desktop is unavailable, a run fails, or an
            artifact is invalid.
    """
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from taketurn.artifacts import StorageManager
    from taketurn.capabilities import (
        PHASE1_WINDOWS_EVIDENCE_TABLE,
        Capability,
        CapabilityGate,
        CapabilityRecord,
        CapabilitySnapshot,
    )
    from taketurn.sequence.evidence import EvidenceWriter
    from taketurn.sequence.results import RunRecord
    from taketurn.window.adapters import select_adapter

    if not _desktop_available():
        raise RuntimeError("ENVIRONMENT_LIMITED: WinSta0 interactive desktop unavailable")

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "frames").mkdir(parents=True, exist_ok=True)

    class _LoopbackSession:
        tools: bool = True
        resources: bool = True

        def __init__(self, log: list[str]) -> None:
            self._log = log
            self.capabilities: Any = SimpleNamespace(tools=True, resources=True)

        async def discover(self) -> Any:
            return SimpleNamespace(supported_versions=["2026-07-28"])

        async def initialize(self) -> Any:
            return SimpleNamespace(
                protocolVersion="2026-07-28", capabilities={"tools": {}, "resources": {}}
            )

        async def list_tools(self) -> Any:
            return SimpleNamespace(
                tools=[
                    SimpleNamespace(
                        name="echo_tool",
                        description="Echoes input back",
                        inputSchema={
                            "type": "object",
                            "properties": {"message": {"type": "string"}},
                        },
                    )
                ]
            )

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
            self._log.append(f"instrument:{name}")
            message = str(arguments.get("text", "") or arguments.get("message", ""))
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text=f"Echo: {message}")],
                structuredContent={"echo": message, "timestamp": "2026-07-28T00:00:00Z"},
                isError=False,
            )

        async def list_resources(self) -> Any:
            return SimpleNamespace(resources=[])

        async def read_resource(self, uri: str) -> Any:
            return SimpleNamespace(contents=[])

    def _session_factory_for(log: list[str]) -> Any:
        session = _LoopbackSession(log)

        @asynccontextmanager
        async def _ctx() -> Any:
            yield (session, None)

        def _factory(endpoint: Any) -> Any:
            return _ctx()

        return _factory

    import taketurn as tt_module
    from tests.gui.fixtures.tkinter_fixture import TkinterFixture

    mcp_log: list[str] = []
    runs_metadata: list[dict[str, Any]] = []
    frames_metadata: list[str] = []

    with tempfile.TemporaryDirectory(prefix="phase6-visual-proof-") as temp_storage_dir:
        records = dict(PHASE1_WINDOWS_EVIDENCE_TABLE)
        records[Capability.FOCUS_WINDOW] = CapabilityRecord(
            capability=Capability.FOCUS_WINDOW,
            available=True,
            verdict="OK",
            evidence="Interactive WinSta0 desktop present; focus functional",
            source="tools/capture_phase6_visual_proof.py",
        )
        snapshot = CapabilitySnapshot(platform="windows", backend="gdi", records=records)
        tt = tt_module.TakeTurn(
            storage_root=temp_storage_dir,
            capabilities=CapabilityGate(snapshot_provider=lambda: snapshot),
        )
        fixture = TkinterFixture(title="TakeTurn Visual Proof Phase 6")
        fixture.start(timeout_sec=5.0)
        try:
            if not _wait_until(lambda: fixture.get_window_handle(), timeout_sec=5.0):
                raise RuntimeError("Fixture window handle never became available")
            time.sleep(1.0)
            if not _wait_until(lambda: fixture.get_button_client_point() != (10, 10), 5.0):
                raise RuntimeError("Fixture button point never settled to real geometry")
            hwnd = fixture.get_window_handle()
            bx, by = fixture.get_button_client_point()
            adapter_cls = select_adapter(platform_override="win32")
            session_id = tt.window.attach(
                platform="windows",
                pid=os.getpid(),
                handle=hwnd,
                adapter=adapter_cls(),
            )
            from taketurn.instrument.providers.mcp import McpProvider

            provider = McpProvider(endpoint=None, session_factory=_session_factory_for(mcp_log))  # type: ignore[arg-type]
            tt.instrument.attach_mcp(session_id, provider=provider, timeout_ms=5000)
            if not _focus_and_settle(tt, session_id):
                raise RuntimeError("Window focus never settled")

            for run_index in range(1, runs_count + 1):
                fixture.set_typed_text("")
                fixture.reset_click_count()
                if not _wait_until(lambda: fixture.get_typed_text() == "", timeout_sec=5.0):
                    raise RuntimeError(f"run {run_index}: entry reset never observable")
                if not _wait_until(lambda: fixture.get_click_count() == 0, timeout_sec=5.0):
                    raise RuntimeError(f"run {run_index}: click reset never observable")
                if not _focus_and_settle(tt, session_id):
                    raise RuntimeError(f"run {run_index}: focus never settled")

                record_frames = run_index == 1
                interaction, ack_before, ack_after = _record_mixed_sequence_with_observations(
                    tt, session_id, int(bx), int(by), record_frames
                )
                result = tt.execute(interaction)

                if result.status != "completed":
                    raise RuntimeError(f"run {run_index}: status={result.status}")
                if not all(step.status == "ok" for step in result.steps):
                    raise RuntimeError(f"run {run_index}: not all steps ok")
                if not _wait_until(
                    lambda: fixture.get_typed_text() == _T2_TYPED_TEXT, timeout_sec=10.0
                ):
                    raise RuntimeError(f"run {run_index}: typed text never observed")
                if fixture.get_held_keys() != frozenset():
                    raise RuntimeError(f"run {run_index}: held keys not released")

                # IMPLEMENTATION DECISION: prefer executor-owned evidence_dir when
                # populated, else persist via EvidenceWriter/RunRecord (Task 2
                # pattern). Rationale: TakeTurn.execute does not write evidence
                # itself in this codebase, so evidence_dir is None and the manual
                # write is the only path to timeline.json/manifest.json.
                # Alternatives: rely solely on evidence_dir (yields no evidence).
                run_rel: str | None = getattr(result, "evidence_dir", None)
                if not run_rel:
                    writer = EvidenceWriter(StorageManager(Path(temp_storage_dir)))
                    run_rel = writer.write(
                        RunRecord(interaction=interaction, result=result),
                        interaction.evidence,
                    )
                if not run_rel:
                    raise RuntimeError(f"run {run_index}: evidence write returned None")
                source_run_dir = Path(temp_storage_dir) / run_rel
                if not source_run_dir.is_dir():
                    raise RuntimeError(f"run {run_index}: evidence dir missing at {source_run_dir}")

                timeline_data = json.loads(
                    (source_run_dir / "timeline.json").read_text(encoding="utf-8")
                )
                # Timeline also carries executor frame-capture steps (op_90xx);
                # the manifest lists the interaction's own operations in
                # timeline order.
                interaction_op_ids = {op.operation_id for op in interaction.operations}
                ordered_op_ids = [
                    event["op_id"]
                    for event in timeline_data
                    if event["op_id"] in interaction_op_ids
                ]
                run_manifest = json.loads(
                    (source_run_dir / "manifest.json").read_text(encoding="utf-8")
                )
                honest_status = run_manifest.get("status", "completed")

                obs_dir = source_run_dir / "observations"
                obs_before = obs_dir / (ack_before.operation_id + ".png")
                obs_after = obs_dir / (ack_after.operation_id + ".png")
                before_bytes = obs_before.read_bytes()
                after_bytes = obs_after.read_bytes()
                validate_png_bytes(before_bytes)
                validate_png_bytes(after_bytes)
                dest_before = out / f"run{run_index}_before.png"
                dest_after = out / f"run{run_index}_after.png"
                dest_before.write_bytes(before_bytes)
                dest_after.write_bytes(after_bytes)

                if record_frames:
                    frames_src = source_run_dir / "frames"
                    frame_files = sorted(frames_src.glob("*.png")) if frames_src.is_dir() else []
                    if not frame_files:
                        raise RuntimeError(f"run {run_index}: no frame PNGs recorded")
                    for frame_file in frame_files:
                        frame_bytes = frame_file.read_bytes()
                        validate_png_bytes(frame_bytes)
                        dest_frame = out / "frames" / frame_file.name
                        dest_frame.write_bytes(frame_bytes)
                        frames_metadata.append("frames/" + frame_file.name)

                runs_metadata.append(
                    {
                        "run_id": result.run_id,
                        "run_index": run_index,
                        "status": honest_status,
                        "operation_ids": ordered_op_ids,
                        "artifacts": {
                            "before_png": f"run{run_index}_before.png",
                            "after_png": f"run{run_index}_after.png",
                        },
                        "source_evidence_path": str(run_rel),
                    }
                )
        finally:
            try:
                tt.instrument.detach(session_id)
            except (RuntimeError, OSError, ValueError, AttributeError) as exc:
                print(f"instrument detach failed during teardown: {exc}", file=sys.stderr)
            try:
                tt.sessions.close(session_id)
            except (RuntimeError, OSError, ValueError, AttributeError) as exc:
                print(f"session close failed during teardown: {exc}", file=sys.stderr)
            fixture.stop(timeout_sec=5.0)
            try:
                tt.shutdown()
            except (RuntimeError, OSError, ValueError, AttributeError) as exc:
                print(f"runtime shutdown failed during teardown: {exc}", file=sys.stderr)

    manifest: dict[str, Any] = {
        "phase": "6",
        "sprint": "4",
        "task": "4",
        "milestone": "M4",
        "generated_utc": datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z"),
        "generator": "tools/capture_phase6_visual_proof.py",
        "runs_count": runs_count,
        "runs": runs_metadata,
        "frames": frames_metadata,
        "verdict": "COMPLETED",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    """CLI entry point for visual-proof artifact generation.

    Returns:
        Exit code 0 on successful generation or honest ENVIRONMENT_LIMITED
        skip, non-zero on failure.
    """
    if not _desktop_available():
        print(
            "ENVIRONMENT_LIMITED: WinSta0 interactive desktop unavailable; visual-proof skipped honestly"
        )
        return 0
    target = Path("visual-proof/phase-6")
    try:
        capture_phase6_visual_proof(target, runs_count=3)
    except RuntimeError as exc:
        if str(exc).startswith("ENVIRONMENT_LIMITED"):
            print(str(exc))
            return 0
        raise
    print("Successfully wrote visual verification artifacts to " + str(target))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
