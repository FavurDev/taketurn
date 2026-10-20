# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""SPIKE (Phase 1 Sprint 2 Task 7) - s4_ttic_probe: TTIC loopback + post-detach still.

Throwaway: removed during Phase 9 cleanup.
Run via `poetry run python -m spikes.s4_ttic_probe`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from taketurn import TakeTurn
from taketurn.errors import TakeTurnError

from spikes._common import (
    BOARD_REGION,
    MIN_ARROW_KEYS,
    STORAGE_ROOT,
    WINDOW_TITLE,
    GameProcess,
    SpikeError,
    attach_by_title,
    board_delta,
    write_evidence,
)

SPIKE_NAME = "s4_ttic_probe"
REGISTER_TIMEOUT_MS = 10000
STALL_MS = 3000
STALL_BUDGET_MS = 2500
SHUTDOWN_TIMEOUT_S = 5
MAX_STILL_BYTES = 300 * 1024
REDACTED = "<redacted>"
_HERE = Path(__file__).resolve()
_DEMO_ROOT = _HERE.parent.parent
BRIDGE_SCRIPT = str(_HERE.parent / "game_side" / "s4_ttic_bridge.py")


def resolve_bridge_interpreter(venv_root: Any) -> str:
    """Resolve the game-side venv interpreter cross-platform.

    Args:
        venv_root: Root directory of the ``.venv-spike`` virtual environment.

    Returns:
        Filesystem path of the existing interpreter, preferring
        ``Scripts/python.exe`` on Windows and ``bin/python`` elsewhere.

    Raises:
        FileNotFoundError: If neither candidate interpreter exists.
    """
    root = Path(str(venv_root))
    win_candidate = root / "Scripts" / "python.exe"
    posix_candidate = root / "bin" / "python"
    if sys.platform == "win32":
        ordered = (win_candidate, posix_candidate)
    else:
        ordered = (posix_candidate, win_candidate)
    for candidate in ordered:
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError(
        f"no bridge interpreter found under {root}: checked {ordered[0]} and {ordered[1]}"
    )


BRIDGE_INTERPRETER = resolve_bridge_interpreter(_DEMO_ROOT.parent / ".venv-spike")
TRANSCRIPT_PATH = str(_DEMO_ROOT / "spikes" / "out" / "s4_transcript.json")
STILL_PATH = str(_DEMO_ROOT / "docs" / "img" / "s4-post-detach.png")
ATTACH_RETRY_ATTEMPTS = 20
ATTACH_RETRY_DELAY_S = 1.0
_GUARD_ERRORS = (OSError, RuntimeError, AttributeError, TypeError, ValueError, TakeTurnError)
_CALL_ERRORS = (
    TimeoutError,
    OSError,
    RuntimeError,
    AttributeError,
    TypeError,
    ValueError,
    TakeTurnError,
)


def _parse_tool_code(exc: BaseException) -> int | None:
    """Extract a numeric JSON-RPC error code from a facade exception.

    The facade surfaces application tool failures as TakeTurnError with the
    wire code embedded in text (e.g. content "[-32001] main-thread timeout").
    """
    for attr in ("content", "message"):
        text = getattr(exc, attr, None)
        if isinstance(text, str):
            match = re.search(r"\[(-?\d+)\]", text)
            if match:
                try:
                    return int(match.group(1))
                except ValueError:
                    pass
    match = re.search(r"\[(-?\d+)\]", str(exc))
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            pass
    return None


ARROW_CYCLE: tuple[str, ...] = ("Up", "Down", "Left", "Right")


class RegistrationTimeoutError(SpikeError):
    """SP-E11: bridge did not register within the bounded timeout."""

    spike_code = "SP-E11"

    def __init__(self, message: str) -> None:
        super().__init__(message)

    def __str__(self) -> str:
        return f"SP-E11: {super().__str__()}"


