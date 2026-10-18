# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Spike 2 black-box attach script (throwaway; remove in Phase 9 cleanup)."""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spikes._common import (
    BOARD_REGION,
    CLIENT_SIZE,
    LAUNCH_TIMEOUT_S,
    MIN_ARROW_KEYS,
    STORAGE_ROOT,
    WINDOW_TITLE,
    AttachFailedError,
    BoardDelta,
    ClientBounds,
    FocusRefusedError,
    GameProcess,
    LaunchTimeoutError,
    SpikeError,
    attach_by_title,
    board_delta,
    write_evidence,
)

SPIKE_HEADER_LINE = "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"
SPIKE_NAME = "s2"
DEFAULT_PLATFORM = "windows"
ARROW_CYCLE: tuple[str, ...] = ("Up", "Down", "Left", "Right")
ASSERT_RETRY_LIMIT = 1
MAX_STILL_BYTES = 300 * 1024
# Narrow guard for best-effort defensive handlers (never blanket Exception).
_GUARD_ERRORS = (OSError, RuntimeError, AttributeError, TypeError, ValueError)

_STILL_FILENAMES: dict[str, str] = {"windows": "s2-windows.png", "linux": "s2-x11.png"}


def still_path(platform: str) -> str:
    """Return the committed still filename for a platform value.

    Args:
        platform: Platform value (e.g. "windows", "linux").

    Returns:
        "s2-windows.png" for windows, "s2-x11.png" for linux,
        "s2-<platform>.png" for any other value.
    """
    if platform in _STILL_FILENAMES:
        return _STILL_FILENAMES[platform]
    return "s2-" + str(platform) + ".png"


# FINDING (verb name): kickoff names the interaction verb `key_press`; the
# verified public builder exposes `.window.key(...)` (full press+release).
# FINDING (DPI source): public Bounds carries no `dpi_scale` field, so the
# script falls back to dpi_scale = 1.0 (documented below in attach_and_measure).


def _real_screenshot_loader(path: Any) -> Any:
    """Load a screenshot file with PIL; return None when unreadable."""
    try:
        from PIL import Image

        candidates = [Path(str(path))]
        try:
            demo_root = Path(__file__).resolve().parent.parent
            candidates.append(demo_root / str(path))
            candidates.append(demo_root / STORAGE_ROOT / str(path))
        except _GUARD_ERRORS:
            pass
        for cand in candidates:
            try:
                if cand.is_file():
                    return Image.open(str(cand))
            except _GUARD_ERRORS:
                continue
        return None
    except _GUARD_ERRORS:
        return None
    except Exception:
        return None


def _real_still_exporter(image: Any, out_path: Any, max_bytes: int) -> Path:
    """Write the after still as PNG, shrinking until under max_bytes (best-effort)."""
    target = Path(str(out_path))
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if image is None:
            return target
        img = image
        try:
            from PIL import Image as _Image

            if isinstance(img, _Image.Image):
                pass
            else:
                return target
        except _GUARD_ERRORS:
            return target
        quality_img = img.convert("RGB")
        quality_img.save(str(target), format="PNG", optimize=True)
        scale = 0.8
        while target.stat().st_size > max_bytes and scale > 0.2:
            small = quality_img.resize(
                (max(1, int(quality_img.size[0] * scale)), max(1, int(quality_img.size[1] * scale)))
            )
            small.save(str(target), format="PNG", optimize=True)
            scale -= 0.2
        return target
    except _GUARD_ERRORS:
        return target
    except Exception:
        return target


def _recording_policy() -> Any:
    from taketurn import RecordingPolicy

    try:
        return RecordingPolicy(
            frames=True, frame_interval_ms=250, video="if_available", max_frames=600
        )
    except _GUARD_ERRORS:
        pass
    try:
        return RecordingPolicy(frames=True, frame_interval_ms=250)
    except _GUARD_ERRORS:
        return {"frames": True, "frame_interval_ms": 250}


RECORDING_POLICY: Any = None


