"""Subprocess bootstrap: audit-hook socket proof around the real launch path.

Launched as ``python _socket_audit_boot.py`` from demos/2048game. Installs
sys.addaudithook BEFORE importing pygame or any game module, wraps
App.render_frame at class level to post QUIT after N frames, runs
src.game.main.main(), and emits one JSON evidence line on stdout.
Importing this module has no side effects; the body runs only as __main__.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

EVIDENCE_MARKER = "FAVUR2048_SOCKET_AUDIT:"
POSITIVE_CONTROL_ENV = "_FAVUR2048_BOOT_POSITIVE_CONTROL"
FRAME_DELAY_ENV = "_FAVUR2048_BOOT_FRAME_DELAY_MS"
FRAME_LIMIT_ENV = "_FAVUR2048_BOOT_FRAME_LIMIT"
FRAME_LIMIT = 5
AUDITED_EVENTS = frozenset(
    {"socket.__new__", "socket.bind", "socket.connect", "socket.getaddrinfo"}
)
WATCHED_TOP_LEVEL = ("mcp", "websockets", "uvicorn")
ADAPTER_PREFIX = "src.instrumentation.adapters"


def is_audited_event(event_name: str) -> bool:
    """Return True when event_name is one of the I-10 socket events.

    Args:
        event_name: Audit-hook event name to test for membership.

    Returns:
        True when event_name is in AUDITED_EVENTS, False otherwise.
    """
    return event_name in AUDITED_EVENTS


def format_audit_address(event_name: str, args: object) -> str | None:
    """Derive a printable address for an audited socket event.

    Args:
        event_name: Audit-hook event name.
        args: Audit-hook argument tuple.

    Returns:
        Printable host:port string, AF_UNIX path, or None.
    """
    try:
        items = list(args) if isinstance(args, (tuple, list)) else []
    except Exception:
        return None
    if event_name in ("socket.bind", "socket.connect"):
        if len(items) < 2:
            return None
        target = items[1]
        if isinstance(target, (tuple, list)) and len(target) >= 2:
            return str(target[0]) + ":" + str(target[1])
        if isinstance(target, str):
            return target
        return None
    if event_name == "socket.getaddrinfo":
        if len(items) < 2 or items[0] is None:
            return None
        return str(items[0]) + ":" + str(items[1])
    return None


def install_audit_hook(record: list[dict]) -> None:
    """Register an audit callback appending matching event dicts to record.

    Args:
        record: Mutable list receiving audited I-10 event dicts.
    """

    def on_audit(event_name: str, _args: object) -> None:
        if is_audited_event(event_name):
            record.append({"event": event_name, "address": format_audit_address(event_name, _args)})

    sys.addaudithook(on_audit)


def wrap_render_frame_for_quit(
    frame_limit: int, counter: list[int] | None = None, delay_ms: int = 0
) -> None:
    """Wrap App.render_frame at class level to post QUIT after frame_limit.

    Args:
        frame_limit: Number of rendered frames before posting QUIT once.
        counter: Shared single-item frame counter owned by the caller.
        delay_ms: Optional per-frame sleep in milliseconds.
    """
    from src.game.app import App

    if counter is None:
        counter = [0]
    original_render_frame = App.render_frame

    def render_frame(self) -> None:  # type: ignore[no-untyped-def]
        original_render_frame(self)
        counter[0] += 1
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
        if counter[0] == frame_limit:
            import pygame

            pygame.event.post(pygame.event.Event(pygame.QUIT))
            self.request_exit()

    App.render_frame = render_frame  # type: ignore[method-assign]


class _CountingStderr:
    """Wrap sys.stderr counting one frame value per newline-terminated write."""

    def __init__(self, real_stream: object, frame_counter: list[int], sink: list[int]) -> None:
        """Store the real stream, frame counter and sink list."""
        self._real = real_stream
        self._counter = frame_counter
        self._sink = sink

    def write(self, text: str) -> object:
        """Write text and record the frame counter once per line."""
        result = self._real.write(text)
        if "\n" in text:
            parts = text.split("\n")
            for _ in parts[:-1]:
                self._sink.append(self._counter[0])
        return result

    def flush(self) -> None:
        """Flush the real stream."""
        flush = getattr(self._real, "flush", None)
        if callable(flush):
            flush()

    def __getattr__(self, name: str) -> object:
        """Delegate unknown attributes to the real stream."""
        return getattr(self._real, name)


def collect_modules_present() -> list[str]:
    """List watched third-party and adapter modules currently loaded."""
    result = []
    for name in sys.modules:
        if name in WATCHED_TOP_LEVEL or name.startswith(ADAPTER_PREFIX):
            result.append(name)
    return sorted(result)


def open_positive_control_socket() -> None:
    """Create, bind to loopback, and close one socket so the hook fires.

    Returns:
        None. The socket is always closed before returning.
    """
    import socket

    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
    finally:
        sock.close()


def emit_evidence(
    events: list[str],
    exit_code: int,
    socket_events: list[dict] | None = None,
    modules_present: list[str] | None = None,
    frames: int = 0,
    stderr_line_frames: list[int] | None = None,
) -> None:
    """Write one marker line carrying the JSON evidence object on stdout.

    Args:
        events: Recorded I-10 socket event names to include in the payload.
        exit_code: Game main() exit code to include in the payload.
        socket_events: Parallel address-capturing event records.
        modules_present: Watched modules found in sys.modules.
        frames: Rendered frame count at exit.
        stderr_line_frames: Frame counter value per stderr line written.
    """
    payload = {
        "events": list(events),
        "exit_code": exit_code,
        "socket_events": list(socket_events or []),
        "modules_present": list(modules_present or []),
        "frames": frames,
        "stderr_line_frames": list(stderr_line_frames or []),
    }
    sys.stdout.write(EVIDENCE_MARKER + json.dumps(payload) + "\n")
    sys.stdout.flush()


def bootstrap_main() -> int:
    """Run the real launch path with the audit hook installed first.

    Returns:
        Process exit code: game main() result, 1 on setup path, 2 on error.
    """
    game_root = str(Path(__file__).resolve().parents[2])
    if game_root not in sys.path:
        sys.path.insert(0, game_root)
    if not os.environ.get("SDL_VIDEODRIVER"):
        os.environ["SDL_VIDEODRIVER"] = "dummy"
    if not os.environ.get("SDL_AUDIODRIVER"):
        os.environ["SDL_AUDIODRIVER"] = "dummy"
    recorded_socket_events: list[dict] = []
    frame_counter = [0]
    stderr_line_frames: list[int] = []
    install_audit_hook(recorded_socket_events)
    sys.stderr = _CountingStderr(sys.stderr, frame_counter, stderr_line_frames)  # type: ignore[assignment]
    try:
        delay_ms = int(os.environ.get(FRAME_DELAY_ENV, "0"))
    except ValueError:
        delay_ms = 0
    if delay_ms < 0:
        delay_ms = 0
    try:
        frame_limit = int(os.environ.get(FRAME_LIMIT_ENV, str(FRAME_LIMIT)))
    except ValueError:
        frame_limit = FRAME_LIMIT
    if frame_limit < 1:
        frame_limit = FRAME_LIMIT
    if frame_limit > 40:
        frame_limit = 40
    positive_control = os.environ.get(POSITIVE_CONTROL_ENV) == "1"
    exit_code = 1
    try:
        from src.game import main as game_main

        if positive_control:
            open_positive_control_socket()
        wrap_render_frame_for_quit(frame_limit, frame_counter, delay_ms)
        exit_code = game_main.main()
    except Exception:  # noqa: BLE001
        exit_code = 2
    recorded_events = [entry["event"] for entry in recorded_socket_events]
    emit_evidence(
        recorded_events,
        exit_code,
        socket_events=recorded_socket_events,
        modules_present=collect_modules_present(),
        frames=frame_counter[0],
        stderr_line_frames=stderr_line_frames,
    )
    return exit_code


if __name__ == "__main__":
    sys.exit(bootstrap_main())
