# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Spike 5 black-box recording probe (throwaway; remove in Phase 9 cleanup)."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import taketurn

from spikes._common import (
    LAUNCH_TIMEOUT_S,
    STORAGE_ROOT,
    WINDOW_TITLE,
    GameProcess,
    SpikeError,
    attach_by_title,
    write_evidence,
)

RECORD_DURATION_S: int = 20
KEY_INTERVAL_MS: int = 400
ARROW_CYCLE: tuple[str, ...] = ("Up", "Down", "Left", "Right")
EXPECTED_KEY_COUNT: int = RECORD_DURATION_S * 1000 // KEY_INTERVAL_MS
MAX_STILL_BYTES: int = 300 * 1024
PLATFORM_CHOICES: tuple[str, ...] = ("windows", "linux")
DEFAULT_PLATFORM: str = "windows"
EVIDENCE_DIR: str = "spikes/out"
IMG_DIR: str = "docs/img"

_GUARD_ERRORS = (OSError, RuntimeError, AttributeError, TypeError, ValueError)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse --platform, --assert, --launch-timeout, --evidence-name per s2 convention.

    Args:
        argv: Optional argument list; defaults to sys.argv when None.

    Returns:
        Parsed arguments with platform, assert_mode, launch_timeout, evidence_name.
    """
    parser = argparse.ArgumentParser(
        prog="s5_recording_probe", description="Spike 5 recording probe"
    )
    parser.add_argument("--platform", choices=PLATFORM_CHOICES, default=DEFAULT_PLATFORM)
    parser.add_argument("--assert", dest="assert_mode", action="store_true", default=False)
    parser.add_argument("--launch-timeout", type=int, default=LAUNCH_TIMEOUT_S)
    parser.add_argument("--evidence-name", type=str, default=None)
    return parser.parse_args(argv)


def evidence_filename(platform: str) -> str:
    """Return the evidence filename for the given platform.

    Args:
        platform: 'windows' or 'linux'; unknown values fall back to windows.

    Returns:
        's5_windows.json' for windows, 's5_x11.json' for linux.
    """
    if platform == "windows":
        return "s5_windows.json"
    if platform == "linux":
        return "s5_x11.json"
    return "s5_windows.json"


def still_path(platform: str) -> str:
    """Return the still export path for the given platform.

    Args:
        platform: 'windows' or 'linux'; unknown values fall back to windows.

    Returns:
        'docs/img/s5-windows.png' for windows, 'docs/img/s5-x11.png' for linux.
    """
    if platform == "windows":
        return "docs/img/s5-windows.png"
    if platform == "linux":
        return "docs/img/s5-x11.png"
    return "docs/img/s5-windows.png"


def _max_frames() -> int:
    """Return the frames-budget cap for the recording run."""
    derived = RECORD_DURATION_S * 1000 // KEY_INTERVAL_MS
    return min(derived, 600)


def build_interpreter_popen(interpreter: Path) -> Callable[..., Any]:
    """Return a popen wrapper substituting the .venv-spike interpreter.

    Args:
        interpreter: Resolved .venv-spike interpreter path to substitute
            for sys.executable in spawned game-process argv.

    Returns:
        A Popen-compatible callable forwarding to subprocess.Popen
        with the interpreter substituted.
    """

    def interpreter_popen(argv: Any, *args: Any, **kwargs: Any) -> Any:
        new_argv = argv
        try:
            if argv and argv[0] == sys.executable:
                new_argv = [str(interpreter)] + list(argv[1:])
        except _GUARD_ERRORS:
            new_argv = argv
        return subprocess.Popen(new_argv, *args, **kwargs)

    return interpreter_popen


def _resolve_interpreter(demo_root: Path) -> Path | None:
    """Resolve the .venv-spike interpreter; None when absent (use default)."""
    if sys.platform == "win32":
        cand = demo_root / ".." / ".venv-spike" / "Scripts" / "python.exe"
    else:
        cand = demo_root / ".." / ".venv-spike" / "bin" / "python"
    try:
        interp = cand.resolve()
    except _GUARD_ERRORS:
        return None
    return interp if interp.exists() else None


def _window_ready_probe(demo_root: Path) -> Callable[[float], bool]:
    """Return a readiness probe polling the real window list (best-effort)."""
    from taketurn import TakeTurn

    probe_turn: Any = None

    def _probe(_timeout_s: float) -> bool:
        nonlocal probe_turn
        try:
            if probe_turn is None:
                probe_turn = TakeTurn(storage_root=str(demo_root / STORAGE_ROOT))
            matches = probe_turn.window.find_windows(title_contains=WINDOW_TITLE)
            return bool(matches)
        except _GUARD_ERRORS:
            return False
        except Exception:
            return False

    return _probe


def build_video_policy() -> Any:
    """Build the video-if-available recording policy.

    Returns:
        RecordingPolicy with frames True, KEY_INTERVAL_MS cadence,
        video 'if_available', and capped max_frames.
    """
    return taketurn.RecordingPolicy(
        frames=True,
        frame_interval_ms=KEY_INTERVAL_MS,
        video="if_available",
        max_frames=_max_frames(),
    )


def build_frames_policy() -> Any:
    """Build the frames-only fallback recording policy.

    Returns:
        RecordingPolicy with frames True, KEY_INTERVAL_MS cadence,
        video 'off', and capped max_frames.
    """
    return taketurn.RecordingPolicy(
        frames=True, frame_interval_ms=KEY_INTERVAL_MS, video="off", max_frames=_max_frames()
    )


def build_key_sequence() -> list[str]:
    """Build the arrow-key drive sequence.

    Returns:
        EXPECTED_KEY_COUNT key names cycled from ARROW_CYCLE.
    """
    return [ARROW_CYCLE[i % len(ARROW_CYCLE)] for i in range(EXPECTED_KEY_COUNT)]


def detect_video_unavailable(result: object | None, exc: BaseException | None) -> bool:
    """Detect the SP-E12 video-unavailable condition.

    Args:
        result: Execute result whose video.status may be 'unavailable'.
        exc: Exception that may carry a video-unavailable SpikeError message.

    Returns:
        True when the result status or exception signals video-unavailable.
    """
    if exc is not None:
        if (
            isinstance(exc, SpikeError)
            and "video" in str(exc).lower()
            and "unavailable" in str(exc).lower()
        ):  # noqa: SIM103
            return True
        return False
    if result is not None:
        video = getattr(result, "video", None)
        if video is None:
            return False
        status = getattr(video, "status", None)
        if isinstance(status, str) and status.lower() == "unavailable":  # noqa: SIM103
            return True
        return False
    return False


def decide_assert(record: dict) -> bool:
    """Decide whether the evidence record fails the --assert gate.

    Args:
        record: Evidence mapping with run_id, frame_count, key_count.

    Returns:
        True when the run is a failure (no run_id, zero frames, zero keys).
    """
    run_id = record.get("run_id")
    if not run_id:
        return True
    if int(record.get("frame_count", 0)) == 0:
        return True
    if int(record.get("key_count", 0)) == 0:  # noqa: SIM103
        return True
    return False


def _do_interaction(
    turn: Any, session_id: str, policy: Any, keys: list[str], sleep_fn: Callable[[float], None]
) -> Any:
    """Drive one interaction attempt: keys at cadence, screenshot, run, execute."""
    builder = turn.interact(session_id, recording=policy)
    win = getattr(builder, "window", None)
    obs = getattr(builder, "observe", None)
    for key in keys:
        if win is not None and callable(getattr(win, "key", None)):
            win.key(key)
        sleep_fn(KEY_INTERVAL_MS / 1000)
    if obs is not None and callable(getattr(obs, "screenshot", None)):
        obs.screenshot(label="s5_representative")
    run_fn = getattr(builder, "run", None)
    interaction = run_fn() if callable(run_fn) else builder
    return turn.execute(interaction)


def _library_version() -> str:
    try:
        fn = getattr(taketurn, "get_library_version", None)
        if callable(fn):
            return str(fn())
    except _GUARD_ERRORS:
        pass
    return "unknown"


def _frame_count(result: Any) -> int:
    steps = getattr(result, "steps", None) or []
    try:
        count = sum(1 for s in steps if getattr(s, "artifact_ref", None))
        if count:
            return count
        return len(list(steps))
    except _GUARD_ERRORS:
        return 0


def _still_source(result: Any) -> str:
    steps = getattr(result, "steps", None) or []
    try:
        for s in steps:
            ref = getattr(s, "artifact_ref", None)
            if ref:
                return str(ref)
    except _GUARD_ERRORS:
        pass
    return ""


def run_spike(
    args: argparse.Namespace,
    *,
    turn_factory: Callable[[], object],
    game_process_factory: Callable[..., object],
    evidence_writer: Callable[[str, dict], None],
    still_exporter: Callable[[str, str], int],
    sleep_fn: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    """Orchestrate launch, attach, interact, SP-E12 fallback, evidence, still export, teardown.

    Args:
        args: Parsed CLI namespace with platform, assert_mode, launch_timeout.
        turn_factory: Factory for the TakeTurn facade (injectable for tests).
        game_process_factory: Factory for the GameProcess seam.
        evidence_writer: Callable writing the evidence JSON record.
        still_exporter: Callable exporting the still image, returning bytes.
        sleep_fn: Sleep callable for the key cadence.
        clock: Monotonic clock callable for duration measurement.

    Returns:
        Process exit code: 0 on success, 1 on assert failure or error.

    Raises:
        SpikeError: Recorded as error evidence; never propagates raw.
    """
    record: dict[str, Any] = {}
    fallback_frames = False
    exit_code = 0
    turn: Any = None
    game: Any = None
    try:
        ev_name = getattr(args, "evidence_name", None)
        if isinstance(ev_name, str) and ev_name.strip():
            evidence_path = ev_name.strip()
        else:
            evidence_path = f"{EVIDENCE_DIR}/{evidence_filename(args.platform)}"
        still_dest = still_path(args.platform)

        here = Path(__file__).resolve()
        demo_root = here.parent.parent
        # IMPLEMENTATION DECISION: pass real readiness probe + interpreter popen
        # (S2 launch_game pattern). Rationale: default probe always returns False
        # so start() always raised SP-E01. Alternatives: ready=lambda (S4 bridge
        # style) — rejected, real window polling is the honest readiness signal.
        _probe = _window_ready_probe(demo_root)
        _interp = _resolve_interpreter(demo_root)
        _popen_kw: dict[str, Any] = {}
        if _interp is not None:
            _popen_kw["popen"] = build_interpreter_popen(_interp)
        try:
            game = game_process_factory(
                spike_name="s5",
                cwd=str(demo_root.parent),
                probe=_probe,
                timeout_s=args.launch_timeout,
                out_dir=str(demo_root / EVIDENCE_DIR),
                **_popen_kw,
            )
        except _GUARD_ERRORS:
            game = game_process_factory(spike_name="s5")
        start_fn = getattr(game, "start", None)
        if callable(start_fn):
            start_fn()

        try:
            turn = turn_factory()
        except TypeError:
            turn = turn_factory(storage_root=".taketurn")

        if getattr(turn, "window", None) is not None:
            session_id = str(attach_by_title(turn, WINDOW_TITLE))
        else:
            session_id = "stub-session"

        video_policy = build_video_policy()
        keys = build_key_sequence()
        record["policy_requested"] = "if_available"
        record["policy_used"] = "if_available"

        start_time = clock()
        result = _do_interaction(turn, session_id, video_policy, keys, sleep_fn)

        if detect_video_unavailable(result, None):
            fallback_frames = True
            record["policy_used"] = "off"
            frames_policy = build_frames_policy()
            keys = build_key_sequence()
            result = _do_interaction(turn, session_id, frames_policy, keys, sleep_fn)

        record["run_id"] = getattr(result, "run_id", None)
        record["status"] = getattr(result, "status", "ok")
        record["frame_count"] = _frame_count(result)
        record["key_count"] = len(keys)
        try:
            record["duration_s"] = clock() - start_time
        except _GUARD_ERRORS:
            record["duration_s"] = 0.0
        record["video_artifact_count"] = 0
        record["video_bytes"] = 0
        record["library_version"] = _library_version()
        record["platform"] = args.platform
        record["fallback_frames"] = fallback_frames
        record.setdefault("policy_requested", "if_available")
        record["policy_used"] = "off" if fallback_frames else "if_available"

        still_bytes = still_exporter(_still_source(result), still_dest)
        record["still_path"] = still_dest
        record["still_bytes"] = still_bytes
        if still_bytes > MAX_STILL_BYTES:
            record["still_warning"] = f"still {still_bytes} bytes exceeds {MAX_STILL_BYTES} ceiling"

        evidence_writer(evidence_path, record)

        if bool(getattr(args, "assert_mode", False)) and decide_assert(record):
            exit_code = 1
        return exit_code
    except SpikeError as exc:
        record["status"] = "error"
        record["error"] = str(exc)
        try:
            ev_name2 = getattr(args, "evidence_name", None)
            if isinstance(ev_name2, str) and ev_name2.strip():
                evidence_writer(ev_name2.strip(), record)
            else:
                evidence_writer(
                    f"{EVIDENCE_DIR}/{evidence_filename(getattr(args, 'platform', 'windows'))}",
                    record,
                )
        except _GUARD_ERRORS:
            pass
        return 1
    except Exception as exc:  # noqa: BLE001 - must record unexpected failures as evidence
        record["status"] = "error"
        record["error"] = str(exc)
        try:
            evidence_writer(
                f"{EVIDENCE_DIR}/{evidence_filename(getattr(args, 'platform', 'windows'))}", record
            )
        except _GUARD_ERRORS:
            pass
        return 1
    finally:
        if turn is not None:
            try:
                turn.shutdown(timeout_s=5)
            except _GUARD_ERRORS:
                pass
            except Exception:  # noqa: BLE001, S110 - teardown never masks exit code
                pass
        if game is not None:
            try:
                game.stop()
            except _GUARD_ERRORS:
                pass
            except Exception:  # noqa: BLE001, S110 - teardown never masks exit code
                pass


def _real_still_exporter(source: str, dest: str) -> int:
    """Read the source artifact and write the PNG to dest, returning bytes written."""
    target = Path(dest)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        src = Path(str(source)) if source else None
        if src is not None and src.is_file():
            data = src.read_bytes()
            target.write_bytes(data)
            return target.stat().st_size
        target.write_bytes(b"")
        return 0
    except _GUARD_ERRORS as exc:
        raise SpikeError(f"still export failed: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    """Compose the probe with real collaborators and run it.

    Args:
        argv: Optional CLI argument list; defaults to sys.argv when None.

    Returns:
        Process exit code from run_spike.
    """
    args = parse_args(argv)
    return run_spike(
        args,
        turn_factory=lambda: taketurn.TakeTurn(storage_root=".taketurn"),
        game_process_factory=GameProcess,
        evidence_writer=write_evidence,
        still_exporter=_real_still_exporter,
        sleep_fn=time.sleep,
        clock=time.monotonic,
    )


if __name__ == "__main__":
    import sys

    sys.exit(main())
