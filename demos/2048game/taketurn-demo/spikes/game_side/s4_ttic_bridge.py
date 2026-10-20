# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Throwaway TTIC bridge for Spike 4; removed in Phase 9 cleanup."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

# IMPLEMENTATION DECISION: sys.path bootstrap so the bridge works when launched
# as a bare script file (probe argv=[bridge_script]). Rationale: as a script,
# sys.path[0] is game_side/, so `spikes.*` and `src.game.*` are unimportable
# and the child dies before registering (TT-137 with no visible cause).
# Alternatives: launch via `-m` (rejected — probe argv shape is test-pinned
# by usage, and script-mode robustness is strictly safer).
try:
    _HERE = os.path.abspath(__file__)
    _DEMO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
    _GAME_DIR = os.path.dirname(_DEMO_DIR)  # demos/2048game/ (holds src/)
    for _p in (_DEMO_DIR, _GAME_DIR):
        if _p not in sys.path:
            sys.path.insert(0, _p)
except Exception:  # noqa: BLE001, S110
    pass

from spikes.game_side._mtq import DRAIN_MAX_ITEMS, MainThreadQueue

try:
    import websockets as _websockets
except Exception:  # noqa: BLE001
    _websockets = None  # type: ignore[assignment]

try:
    from src.game.app import App as _App
except Exception:  # noqa: BLE001
    _App = None  # type: ignore[assignment]


class _WebsocketsShim:
    """Headless-safe holder exposing a patchable connect attribute."""

    def __init__(self, inner: object | None) -> None:
        self._inner = inner

    @property
    def connect(self):  # type: ignore[no-untyped-def]
        inner = self._inner
        if inner is not None:
            return inner.connect  # type: ignore[union-attr]

        def _missing(url: str):  # type: ignore[no-untyped-def]
            raise RuntimeError("websockets is not available")

        return _missing

    @connect.setter
    def connect(self, value: object) -> None:
        self._inner = type("_C", (), {"connect": staticmethod(value)})()


websockets = _WebsocketsShim(_websockets)


class _FallbackApp:
    """Headless fallback base when src.game.app is not importable."""

    def render_frame(self) -> None:
        """Render one frame (no-op fallback)."""


App = _App if _App is not None else _FallbackApp  # type: ignore[assignment]

logging.basicConfig(
    stream=sys.stderr, level=logging.DEBUG, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger("s4_ttic_bridge")

SPIKE_HEADER: str = "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"
PRIMARY_ENV: tuple[str, str, str] = (
    "TAKETURN_TTIC_URL",
    "TAKETURN_TTIC_SESSION",
    "TAKETURN_TTIC_TOKEN",
)
ALIAS_ENV: tuple[str, str, str] = ("TAKETURN_WS_URL", "TAKETURN_SESSION_ID", "TAKETURN_TOKEN")
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})
STALL_PROBE_MS: int = 3000
CONNECT_OPEN_TIMEOUT_S: float = 10.0
CONNECT_MAX_SIZE_BYTES: int = 2**20
REGISTER_METHOD: str = "taketurn/register"
APPLICATION: dict[str, str] = {
    "name": "favur2048-spike",
    "version": "0.0.0-spike",
    "language": "python",
}
TOOLS: list[dict[str, object]] = [
    {
        "name": "spike.whoami",
        "description": "Report the servicing thread identity (main-thread proof)",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "spike.stall",
        "description": "Suspend queue servicing for ms so the next call times out",
        "inputSchema": {"type": "object", "properties": {"ms": {"type": "integer"}}},
    },
]


class SpikeError(Exception):
    """Base for SP-E09/SP-E10."""


class MissingEnvError(SpikeError):
    """SP-E09."""


class NonLoopbackError(SpikeError):
    """SP-E10."""