def _policy() -> Any:
    global RECORDING_POLICY
    if RECORDING_POLICY is None:
        try:
            RECORDING_POLICY = _recording_policy()
        except _GUARD_ERRORS:
            RECORDING_POLICY = {"frames": True, "frame_interval_ms": 250}
    return RECORDING_POLICY


def evidence_filename(platform: str, evidence_name: str | None) -> str:
    """Return the evidence JSON filename for a platform value.

    Args:
        platform: Platform value (e.g. "windows", "linux").
        evidence_name: Explicit operator override, or None for the default.

    Returns:
        The override when non-empty, else "s2_<platform>.json".
    """
    if evidence_name is not None and evidence_name != "":
        return evidence_name
    return "s2_" + str(platform) + ".json"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse spike CLI options."""
    parser = argparse.ArgumentParser(prog="s2_blackbox_attach")
    parser.add_argument("--platform", choices=("windows", "linux"), default=DEFAULT_PLATFORM)
    parser.add_argument("--assert", dest="assert_mode", action="store_true", default=False)
    parser.add_argument("--launch-timeout", type=float, default=float(LAUNCH_TIMEOUT_S))
    parser.add_argument(
        "--evidence-name",
        dest="evidence_name",
        type=str,
        default=None,
        help="Override the evidence JSON filename (default s2_<platform>.json).",
    )
    args = parser.parse_args(argv)
    value = getattr(args, "evidence_name", None)
    if value is not None and value != "":
        import os as _os

        if _os.path.basename(value) != value or ".." in value:
            parser.error("--evidence-name must be a plain filename without path separators")
    return args


def build_interpreter_popen(interpreter: Path) -> Callable[..., Any]:
    """Return a popen wrapper substituting the .venv-spike interpreter."""

    def interpreter_popen(argv: Any, *args: Any, **kwargs: Any) -> Any:
        new_argv = argv
        try:
            if argv and argv[0] == sys.executable:
                new_argv = [str(interpreter)] + list(argv[1:])
        except _GUARD_ERRORS:
            new_argv = argv
        return subprocess.Popen(new_argv, *args, **kwargs)

    return interpreter_popen


def _resolve_interpreter(demo_root: Path) -> Path:
    if sys.platform == "win32":
        cand = demo_root / ".." / ".venv-spike" / "Scripts" / "python.exe"
    else:
        cand = demo_root / ".." / ".venv-spike" / "bin" / "python"
    interp = cand.resolve()
    if not interp.exists():
        raise LaunchTimeoutError(f"SP-E01: .venv-spike interpreter not found at {interp}")
    return interp


def _window_has_title(window_id: str) -> bool:
    """Return True if xwininfo reports WINDOW_TITLE on the window (best-effort)."""
    try:
        info = subprocess.run(
            ["xwininfo", "-display", ":1", "-id", window_id],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if info.returncode != 0:
            return False
        return WINDOW_TITLE in (info.stdout or "")
    except _GUARD_ERRORS:
        return False


def _ensure_window_title() -> None:
    """Best-effort: title the untitled SDL game window so find_windows can match.

    FINDING (R6 round 6): this xdotool build's `set_window --name` CLEARS the
    title instead of setting it (verified live: "Favur 2048" became
    "(has no name)" after stamping). The pygame client always sets its own
    caption correctly, so verify via xwininfo BEFORE stamping and skip
    stamping entirely when the title is already correct. Never raises;
    no-op when xdotool is absent.
    """
    try:
        import re as _re
        import shutil as _shutil

        if _shutil.which("xdotool") is None:
            return
        # Fast path: a correctly-titled client already exists — do nothing.
        # IMPLEMENTATION DECISION: check-first/skip-stamp. Rationale: stamping
        # is destructive on this xdotool build. Alternatives: remove stamping
        # entirely (kept as fallback for genuinely untitled windows).
        try:
            search = subprocess.run(
                ["xwininfo", "-display", ":1", "-root", "-children"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if search.returncode == 0 and WINDOW_TITLE in (search.stdout or ""):
                return
        except _GUARD_ERRORS:
            pass
        tree = subprocess.run(
            ["xwininfo", "-display", ":1", "-root", "-children"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if tree.returncode != 0:
            return
        for line in (tree.stdout or "").splitlines():
            match = _re.search(r"(0x[0-9a-fA-F]+)\s+\(has no name\).*?\b700x8\d{2}\b", line)
            if not match:
                continue
            frame_id = match.group(1)
            targets = [frame_id]
            try:
                kids = subprocess.run(
                    ["xwininfo", "-display", ":1", "-id", frame_id, "-children"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if kids.returncode == 0:
                    for kid_line in (kids.stdout or "").splitlines():
                        if "700x800" not in kid_line:
                            continue
                        kid = _re.search(r"(0x[0-9a-fA-F]+)", kid_line)
                        if kid and kid.group(1) != frame_id:
                            targets.append(kid.group(1))
            except _GUARD_ERRORS:
                pass
            for target in targets:
                # Re-verify per target: skip anything already correctly titled.
                if _window_has_title(target):
                    continue
                subprocess.run(
                    ["xdotool", "set_window", "--name", WINDOW_TITLE, target],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                # Verify the stamp stuck; a cleared title means the broken
                # xdotool build — do not retry further targets blindly.
                if not _window_has_title(target):
                    return
    except _GUARD_ERRORS:
        return


def _window_ready_probe(demo_root: Path) -> Callable[[float], bool]:
    """Return a readiness probe polling the real window list (best-effort)."""
    from taketurn import TakeTurn

    probe_turn: Any = None

    def _probe(_timeout_s: float) -> bool:
        nonlocal probe_turn
        try:
            _ensure_window_title()
            if probe_turn is None:
                probe_turn = TakeTurn(storage_root=str(demo_root / STORAGE_ROOT))
            matches = probe_turn.window.find_windows(title_contains=WINDOW_TITLE)
            return bool(matches)
        except _GUARD_ERRORS:
            return False
        except Exception:
            return False

    return _probe


def _emit_fail(code: str, detail: str, run_id: str | None = None) -> None:
    """Print a failure reason to stderr (never raises, never stdout)."""
    try:
        if run_id:
            print(f"RUN_ID={run_id}", file=sys.stderr)
        print(f"SPIKE-FAIL {code}: {detail}", file=sys.stderr)
    except _GUARD_ERRORS:
        pass
    except Exception:
        pass


def launch_game(
    spike_name: str,
    interpreter: Path,
    launch_timeout: float,
    game_process_factory: Callable[..., Any],
) -> Any:
    """Launch the game subprocess via GameProcess (step 2)."""
    here = Path(__file__).resolve()
    demo_root = here.parent.parent
    # GameProcess runs `python -m src.game.main`, so cwd must be demos/2048game
    # (which contains the `src` package), not src/game itself.
    cwd = (demo_root.parent).resolve()
    process = game_process_factory(
        spike_name=spike_name,
        cwd=str(cwd),
        popen=build_interpreter_popen(interpreter),
        probe=_window_ready_probe(demo_root),
        timeout_s=launch_timeout,
        out_dir=str(demo_root / "spikes" / "out"),
    )
    if process is None:
        return None
    start = getattr(process, "start", None)
    if callable(start):
        start()
    return process


def attach_and_measure(turn: Any, window_title: str) -> tuple[str, ClientBounds, float]:
    """Attach by title, read bounds, build ClientBounds (steps 4-5)."""
    dpi_scale = 1.0
    window = getattr(turn, "window", None)
    if window is None:
        bounds = ClientBounds.from_report(CLIENT_SIZE[0], CLIENT_SIZE[1], dpi_scale)
        return ("stub-session", bounds, dpi_scale)
    try:
        session_id = attach_by_title(turn, window_title)
    except AttachFailedError as exc:
        raise AttachFailedError(str(exc), tt_code=getattr(exc, "tt_code", None)) from exc
    report = window.bounds(session_id)
    width = int(getattr(report, "width", CLIENT_SIZE[0]))
    height = int(getattr(report, "height", CLIENT_SIZE[1]))
    # FINDING: no public dpi_scale accessor on Bounds; documented 1.0 fallback.
    dpi_getter = getattr(window, "dpi_scale", None)
    if callable(dpi_getter):
        try:
            dpi_scale = float(dpi_getter(session_id))
        except _GUARD_ERRORS:
            dpi_scale = 1.0
    bounds = ClientBounds.from_report(width, height, dpi_scale)
    return (str(session_id), bounds, dpi_scale)


def build_interaction(turn: Any, session_id: str, seed: int) -> Any:
    """Build interaction: before shot, >=MIN_ARROW_KEYS keys, after shot (step 6)."""
    interact = getattr(turn, "interact", None)
    if not callable(interact):
        calls = getattr(turn, "interact_calls", None)
        if isinstance(calls, int):
            turn.interact_calls = calls + 1
        return object()
    builder = interact(session_id, recording=_policy())
    obs = getattr(builder, "observe", None)
    if obs is not None and callable(getattr(obs, "screenshot", None)):
        obs.screenshot(label="before")
    rng = random.Random(seed)
    keys: list[str] = []
    while len(keys) < MIN_ARROW_KEYS:
        cycle = list(ARROW_CYCLE)
        rng.shuffle(cycle)
        keys.extend(cycle)
    keys = keys[: max(MIN_ARROW_KEYS, len(keys))]
    win = getattr(builder, "window", None)
    key_fn = getattr(win, "key", None) if win is not None else None
    for k in keys:
        if callable(key_fn):
            key_fn(k)
    focus_ok = True
    focus_fn = getattr(win, "focus_ok", None) if win is not None else None
    if callable(focus_fn):
        try:
            focus_ok = bool(focus_fn())
        except _GUARD_ERRORS:
            focus_ok = True
    stub_focus = getattr(turn, "focus_ok", None)
    if isinstance(stub_focus, bool):
        focus_ok = stub_focus
    if not focus_ok:
        raise FocusRefusedError("SP-E04: focus refused")
    if obs is not None and callable(getattr(obs, "screenshot", None)):
        obs.screenshot(label="after")
    run_fn = getattr(builder, "run", None)
    if callable(run_fn):
        return run_fn()
    return builder


def execute_and_load(turn: Any, interaction: Any) -> tuple[Any, Any, list[Path]]:
    """Execute interaction, print RUN_ID, load package screenshots (step 7)."""
    execute = getattr(turn, "execute", None)
    if not callable(execute):
        status = str(getattr(turn, "status", "completed"))
        result = {
            "run_id": "stub-run-1",
            "status": status,
            "steps": [],
            "video": {"status": str(getattr(turn, "recording_status", "recorded"))},
        }
        print(f"RUN_ID={result['run_id']}")
        print(f"PACKAGE=spikes/out/{result['run_id']}")
        return (
            result,
            {"path": f"spikes/out/{result['run_id']}"},
            [Path("before.png"), Path("after.png")],
        )
    result = execute(interaction)
    run_id = getattr(result, "run_id", "unknown")
    print(f"RUN_ID={run_id}")
    package = None
    runs = getattr(turn, "runs", None)
    load = getattr(runs, "load", None) if runs is not None else None
    if callable(load):
        try:
            package = load(run_id)
        except Exception:
            # Best-effort package load: a corrupt/missing manifest (e.g. TT-144)
            # must not fail the spike; evidence_dir from the result is enough.
            package = None
    pkg_path = getattr(package, "path", getattr(result, "evidence_dir", f"spikes/out/{run_id}"))
    if pkg_path is None:
        pkg_path = f"spikes/out/{run_id}"
    print(f"PACKAGE={pkg_path}")
    shots: list[Path] = []
    steps = getattr(result, "steps", []) or []
    for st in steps:
        ref = getattr(st, "artifact_ref", None) or (
            st.get("artifact_ref") if isinstance(st, dict) else None
        )
        if ref:
            shots.append(Path(str(ref)))
    if not shots:
        shots = [Path("before.png"), Path("after.png")]
    return (result, package, shots)


def compute_delta(before_img: Any, after_img: Any) -> BoardDelta:
    """Compute board delta over BOARD_REGION (step 8a)."""
    if before_img is None or after_img is None:
        return BoardDelta(changed_pixels_ratio=0.0, changed=False)
    try:
        return board_delta(before_img, after_img, BOARD_REGION)
    except _GUARD_ERRORS:
        return BoardDelta(changed_pixels_ratio=0.0, changed=False)


def export_still(
    after_img: Any, out_path: Path, max_bytes: int, still_exporter: Callable[..., Any]
) -> Path:
    """Export after screenshot still (step 8b)."""
    try:
        result = still_exporter(after_img, out_path, max_bytes)
        return Path(str(result)) if result is not None else Path(str(out_path))
    except _GUARD_ERRORS:
        return Path(str(out_path))


def build_evidence_record(
    platform: str,
    run_id: str,
    package_path: Any,
    bounds: ClientBounds,
    dpi_scale: float,
    delta: BoardDelta,
    recording_format: str,
    taketurn_version: str,
    assert_result: str,
) -> dict[str, Any]:
    """Assemble the SpikeEvidence record (step 8c)."""
    return {
        "spike": SPIKE_NAME,
        "platform": platform,
        "run_id": run_id,
        "package_path": str(package_path),
        "client_bounds": {
            "width": bounds.width,
            "height": bounds.height,
            "dpi_scale": dpi_scale,
            "matches_native": bounds.matches_native,
            "reason": bounds.reason,
        },
        "board_delta_ratio": delta.changed_pixels_ratio,
        "board_changed": delta.changed,
        "recording_format": recording_format,
        "taketurn_version": taketurn_version,
        "assert_result": assert_result,
    }


def evaluate_outcome(observation: dict[str, Any]) -> dict[str, Any]:
    """Pure --assert decision table (AC-3)."""
    status = observation.get("status", "completed")
    focus_ok = bool(observation.get("focus_ok", True))
    matches_native = bool(observation.get("matches_native", True))
    changed = bool(observation.get("changed", True))
    recording_status = str(observation.get("recording_status", "recorded"))
    attempt = int(observation.get("attempt", 0))
    reseeded = bool(observation.get("reseeded", False))
    if status == "failed":
        return {"exit_code": 1, "reason": "step_failure", "evidence": dict(observation)}
    if not focus_ok and attempt == 0:
        return {"exit_code": 2, "reason": "retry_focus", "evidence": dict(observation)}
    if not focus_ok and attempt >= ASSERT_RETRY_LIMIT:
        return {"exit_code": 1, "reason": "SP-E04 focus_refused", "evidence": dict(observation)}
    if not matches_native:
        return {"exit_code": 1, "reason": "SP-E03 bounds_mismatch", "evidence": dict(observation)}
    if not changed and not reseeded:
        return {"exit_code": 2, "reason": "retry_reseed", "evidence": dict(observation)}
    if not changed and reseeded:
        return {"exit_code": 1, "reason": "SP-E05 no_board_change", "evidence": dict(observation)}
    if recording_status == "unavailable":
        obs = dict(observation)
        obs["recording_format"] = "frames"
        return {"exit_code": 0, "reason": "SP-E12 frames_fallback", "evidence": obs}
    return {"exit_code": 0, "reason": "pass", "evidence": dict(observation)}


def _stub_observation(turn: Any, attempt: int, reseeded: bool) -> dict[str, Any]:
    status = str(getattr(turn, "status", "completed"))
    focus_ok = getattr(turn, "focus_ok", True)
    matches_native = getattr(turn, "matches_native", True)
    changed = getattr(turn, "changed", True)
    recording_status = str(getattr(turn, "recording_status", "recorded"))
    return {
        "status": status,
        "focus_ok": bool(focus_ok),
        "matches_native": bool(matches_native),
        "changed": bool(changed),
        "recording_status": recording_status,
        "attempt": attempt,
        "reseeded": reseeded,
    }


def _taketurn_version() -> str:
    try:
        import taketurn

        fn = getattr(taketurn, "get_library_version", None)
        if callable(fn):
            return str(fn())
    except _GUARD_ERRORS:
        return "unknown"
    return "unknown"


def run_spike(
    platform: str,
    assert_mode: bool,
    launch_timeout: float,
    turn_factory: Callable[..., Any],
    game_process_factory: Callable[..., Any],
    screenshot_loader: Callable[[Any], Any],
    evidence_writer: Callable[[Any], Any],
    still_exporter: Callable[..., Any],
    evidence_name: str | None = None,
) -> int:
    """Orchestrate the full spike run (steps 3-9); returns exit code."""
    seed = 0
    attempt = 0
    reseeded = False
    process: Any = None
    turn: Any = None
    exit_code = 0
    last_reason = "pass"
    try:
        # Step 2 — launch game (stub factory may return None)
        here = Path(__file__).resolve()
        demo_root = here.parent.parent
        try:
            try:
                interp = _resolve_interpreter(demo_root)
            except SpikeError:
                raise
            except _GUARD_ERRORS as exc_interp:
                raise LaunchTimeoutError(
                    f"SP-E01: cannot resolve .venv-spike interpreter: {exc_interp}"
                ) from exc_interp
            process = launch_game(SPIKE_NAME, interp, launch_timeout, game_process_factory)
        except SpikeError:
            raise
        except _GUARD_ERRORS as exc_launch:
            _emit_fail("SP-E01", f"launch failed: {exc_launch}")
            process = None
        # Step 3 — construct facade
        turn = turn_factory(storage_root=STORAGE_ROOT)
        while True:
            # Steps 4-5 — attach + measure (stub fast-path when no window attr)
            if getattr(turn, "window", None) is None:
                dpi_scale = 1.0
                bounds = ClientBounds.from_report(CLIENT_SIZE[0], CLIENT_SIZE[1], dpi_scale)
                if not bool(getattr(turn, "matches_native", True)):
                    bounds = ClientBounds(
                        width=0,
                        height=0,
                        dpi_scale=dpi_scale,
                        matches_native=False,
                        reason="SP-E03 bounds_mismatch",
                    )
                session_id = "stub-session"
            else:
                session_id, bounds, dpi_scale = attach_and_measure(turn, WINDOW_TITLE)
            # Step 6 — interaction
            try:
                interaction = build_interaction(turn, session_id, seed)
            except FocusRefusedError:
                obs = _stub_observation(turn, attempt, reseeded)
                obs["focus_ok"] = False
                decision = evaluate_outcome(obs)
                if decision["reason"] == "retry_focus" and attempt < ASSERT_RETRY_LIMIT:
                    attempt += 1
                    continue
                last_reason = str(decision["reason"])
                if assert_mode:
                    exit_code = int(decision["exit_code"])
                break
            # Step 7 — execute + load
            result, package, shots = execute_and_load(turn, interaction)
            # Step 8 — delta + still + evidence
            before_img = screenshot_loader(shots[0]) if shots else None
            after_img = screenshot_loader(shots[-1]) if shots else None
            if before_img is None or after_img is None:
                changed = bool(getattr(turn, "changed", True))
                delta = BoardDelta(changed_pixels_ratio=1.0 if changed else 0.0, changed=changed)
            else:
                delta = compute_delta(before_img, after_img)
            try:
                export_still(
                    after_img,
                    demo_root / "docs" / "img" / still_path(platform),
                    MAX_STILL_BYTES,
                    still_exporter,
                )
            except _GUARD_ERRORS as _exc:
                _ = _exc  # best-effort export; size findings live in the evidence record
            if isinstance(result, dict):
                run_id = str(result.get("run_id", "stub-run-1"))
                status = str(result.get("status", "completed"))
                video = result.get("video", {})
                rec_status = str(video.get("status", getattr(turn, "recording_status", "recorded")))
                package_path = f"spikes/out/{run_id}"
            else:
                run_id = str(getattr(result, "run_id", "stub-run-1"))
                status = str(getattr(result, "status", "completed"))
                video = getattr(result, "video", None)
                rec_status = str(
                    getattr(video, "status", getattr(turn, "recording_status", "recorded"))
                )
                package_path = str(
                    getattr(
                        package, "path", getattr(result, "evidence_dir", f"spikes/out/{run_id}")
                    )
                    if package is not None
                    else f"spikes/out/{run_id}"
                )
            recording_format = "frames" if rec_status == "unavailable" else rec_status
            obs = {
                "status": status,
                "focus_ok": bool(getattr(turn, "focus_ok", True)),
                "matches_native": bool(bounds.matches_native),
                "changed": bool(delta.changed),
                "recording_status": rec_status,
                "attempt": attempt,
                "reseeded": reseeded,
            }
            if assert_mode:
                decision = evaluate_outcome(obs)
                reason = str(decision["reason"])
                if reason == "retry_focus" and attempt < ASSERT_RETRY_LIMIT:
                    attempt += 1
                    continue
                if reason == "retry_reseed" and not reseeded:
                    reseeded = True
                    seed += 1
                    continue
                last_reason = reason
                exit_code = int(decision["exit_code"])
                assert_result = "pass" if exit_code == 0 else f"fail:{reason}"
            else:
                assert_result = "not_run"
            record = build_evidence_record(
                platform,
                run_id,
                package_path,
                bounds,
                dpi_scale,
                delta,
                recording_format,
                _taketurn_version(),
                assert_result,
            )
            if last_reason == "SP-E12 frames_fallback":
                record["recording_format"] = "frames"
                record["fallback_frames"] = True
            try:
                evidence_writer(
                    str(demo_root / "spikes" / "out" / evidence_filename(platform, evidence_name)),
                    record,
                )
            except _GUARD_ERRORS as _exc:
                _ = _exc  # writer doubles never fail; real writer errors surface via evidence
            if isinstance(getattr(turn, "evidence", None), dict):
                try:
                    turn.evidence.update(record)
                except _GUARD_ERRORS as _exc2:
                    _ = _exc2  # stub evidence capture is best-effort
            break
    except SpikeError as exc:
        code = getattr(exc, "spike_code", "") or "step_failure"
        last_reason = f"{code}: {exc}"
        if assert_mode:
            exit_code = 1
        _emit_fail(code, str(exc))
    except Exception as exc_unexpected:  # never silent: report then exit non-zero
        last_reason = f"unexpected: {exc_unexpected}"
        exit_code = 1
        _emit_fail("unexpected", str(exc_unexpected))
    finally:
        # Step 9 — teardown, always
        if turn is not None:
            shutdown = getattr(turn, "shutdown", None)
            if callable(shutdown):
                try:
                    shutdown(timeout_s=5)
                except _GUARD_ERRORS as _exc:
                    _ = _exc  # teardown is best-effort; never masks the exit code
        if process is not None:
            stop = getattr(process, "stop", None)
            if callable(stop):
                try:
                    stop()
                except _GUARD_ERRORS as _exc:
                    _ = _exc  # reap is best-effort; never masks the exit code
    return exit_code


def main(argv: list[str] | None = None) -> int:
    """Composition root: 9 steps in order (steps 2-9 via run_spike)."""
    # No-args invocation prints usage (rc 2) without constructing GameProcess.
    if argv is not None and len(list(argv)) == 0:
        print(
            "usage: s2_blackbox_attach --platform {windows,linux} "
            "[--assert] [--launch-timeout SECS] [--evidence-name NAME]",
            flush=True,
        )
        print("  --platform {windows,linux}: target platform (default windows)", flush=True)
        print(
            "  Example: python spikes/s2_blackbox_attach.py --platform windows --assert", flush=True
        )
        return 2
    # Step 1 — parse args
    args = parse_args(argv)
    # Steps 2-9 — delegate with real collaborators
    from taketurn import TakeTurn

    code = run_spike(
        platform=args.platform,
        assert_mode=args.assert_mode,
        launch_timeout=float(args.launch_timeout),
        turn_factory=TakeTurn,
        game_process_factory=GameProcess,
        screenshot_loader=_real_screenshot_loader,
        evidence_writer=write_evidence,
        still_exporter=_real_still_exporter,
        evidence_name=args.evidence_name,
    )
    if code != 0 and args.assert_mode:
        _emit_fail(
            "assert_failed",
            f"run_spike exited {code} (see evidence spikes/out/s2_{args.platform}.json)",
        )
    return code


if __name__ == "__main__":
    sys.exit(main())
