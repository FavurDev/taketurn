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
from pathlib import Path

EVIDENCE_MARKER = "FAVUR2048_SOCKET_AUDIT:"
POSITIVE_CONTROL_ENV = "_FAVUR2048_BOOT_POSITIVE_CONTROL"
FRAME_LIMIT = 5
AUDITED_EVENTS = frozenset(
    {"socket.__new__", "socket.bind", "socket.connect", "socket.getaddrinfo"}
)


def is_audited_event(event_name: str) -> bool:
    """Return True when event_name is one of the I-10 socket events.

    Args:
        event_name: Audit-hook event name to test for membership.

    Returns:
        True when event_name is in AUDITED_EVENTS, False otherwise.
    """
    return event_name in AUDITED_EVENTS


def install_audit_hook(record: list[str]) -> None:
    """Register an audit callback appending matching event names to record.

    Args:
        record: Mutable list receiving audited I-10 event names.
    """

    def on_audit(event_name: str, _args: object) -> None:
        if is_audited_event(event_name):
            record.append(event_name)

    sys.addaudithook(on_audit)


def wrap_render_frame_for_quit(frame_limit: int) -> None:
    """Wrap App.render_frame at class level to post QUIT after frame_limit.

    Args:
        frame_limit: Number of rendered frames before posting QUIT once.
    """
    from src.game.app import App

    original_render_frame = App.render_frame
    counter = [0]

    def render_frame(self) -> None:  # type: ignore[no-untyped-def]
        original_render_frame(self)
        counter[0] += 1
        if counter[0] == frame_limit:
            import pygame

            pygame.event.post(pygame.event.Event(pygame.QUIT))
            # IMPLEMENTATION DECISION: call request_exit immediately so
            # running=False before the next loop iteration; otherwise the
            # posted QUIT triggers display.quit() and then one more
            # unconditional render_frame() raises 'display Surface quit'.
            self.request_exit()

    App.render_frame = render_frame  # type: ignore[method-assign]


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


def emit_evidence(events: list[str], exit_code: int) -> None:
    """Write one marker line carrying the JSON evidence object on stdout.

    Args:
        events: Recorded I-10 socket event names to include in the payload.
        exit_code: Game main() exit code to include in the payload.
    """
    payload = {"events": list(events), "exit_code": exit_code}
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
    recorded_events: list[str] = []
    install_audit_hook(recorded_events)
    positive_control = os.environ.get(POSITIVE_CONTROL_ENV) == "1"
    exit_code = 1
    try:
        from src.game import main as game_main

        if positive_control:
            open_positive_control_socket()
        wrap_render_frame_for_quit(FRAME_LIMIT)
        exit_code = game_main.main()
    except Exception:  # noqa: BLE001
        exit_code = 2
    emit_evidence(recorded_events, exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(bootstrap_main())