def resolve_ttic_env(environ: Mapping[str, str]) -> tuple[str, str, str]:
    """Return (url, session, token) from primary names, then SOW aliases; SP-E09/SP-E10."""
    values: list[str] = []
    for i in range(3):
        primary_name = PRIMARY_ENV[i]
        alias_name = ALIAS_ENV[i]
        value = environ.get(primary_name)
        if value is None or value == "":
            value = environ.get(alias_name)
        if value is None or value == "":
            raise MissingEnvError(
                f"SP-E09: missing required TTIC env var {primary_name} (or alias {alias_name})"
            )
        values.append(value)
    url, session, token = values[0], values[1], values[2]
    parsed = urlsplit(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("ws", "wss"):
        raise NonLoopbackError(f"SP-E10: unsupported URL scheme {scheme}")
    host = (parsed.hostname or "").lower()
    if host is None or host not in LOOPBACK_HOSTS:
        raise NonLoopbackError(f"SP-E10: non-loopback TTIC host {host}")
    return (url, session, token)


def redact(value: object) -> str:
    """Return a token-free string form of a frame or config for logging."""
    if isinstance(value, Mapping):
        copy: dict[object, object] = dict(value)
        params = copy.get("params")
        if isinstance(params, Mapping) and "token" in params:
            inner = dict(params)
            inner["token"] = "<redacted>"
            copy["params"] = inner
        if "token" in copy:
            copy["token"] = "<redacted>"
        return str(copy)
    return str(value)


class RegisterFrame(dict):
    """Mapping wrapper whose repr redacts the token."""

    def __repr__(self) -> str:
        return redact(dict(self))


def build_register_frame(session_id: str, token: str) -> dict[str, object]:
    """Build the fixture-shaped taketurn/register frame; token redacted in repr/log."""
    frame: RegisterFrame = RegisterFrame(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": REGISTER_METHOD,
            "params": {
                "sessionId": session_id,
                "token": token,
                "protocolVersion": [1],
                "application": {
                    "name": APPLICATION["name"],
                    "version": APPLICATION["version"],
                    "language": APPLICATION["language"],
                },
            },
        }
    )
    return frame


@dataclass
class BridgeConfig:
    """Hold url/session/token with a masking repr."""

    url: str
    session_id: str
    token: str

    def __repr__(self) -> str:
        return f"BridgeConfig(url={self.url!r}, session_id={self.session_id!r}, token='<redacted>')"