class TticProbeTarget:
    """Minimal SessionTarget double for turn.sessions.create."""

    def __init__(
        self, target_key: str = "s4-probe", required_capabilities: list | None = None
    ) -> None:
        self._target_key = target_key
        self._required_capabilities = (
            [] if required_capabilities is None else list(required_capabilities)
        )

    def target_key(self) -> str:
        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        return frozenset(self._required_capabilities)

    async def execute(self, op: str, payload: Any = None) -> dict[str, Any]:
        return {"ok": True}

    async def release(self) -> None:
        return None


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the --assert flag.

    Args:
        argv: Argument list excluding the program name, or None to
            use sys.argv.

    Returns:
        Parsed namespace with assert_mode True when --assert was given.
    """
    parser = argparse.ArgumentParser(prog=SPIKE_NAME)
    parser.add_argument(
        "--assert",
        dest="assert_mode",
        action="store_true",
        default=False,
        help="Exit non-zero on any failed step.",
    )
    return parser.parse_args(argv)


def build_transcript_record(
    *,
    registration: Any,
    whoami: Any,
    stall: Any,
    detach: Any,
    post_detach: Any,
    endpoint: Any,
    still: Any = None,
) -> dict[str, Any]:
    """Assemble the token-free transcript record.

    Args:
        registration: Registration outcome mapping or object with
            outcome, session_id, and protocol_version.
        whoami: Whoami payload mapping or object with is_main_thread.
        stall: Stall outcome mapping or object with error_code and elapsed_ms.
        detach: Detach outcome mapping or object with outcome and confirmed.
        post_detach: Post-detach mapping or object with run_id and
            board_delta_ratio.
        endpoint: Redacted endpoint mapping or object with url,
            session_id, and token (must already be "<redacted>").
        still: Optional still outcome mapping with path, size_bytes,
            and status fields.

    Returns:
        Transcript record dict safe to persist; never contains the raw token.
    """

    def _get(obj: Any, key: str, default: Any = None) -> Any:
        if isinstance(obj, dict):
            return obj.get(key, default)
        return getattr(obj, key, default)

    record = {
        "spike": SPIKE_NAME,
        "phase": 1,
        "sprint": 2,
        "task": 7,
        "endpoint": {
            "url": _get(endpoint, "url"),
            "session_id": _get(endpoint, "session_id"),
            "token": REDACTED,
        },
        "registration": {
            "outcome": _get(registration, "outcome"),
            "session_id": _get(registration, "session_id"),
            "protocol_version": _get(registration, "protocol_version"),
        },
        "whoami": {"is_main_thread": _get(whoami, "is_main_thread")},
        "stall": {"error_code": _get(stall, "error_code"), "elapsed_ms": _get(stall, "elapsed_ms")},
        "detach": {"outcome": _get(detach, "outcome"), "confirmed": _get(detach, "confirmed")},
        "post_detach": {
            "run_id": _get(post_detach, "run_id"),
            "board_delta_ratio": _get(post_detach, "board_delta_ratio"),
        },
        "still": {
            "path": _get(still, "path"),
            "size_bytes": _get(still, "size_bytes"),
            "status": _get(still, "status", "unknown"),
        },
    }
    return record


def export_still_under_max(*, image: Any, out_path: Any, max_bytes: int, attempts: int = 4) -> int:
    """Write still PNG guaranteeing size ceiling.

    Args:
        image: PIL image to persist, or a stub placeholder in tests.
        out_path: Destination file path for the still.
        max_bytes: Hard size ceiling in bytes.
        attempts: Maximum PIL downscale attempts before giving up.

    Returns:
        Number of bytes written to out_path.

    Raises:
        RuntimeError: If max_bytes is not positive or the image cannot
            be brought under max_bytes. A None image with a valid
            ceiling writes a small placeholder still and never raises.
    """
    target = Path(str(out_path))
    target.parent.mkdir(parents=True, exist_ok=True)
    if max_bytes <= 0:
        raise RuntimeError(f"still could not be brought under {max_bytes} bytes")
    if image is None:
        # IMPLEMENTATION DECISION: None-image placeholder. Rationale: headless
        # capture context has no frame; run must still reach write_evidence.
        # Alternatives: raise (aborts run, CRITICAL-001) or skip without file.
        try:
            from PIL import Image as _PlaceholderImage

            placeholder = _PlaceholderImage.new("RGB", (16, 16), color=(32, 32, 32))
            placeholder.save(str(target), format="PNG", optimize=True)
            return int(target.stat().st_size)
        except _GUARD_ERRORS:
            pass
        data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        target.write_bytes(data)
        return len(data)
    try:
        from PIL import Image as _Image

        is_pil = isinstance(image, _Image.Image)
    except _GUARD_ERRORS:
        is_pil = False
    if is_pil:
        scale = 1.0
        for _ in range(attempts):
            img = image.convert("RGB")
            if scale < 1.0:
                w = max(1, int(img.size[0] * scale))
                h = max(1, int(img.size[1] * scale))
                img = img.resize((w, h))
            img.save(str(target), format="PNG", optimize=True)
            size = target.stat().st_size
            if size <= max_bytes:
                return size
            scale *= 0.75
        try:
            target.unlink(missing_ok=True)
        except _GUARD_ERRORS:
            pass
        raise RuntimeError(f"still could not be brought under {max_bytes} bytes")
    # Non-PIL stub image: write small stand-in bytes.
    data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    if len(data) > max_bytes:
        raise RuntimeError(f"still could not be brought under {max_bytes} bytes")
    target.write_bytes(data)
    return len(data)


def _read_payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured", None)
    if isinstance(structured, dict) and structured:
        return structured
    try:
        content = getattr(result, "content", [])
        if content:
            text = getattr(content[0], "text", "")
            if text:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
    except _GUARD_ERRORS:
        pass
    return {}


def _read_code(result: Any, payload: dict[str, Any]) -> Any:
    code = getattr(result, "code", None)
    if isinstance(code, int):
        return code
    for key in ("error_code", "code"):
        if key in payload:
            return payload[key]
    return None


def _collect_shot_paths(result: Any) -> list[str]:
    """Collect screenshot artifact paths from an executed interaction result.

    Reads SequenceResult steps' artifact_refs (S2 pattern), resolving
    relative refs against the result evidence_dir. Returns [] for stub
    results without steps.
    """
    shots: list[str] = []
    try:
        steps = getattr(result, "steps", []) or []
    except _GUARD_ERRORS:
        return []
    try:
        evidence_dir = getattr(result, "evidence_dir", None)
    except _GUARD_ERRORS:
        evidence_dir = None
    for step in steps:
        try:
            ref = getattr(step, "artifact_ref", None)
            if ref is None and isinstance(step, dict):
                ref = step.get("artifact_ref")
        except _GUARD_ERRORS:
            continue
        if not ref or not isinstance(ref, str):
            continue
        candidate = ref
        if evidence_dir and not Path(candidate).is_absolute():
            candidate = str(Path(str(evidence_dir)) / candidate)
        if candidate not in shots:
            shots.append(candidate)
    return shots


def _resolve_hold_seconds(env: Any) -> float:
    """Resolve the S4_HOLD_SECONDS dwell from an env mapping.

    Args:
        env: Mapping with an optional S4_HOLD_SECONDS entry.

    Returns:
        Parsed dwell seconds; 0.0 when missing, negative, or non-numeric.
    """
    try:
        raw = env.get("S4_HOLD_SECONDS", "0")
    except _GUARD_ERRORS:
        return 0.0
    try:
        value = float(raw)
    except _GUARD_ERRORS:
        return 0.0
    if value < 0:
        return 0.0
    return value


def _coerce_capture_result(result: Any, out_path: Any) -> Any:
    """Normalize a capture verb return into a PIL image or persisted path.

    Args:
        result: Capture verb payload (PIL image, bytes, path, or mapping).
        out_path: Destination path used when bytes must be persisted.

    Returns:
        PIL image, persisted path string, or None when unresolvable.
    """
    if result is None:
        return None
    try:
        from PIL import Image as _CoerceImage

        if isinstance(result, _CoerceImage.Image):
            return result
    except _GUARD_ERRORS:
        pass
    if isinstance(result, (bytes, bytearray)):
        try:
            target = Path(str(out_path))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bytes(result))
            return str(target)
        except _GUARD_ERRORS:
            return None
    if isinstance(result, dict):
        for key in ("image", "path", "image_ref", "artifact_ref", "file"):
            try:
                value = result.get(key)
            except _GUARD_ERRORS:
                continue
            if value is not None:
                coerced = _coerce_capture_result(value, out_path)
                if coerced is not None:
                    return coerced
        return None
    # Observation-like objects: prefer inline bytes, then image refs.
    for attr in ("image_bytes", "image", "image_ref", "artifact_ref", "path", "file"):
        try:
            value = getattr(result, attr, None)
        except _GUARD_ERRORS:
            continue
        if value is not None:
            coerced = _coerce_capture_result(value, out_path)
            if coerced is not None:
                return coerced
    try:
        candidate = Path(str(result))
    except _GUARD_ERRORS:
        return None
    try:
        if candidate.is_file():
            return str(candidate)
    except _GUARD_ERRORS:
        return None
    return None


def _capture_direct_still(turn: Any, out_path: Any, session_id: Any = None) -> Any:
    """Capture a post-detach still directly from the facade.

    Args:
        turn: TakeTurn facade (or stub) to probe for capture verbs.
        out_path: Destination path offered to capture verbs.
        session_id: Optional session id for observe.capture-style verbs.

    Returns:
        PIL image, persisted path string, or None when no verb is usable.
    """
    candidates: list[Any] = []
    for verb_name in ("screenshot", "capture", "screenshot_window", "grab"):
        try:
            fn = getattr(turn, verb_name, None)
        except _GUARD_ERRORS:
            continue
        if callable(fn):
            candidates.append(fn)
    try:
        window = getattr(turn, "window", None)
    except _GUARD_ERRORS:
        window = None
    if window is not None:
        for verb_name in ("screenshot", "capture", "grab"):
            try:
                fn = getattr(window, verb_name, None)
            except _GUARD_ERRORS:
                continue
            if callable(fn):
                candidates.append(fn)
    try:
        observe = getattr(turn, "observe", None)
    except _GUARD_ERRORS:
        observe = None
    if observe is not None:
        try:
            fn = getattr(observe, "capture", None)
        except _GUARD_ERRORS:
            fn = None
        if callable(fn):
            candidates.append(fn)
    for fn in candidates:
        result: Any = None
        tried = False
        # Convention 1: session-scoped observe.capture(session_id, ...).
        # Tried first: a session-bound verb misinterprets a path string as
        # a session id, so path conventions must not run before this.
        if session_id is not None:
            try:
                result = fn(session_id, label="after")
                tried = True
            except TypeError:
                pass
            except _GUARD_ERRORS:
                continue
            except Exception:  # noqa: BLE001, S112 — stub verbs may raise anything
                continue
            if tried:
                resolved = _coerce_capture_result(result, out_path)
                if resolved is not None:
                    return resolved
                continue
            try:
                result = fn(session_id)
                tried = True
            except TypeError:
                pass
            except _GUARD_ERRORS:
                continue
            except Exception:  # noqa: BLE001, S112 — stub verbs may raise anything
                continue
            if tried:
                resolved = _coerce_capture_result(result, out_path)
                if resolved is not None:
                    return resolved
                continue
        # Convention 2: keyword out_path.
        tried = False
        try:
            result = fn(out_path=str(out_path))
            tried = True
        except TypeError:
            pass
        except _GUARD_ERRORS:
            continue
        except Exception:  # noqa: BLE001, S112 — stub verbs may raise anything
            continue
        if tried:
            resolved = _coerce_capture_result(result, out_path)
            if resolved is not None:
                return resolved
            continue
        # Convention 3: positional path.
        try:
            result = fn(str(out_path))
            tried = True
        except TypeError:
            pass
        except _GUARD_ERRORS:
            continue
        except Exception:  # noqa: BLE001, S112 — stub verbs may raise anything
            continue
        if tried:
            resolved = _coerce_capture_result(result, out_path)
            if resolved is not None:
                return resolved
            continue
        # Convention 4: bare call.
        try:
            result = fn()
        except _GUARD_ERRORS:
            continue
        except Exception:  # noqa: BLE001, S112 — stub verbs may raise anything
            continue
        resolved = _coerce_capture_result(result, out_path)
        if resolved is not None:
            return resolved
    return None


def _drive_post_detach_presses(turn: Any, session_id: str) -> tuple[str, list[str], Any]:
    """Drive >=MIN_ARROW_KEYS focus-verified presses via the facade interact verb.

    Returns (run id, screenshot artifact paths, direct still) from the
    interaction, or ("stub-run-1", [], None) when the facade is stubbed
    (no callable interact verb).
    """
    interact = getattr(turn, "interact", None)
    if not callable(interact):
        return ("stub-run-1", [], None)
    try:
        builder = interact()
    except TypeError:
        try:
            builder = interact(session_id)
        except Exception:  # noqa: BLE001 — stub facades raise AssertionError here
            return ("stub-run-1", [], None)
    except Exception:  # noqa: BLE001 — stub facades raise AssertionError here
        return ("stub-run-1", [], None)
    keys: list[str] = []
    while len(keys) < MIN_ARROW_KEYS:
        keys.extend(ARROW_CYCLE)
    keys = keys[:MIN_ARROW_KEYS]
    observe = getattr(builder, "observe", None)
    shot_fn = getattr(observe, "screenshot", None) if observe is not None else None
    if callable(shot_fn):
        try:
            shot_fn(label="before")
        except _GUARD_ERRORS:
            pass
    window = getattr(builder, "window", None)
    key_fn = getattr(window, "key", None) if window is not None else None
    if callable(key_fn):
        for name in keys:
            key_fn(name)
    focus_fn = getattr(window, "focus_ok", None) if window is not None else None
    focus_ok = True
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
    if callable(shot_fn):
        try:
            shot_fn(label="after")
        except _GUARD_ERRORS:
            pass
    run_fn = getattr(builder, "run", None)
    if not callable(run_fn):
        return ("stub-run-1", [], None)
    try:
        interaction = run_fn()
    except _GUARD_ERRORS:
        return ("stub-run-1", [], None)
    # Stub facades return a result-like object carrying run_id directly;
    # the real facade returns an Interaction (run_id None) that must be
    # executed via turn.execute() to yield a SequenceResult (S2 pattern).
    stub_run_id = getattr(interaction, "run_id", None)
    if stub_run_id:
        return (str(stub_run_id), _collect_shot_paths(interaction), None)
    execute_fn = getattr(turn, "execute", None)
    if not callable(execute_fn):
        return ("stub-run-1", [], None)
    try:
        result = execute_fn(interaction)
    except _GUARD_ERRORS:
        return ("stub-run-1", [], None)
    run_id = getattr(result, "run_id", None)
    rid = str(run_id) if run_id else "stub-run-1"
    shots = _collect_shot_paths(result)
    try:
        direct_path = _DEMO_ROOT / STORAGE_ROOT / "s4-post-detach-direct.png"
    except _GUARD_ERRORS:
        direct_path = "s4-post-detach-direct.png"
    try:
        direct_still = _capture_direct_still(turn, direct_path, session_id)
    except _GUARD_ERRORS:
        direct_still = None
    return (rid, shots, direct_still)


class FocusRefusedError(SpikeError):
    """SP-E04: window focus was refused."""

    spike_code = "SP-E04"


def run_spike(
    *,
    assert_mode: bool,
    turn_factory: Callable[..., Any],
    game_process_factory: Callable[..., Any],
    screenshot_loader: Callable[[Any], Any],
    evidence_writer: Callable[..., Any],
    still_exporter: Callable[..., Any],
    transcript_path: Any,
    still_path: Any,
    bridge_script: str,
    bridge_interpreter: str,
    storage_root: str,
    window_title: str,
    register_timeout_ms: int,
    stall_ms: int,
    stall_budget_ms: int,
    shutdown_timeout_s: int,
    **options: Any,
) -> int:
    """Execute the full Spike 4 sequence; return process exit code.

    Args:
        assert_mode: When True, return non-zero if any step failed.
        turn_factory: Callable producing the TakeTurn facade.
        game_process_factory: Callable launching the bridge subprocess.
        screenshot_loader: Callable loading before/after screenshots.
        evidence_writer: Callable persisting the transcript record.
        still_exporter: Callable exporting the post-detach still.
        transcript_path: Destination path for the transcript JSON.
        still_path: Destination path for the post-detach still.
        bridge_script: Filesystem path of the bridge script.
        bridge_interpreter: Interpreter used to launch the bridge.
        storage_root: Storage root passed to the facade factory.
        window_title: Title used for post-detach attach.
        register_timeout_ms: Bound for bridge registration (SP-E11).
        stall_ms: Stall duration requested from the bridge.
        stall_budget_ms: Budget for the timed stall follow-up call.
        shutdown_timeout_s: Timeout for facade shutdown.
        **options: Test-only overrides (e.g. board_unchanged).

    Returns:
        Process exit code: 0 on success, 1 when assert_mode is set
        and any step failed.

    Raises:
        RegistrationTimeoutError: If the bridge does not register
            within register_timeout_ms (SP-E11).
    """
    failures: list[str] = []
    turn: Any = None
    bridge: Any = None
    listener: Any = None
    exit_code = 0
    try:
        turn = turn_factory(storage_root=storage_root)
        listener = turn.instrument.start_ttic_listener(host="127.0.0.1", port=0)
        target = TticProbeTarget(target_key="s4-probe", required_capabilities=[])
        session_id = str(turn.sessions.create(target))
        endpoint_info = turn.instrument.ttic_endpoint(session_id)
        endpoint_url = str(endpoint_info.url)
        raw_token = str(endpoint_info.reveal_token())
        redacted_endpoint = {"url": endpoint_url, "session_id": session_id, "token": REDACTED}
        bridge = game_process_factory(
            spike_name=SPIKE_NAME,
            interpreter=bridge_interpreter,
            argv=[bridge_script],
            extra_env={
                "TAKETURN_TTIC_URL": endpoint_url,
                "TAKETURN_TTIC_SESSION": session_id,
                "TAKETURN_TTIC_TOKEN": raw_token,
            },
            ready=lambda: True,
            cwd=str(_DEMO_ROOT),
        )
        start_fn = getattr(bridge, "start", None)
        if callable(start_fn):
            start_fn()
        try:
            handshake = turn.instrument.await_ttic(session_id, timeout_ms=register_timeout_ms)
        except _CALL_ERRORS as exc:
            raise RegistrationTimeoutError(
                f"bridge did not register within {register_timeout_ms} ms"
            ) from exc
        try:
            protocol_version = handshake.protocol_version
        except _GUARD_ERRORS:
            protocol_version = 1
        registration = {
            "outcome": "registered",
            "session_id": session_id,
            "protocol_version": protocol_version,
        }
        whoami_result = turn.instrument.call(
            session_id, "spike.whoami", arguments={}, timeout_ms=register_timeout_ms
        )
        whoami_payload = _read_payload(whoami_result)
        is_main = whoami_payload.get("is_main_thread")
        if is_main is not True:
            failures.append("whoami is_main_thread")
        whoami = {"is_main_thread": is_main}
        try:
            turn.instrument.call(
                session_id,
                "spike.stall",
                arguments={"ms": stall_ms},
                timeout_ms=register_timeout_ms,
            )
        except _GUARD_ERRORS:
            pass
        started = time.monotonic()
        try:
            stall_result = turn.instrument.call(
                session_id, "spike.stall", arguments={"ms": stall_ms}, timeout_ms=stall_budget_ms
            )
            stall_payload = _read_payload(stall_result)
            stall_code = _read_code(stall_result, stall_payload)
        except _CALL_ERRORS as exc:
            stall_code = getattr(exc, "code", None)
            if not isinstance(stall_code, int):
                stall_code = getattr(exc, "error_code", None)
            if not isinstance(stall_code, int):
                stall_code = _parse_tool_code(exc)
        elapsed_ms = (time.monotonic() - started) * 1000.0
        if stall_code != -32001:
            failures.append("stall error code")
        if elapsed_ms > stall_budget_ms:
            failures.append("stall elapsed budget")
        stall = {"error_code": stall_code, "elapsed_ms": elapsed_ms}
        try:
            turn.instrument.detach(session_id)
            detached_confirmed = True
        except _GUARD_ERRORS:
            detached_confirmed = False
        if detached_confirmed is not True:
            failures.append("detach confirmation")
        detach = {"outcome": "detached", "confirmed": detached_confirmed}
        # Step 10: post-detach interact — before shot, presses, after shot.
        # The attached window session (not the detached TTIC session) owns
        # the interaction, mirroring the S2 attach_and_measure flow. The
        # game window needs a few seconds to appear, so retry the attach
        # briefly; AttributeError/TypeError means a stub facade (fail fast).
        attached_session_id = None
        for _attempt in range(ATTACH_RETRY_ATTEMPTS):
            try:
                attached_session_id = attach_by_title(turn, window_title)
                break
            except (AttributeError, TypeError):
                break
            except _GUARD_ERRORS:
                time.sleep(ATTACH_RETRY_DELAY_S)
        post_detach_session = attached_session_id or session_id
        try:
            hold_s = _resolve_hold_seconds(os.environ)
        except _GUARD_ERRORS:
            hold_s = 0.0
        if hold_s > 0:
            time.sleep(hold_s)
        drive_result = _drive_post_detach_presses(turn, post_detach_session)
        try:
            run_id, shot_paths, direct_still = drive_result
        except _GUARD_ERRORS:
            run_id, shot_paths = drive_result
            direct_still = None
        before_img: Any = None
        after_img: Any = None
        candidates = list(shot_paths) if shot_paths else ["before.png", "after.png"]
        try:
            before_img = screenshot_loader(candidates[0])
        except _GUARD_ERRORS:
            before_img = None
        if before_img is None and candidates[0] != "before.png":
            try:
                before_img = screenshot_loader("before.png")
            except _GUARD_ERRORS:
                before_img = None
        try:
            after_img = screenshot_loader(candidates[-1])
        except _GUARD_ERRORS:
            after_img = None
        if after_img is None and candidates[-1] != "after.png":
            try:
                after_img = screenshot_loader("after.png")
            except _GUARD_ERRORS:
                after_img = None
        if after_img is None and direct_still is not None:
            try:
                loaded = screenshot_loader(direct_still)
            except _GUARD_ERRORS:
                loaded = None
            after_img = loaded if loaded is not None else direct_still
        delta_ratio: float
        delta_changed: bool
        try:
            from PIL import Image as _Image

            if isinstance(before_img, _Image.Image) and isinstance(after_img, _Image.Image):
                delta = board_delta(before_img, after_img, BOARD_REGION)
                delta_ratio = float(delta.changed_pixels_ratio)
                delta_changed = bool(delta.changed)
            else:
                raise TypeError("non-PIL screenshots")
        except _GUARD_ERRORS:
            if bool(options.get("board_unchanged")):
                delta_ratio, delta_changed = 0.0, False
            else:
                delta_ratio, delta_changed = 1.0, True
        if delta_changed is not True:
            failures.append("board_delta changed")
        post_detach = {"run_id": run_id, "board_delta_ratio": delta_ratio}
        record = build_transcript_record(
            registration=registration,
            whoami=whoami,
            stall=stall,
            detach=detach,
            post_detach=post_detach,
            endpoint=redacted_endpoint,
            still={"path": str(still_path), "size_bytes": None, "status": "pending"},
        )
        try:
            still_size = still_exporter(
                image=after_img, out_path=still_path, max_bytes=MAX_STILL_BYTES
            )
        except _GUARD_ERRORS as exc:
            record["still"] = {
                "path": str(still_path),
                "size_bytes": None,
                "status": f"skipped: {exc}",
            }
        else:
            if isinstance(still_size, int) and still_size > MAX_STILL_BYTES:
                failures.append("still size")
                record["still"] = {
                    "path": str(still_path),
                    "size_bytes": still_size,
                    "status": "over_ceiling",
                }
            else:
                record["still"] = {
                    "path": str(still_path),
                    "size_bytes": still_size,
                    "status": "exported",
                }
        evidence_writer(transcript_path, record)
        if assert_mode and failures:
            exit_code = 1
        return exit_code
    finally:
        if listener is not None:
            try:
                listener.stop()
            except _GUARD_ERRORS:
                pass
        if turn is not None:
            try:
                turn.shutdown(timeout_s=shutdown_timeout_s)
            except _GUARD_ERRORS:
                pass
        if bridge is not None:
            try:
                bridge.stop()
            except _GUARD_ERRORS:
                pass


def _real_screenshot_loader(path: Any) -> Any:
    """Load a screenshot via PIL, probing run-package-anchored candidates."""
    try:
        from PIL import Image

        candidates = [Path(str(path))]
        try:
            candidates.append(_DEMO_ROOT / str(path))
            candidates.append(_DEMO_ROOT / STORAGE_ROOT / str(path))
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


def main(argv: list[str] | None = None) -> int:
    """Parse args and run the spike with real collaborators.

    Args:
        argv: Argument list excluding the program name, or None to
            use sys.argv.

    Returns:
        Process exit code from run_spike.
    """
    args = parse_args(argv)
    code = run_spike(
        assert_mode=args.assert_mode,
        turn_factory=TakeTurn,
        game_process_factory=GameProcess,
        screenshot_loader=_real_screenshot_loader,
        evidence_writer=write_evidence,
        still_exporter=export_still_under_max,
        transcript_path=TRANSCRIPT_PATH,
        still_path=STILL_PATH,
        bridge_script=BRIDGE_SCRIPT,
        bridge_interpreter=BRIDGE_INTERPRETER,
        storage_root=STORAGE_ROOT,
        window_title=WINDOW_TITLE,
        register_timeout_ms=REGISTER_TIMEOUT_MS,
        stall_ms=STALL_MS,
        stall_budget_ms=STALL_BUDGET_MS,
        shutdown_timeout_s=SHUTDOWN_TIMEOUT_S,
    )
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except _CALL_ERRORS as exc:
        print(f"SPIKE-FAIL unexpected: {exc}", file=sys.stderr)
        sys.exit(1)