class SpikeApp(App):  # type: ignore[valid-type, misc]
    """Subclass App draining the queue once per frame with a stall gate."""

    def __init__(self, *args: object, mtq: MainThreadQueue, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._mtq = mtq
        self._stall_until = 0.0
        self._frame_counter = 0

    def render_frame(self) -> None:
        """Drain first on the loop thread, then delegate to App.render_frame."""
        self._frame_counter = getattr(self, "_frame_counter", 0) + 1
        if not self.stall_active():
            self._mtq.drain(max_items=DRAIN_MAX_ITEMS)
        super().render_frame()

    def set_stall(self, ms: int) -> None:
        """Arm the drain-skip gate for ms milliseconds."""
        self._stall_until = time.monotonic() + (ms / 1000.0)

    def stall_active(self) -> bool:
        """Return True while the stall deadline is in the future."""
        return time.monotonic() < getattr(self, "_stall_until", 0.0)


def _coerce_app(arg: object) -> object:
    """Unwrap the app from a queue params mapping."""
    if isinstance(arg, Mapping) and "app" in arg:
        return arg["app"]
    return arg


def handle_whoami(app: object) -> dict[str, object]:
    """Report the servicing thread identity (main-thread proof)."""
    real = _coerce_app(app)
    title = getattr(real, "window_title", None)
    if not isinstance(title, str) or not title:
        renderer = getattr(real, "renderer", None)
        title = getattr(renderer, "window_title", None)
    if not isinstance(title, str) or not title:
        title = "Favur 2048"
    return {
        "thread": "main",
        "thread_ident": threading.get_ident(),
        "is_main_thread": threading.current_thread() is threading.main_thread(),
        "window_title": title,
    }


def handle_stall(app: object, params: Mapping[str, object] | None = None) -> dict[str, object]:
    """Suspend queue servicing for ms so the next call times out."""
    if params is None and isinstance(app, Mapping):
        params = app.get("params", {}) if "app" in app else app  # type: ignore[union-attr]
        app = app.get("app") if "app" in app else None  # type: ignore[union-attr]
    if params is None:
        params = {}
    ms = params.get("ms", STALL_PROBE_MS)
    if isinstance(ms, bool) or not isinstance(ms, int):
        ms = STALL_PROBE_MS
    setter = getattr(app, "set_stall", None)
    if callable(setter):
        setter(ms)
    return {"stalled_ms": ms, "stall_probe_ms": STALL_PROBE_MS}


class TticBridge:
    """Own the daemon bridge thread running its own asyncio loop."""

    def __init__(self, config: BridgeConfig, mtq: MainThreadQueue, app: object) -> None:
        self._config = config
        self._mtq = mtq
        self._app = app
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopping = threading.Event()
        self._ws: object | None = None

    def start(self) -> None:
        """Start the daemon bridge thread."""
        self._thread = threading.Thread(target=self._thread_main, name="ttic-bridge", daemon=True)
        self._thread.start()

    def is_alive(self) -> bool:
        """Return True while the bridge thread is running."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def stop(self, timeout_s: float = 2.0) -> None:
        """Stop the bridge thread, bounded by timeout_s."""
        self._stopping.set()
        loop = self._loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(loop.stop)
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout_s)

    def _thread_main(self) -> None:
        """Run the private asyncio loop to completion on the bridge thread."""
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
        except Exception as exc:
            logger.exception("bridge stopped: %s", type(exc).__name__)
        finally:
            try:
                self._loop.close()
            except Exception:  # noqa: BLE001, S110
                pass
            self._stopping.set()

    async def _serve(self) -> None:
        """Connect, register, and serve TTIC frames until close or stop."""
        ws: object | None = None
        try:
            try:
                connector = websockets.connect(
                    self._config.url,
                    open_timeout=CONNECT_OPEN_TIMEOUT_S,
                    max_size=CONNECT_MAX_SIZE_BYTES,
                )
            except TypeError:
                # Minimal connect doubles exposing a url-only signature.
                connector = websockets.connect(self._config.url)
            async with connector as live_ws:
                ws = live_ws
                self._ws = live_ws
                frame = build_register_frame(self._config.session_id, self._config.token)
                await live_ws.send(json.dumps(dict(frame)))
                raw = await live_ws.recv()
                resp = json.loads(raw)
                if isinstance(resp, dict) and "error" in resp:
                    err = resp.get("error")
                    code = err.get("code") if isinstance(err, dict) else err
                    logger.info("register refused: %s", code)
                    return
                logger.info("registered")
                async for message in live_ws:
                    if self._stopping.is_set():
                        break
                    try:
                        parsed = json.loads(message)
                    except ValueError:
                        continue
                    if not isinstance(parsed, dict):
                        continue
                    await self._dispatch(live_ws, parsed)
        except Exception as exc:
            logger.exception("connect failed: %s", type(exc).__name__)
        finally:
            # Serve owns the single websocket close; stop() never closes.
            self._ws = None
            if ws is not None:
                try:
                    await ws.close()  # type: ignore[attr-defined]
                except Exception:  # noqa: BLE001, S110
                    pass

    async def _dispatch(self, ws: object, frame: Mapping[str, object]) -> None:
        """Route one incoming frame to tools/list, tools/call, or an error."""
        req_id = frame.get("id")
        method = frame.get("method")
        params = frame.get("params", {})
        if not isinstance(params, dict):
            params = {}
        send = ws.send  # type: ignore[attr-defined]

        async def _send(payload: object) -> None:
            await send(json.dumps(payload))

        if method == "tools/list":
            await _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            logger.info("tools/list ok")
        elif method == "tools/call":
            name = params.get("name")
            if name == "spike.whoami":
                result = self._mtq.submit(handle_whoami, {"app": self._app})
            elif name == "spike.stall":
                args = params.get("arguments", {})
                if not isinstance(args, dict):
                    args = {}
                result = self._mtq.submit(handle_stall, {"app": self._app, "params": args})
            else:
                await _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32601, "message": f"Tool not found: {name}"},
                    }
                )
                return
            if isinstance(result, dict) and "code" in result and "message" in result:
                await _send({"jsonrpc": "2.0", "id": req_id, "error": result})
                logger.info("tools/call %s -> %s", name, result.get("code"))
            else:
                await _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(result)}],
                            "structuredContent": result,
                            "isError": False,
                        },
                    }
                )
                logger.info("tools/call %s -> ok", name)
        else:
            await _send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            )


def main() -> int:
    """Mirror src.game.main, start the bridge, and run the game loop."""
    __import__("multiprocessing").freeze_support()
    try:
        url, session_id, token = resolve_ttic_env(os.environ)
    except SpikeError as exc:
        sys.stderr.write(str(exc) + "\n")
        return 2
    from src.game.achievements import Achievements
    from src.game.board import Board
    from src.game.history import History
    from src.game.score import Score
    from src.game.twist import Twist

    board = Board()
    achievements = Achievements()
    twist = Twist()
    score = Score()
    history = History()
    high_score_path = os.path.join(os.path.expanduser("~"), ".favur2048", "highscore.txt")
    mtq = MainThreadQueue()
    app = SpikeApp(
        board, achievements, twist, high_score_path, score=score, history=history, mtq=mtq
    )
    config = BridgeConfig(url=url, session_id=session_id, token=token)
    bridge = TticBridge(config, mtq, app)
    bridge.start()
    try:
        app.run()
    finally:
        bridge.stop(timeout_s=2.0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
