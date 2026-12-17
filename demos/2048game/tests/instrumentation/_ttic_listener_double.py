"""In-test websockets listener double on 127.0.0.1:0 (I-19). Test-only helper."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time

LISTENER_THREAD_NAME = "favur2048-ttic-listener"
MODE_ACCEPT = "accept"
MODE_REJECT = "reject"
MODE_CLOSE_1000 = "close_1000"
MODE_ABORT = "abort"
READY_TIMEOUT_S = 5.0
STOP_JOIN_TIMEOUT_S = 5.0
WAIT_TIMEOUT_S = 5.0
REGISTER_OK_TEXT = (
    '{"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": 1}}'
)


def build_register_ok() -> str:
    """Return the register-accept JSON-RPC text frame."""
    return json.dumps(
        {"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": 1}}
    )


def build_register_error(code: int) -> str:
    """Return a register-reject JSON-RPC text frame for the code."""
    return json.dumps(
        {"jsonrpc": "2.0", "id": 1, "error": {"code": code, "message": "registration rejected"}}
    )


def build_tools_list(request_id: int) -> str:
    """Return a tools/list request frame."""
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "method": "tools/list"})


def build_tools_call(request_id: int, name: str, arguments: dict) -> str:
    """Return a tools/call request frame."""
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )


def build_resources_list(request_id: int) -> str:
    """Return a resources/list request frame."""
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "method": "resources/list"})


def build_resources_read(request_id: int, uri: str) -> str:
    """Return a resources/read request frame."""
    return json.dumps(
        {"jsonrpc": "2.0", "id": request_id, "method": "resources/read", "params": {"uri": uri}}
    )


def build_oversized_request(request_id: int, total_bytes: int = 65537) -> str:
    """Return an exact-length tools/call frame of total_bytes UTF-8 bytes."""
    skeleton = '{"jsonrpc":"2.0","id":<ID>,"method":"tools/call","params":{"name":"get_state","arguments":{"pad":"<PAD>"}}}'
    base = skeleton.replace("<ID>", str(request_id)).replace("<PAD>", "")
    pad_len = total_bytes - len(base)
    if pad_len < 0:
        raise ValueError("total_bytes too small for the envelope")
    text = skeleton.replace("<ID>", str(request_id)).replace("<PAD>", "a" * pad_len)
    if len(text.encode("utf-8")) != total_bytes:
        raise ValueError("oversized frame length mismatch")
    return text


def build_giant_text(size: int = 1100000) -> str:
    """Return a giant non-JSON payload exceeding the transport cap."""
    return "a" * size


class TticListenerDouble:
    """Own the loopback listener lifecycle in a daemon thread."""

    def __init__(
        self,
        mode: str = MODE_ACCEPT,
        *,
        expected_session_id: str | None = None,
        expected_token: str | None = None,
        register_error_code: int = -32001,
        host: str = "127.0.0.1",
    ) -> None:
        """Store the registration policy and init the record buffers."""
        if mode not in (MODE_ACCEPT, MODE_REJECT, MODE_CLOSE_1000, MODE_ABORT):
            raise ValueError("unknown mode: " + str(mode))
        self._mode = mode
        self._expected_session_id = expected_session_id
        self._expected_token = expected_token
        self._register_error_code = register_error_code
        self._host = host
        self._condition = threading.Condition()
        self._register_raw: list = []
        self._register_frames: list = []
        self._register_validations: list = []
        self._received: list = []
        self._responses: list = []
        self._close_codes: list = []
        self._errors: list = []
        self._connection_count = 0
        self._registered_count = 0
        self._active_queue = None
        self._loop = None
        self._server = None
        self._stop_event = None
        self._thread = None
        self._ready = threading.Event()
        self._stop_requested = False
        self._port = None

    @property
    def port(self) -> int | None:
        """Return the OS-chosen bound port."""
        return self._port

    @property
    def url(self) -> str:
        """Return the bridge target URL for this listener."""
        return "ws://127.0.0.1:" + str(self._port) + "/ttic"

    @property
    def connection_count(self) -> int:
        """Return accepted connections so far."""
        with self._condition:
            return self._connection_count

    @property
    def registered_count(self) -> int:
        """Return connections that received a register reply."""
        with self._condition:
            return self._registered_count

    @property
    def register_frames(self) -> list:
        """Return parsed register frames per connection."""
        with self._condition:
            return list(self._register_frames)

    @property
    def register_validations(self) -> list:
        """Return boolean validation dicts per connection."""
        with self._condition:
            return list(self._register_validations)

    @property
    def received(self) -> list:
        """Return raw frames received after registration."""
        with self._condition:
            return list(self._received)

    @property
    def responses(self) -> list:
        """Return parsed JSON responses from the bridge."""
        with self._condition:
            return list(self._responses)

    @property
    def close_codes(self) -> list:
        """Return close codes observed per ended connection."""
        with self._condition:
            return list(self._close_codes)

    @property
    def errors(self) -> list:
        """Return handler/loop errors as class-name strings."""
        with self._condition:
            return list(self._errors)

    def start(self) -> None:
        """Start the listener thread and block until bound."""
        if self._thread is not None:
            return
        thread = threading.Thread(target=self._thread_main, name=LISTENER_THREAD_NAME, daemon=True)
        self._thread = thread
        thread.start()
        if not self._ready.wait(READY_TIMEOUT_S):
            raise TimeoutError("listener double did not bind within 5.0 s")
        if self._errors:
            raise RuntimeError("listener double failed to start: " + self._errors[0])

    def stop(self) -> None:
        """Stop the listener loop idempotently."""
        if self._thread is None or self._stop_requested:
            return
        self._stop_requested = True
        loop = self._loop
        if loop is not None and loop.is_running() and self._stop_event is not None:
            loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread.is_alive():
            self._thread.join(STOP_JOIN_TIMEOUT_S)

    def _thread_main(self) -> None:
        """Own the private event loop for the listener."""
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve())
        except Exception as exc:
            with self._condition:
                self._errors.append(type(exc).__name__ + ": " + str(exc))
                self._condition.notify_all()
        finally:
            self._ready.set()
            try:
                loop.close()
            except Exception:
                pass

    async def _serve(self) -> None:
        """Bind the server and serve until stop is requested."""
        from websockets.asyncio.server import serve

        logger = logging.getLogger("favur2048-ttic-listener")
        logger.propagate = False
        logger.setLevel(logging.CRITICAL)
        logger.addHandler(logging.NullHandler())
        server = await serve(self._handle, self._host, 0, logger=logger)
        self._server = server
        self._port = server.sockets[0].getsockname()[1]
        self._stop_event = asyncio.Event()
        self._ready.set()
        serve_task = asyncio.create_task(server.serve_forever())
        await self._stop_event.wait()
        serve_task.cancel()
        try:
            await serve_task
        except asyncio.CancelledError:
            pass
        server.close()
        await server.wait_closed()

    async def _handle(self, websocket) -> None:
        """Accept a connection, validate the register frame, then record frames."""
        with self._condition:
            self._connection_count = self._connection_count + 1
            self._active_queue: asyncio.Queue = asyncio.Queue()
            queue = self._active_queue
        sender = asyncio.create_task(self._sender(websocket, queue))
        try:
            raw = await websocket.recv()
            with self._condition:
                self._register_raw.append(raw)
                parsed = self._parse_json(raw)
                self._register_frames.append(parsed)
                self._register_validations.append(self._validate_register(parsed))
                self._condition.notify_all()
            if self._mode == MODE_REJECT:
                await websocket.send(build_register_error(self._register_error_code))
            elif self._mode == MODE_CLOSE_1000:
                await websocket.send(REGISTER_OK_TEXT)
                with self._condition:
                    self._registered_count = self._registered_count + 1
                    self._condition.notify_all()
                await websocket.close(1000)
                with self._condition:
                    self._close_codes.append(1000)
                    self._condition.notify_all()
                return
            elif self._mode == MODE_ABORT:
                await websocket.send(REGISTER_OK_TEXT)
                with self._condition:
                    self._registered_count = self._registered_count + 1
                    self._condition.notify_all()
                await websocket.close(1001)
                with self._condition:
                    self._close_codes.append(1001)
                    self._condition.notify_all()
                return
            else:
                await websocket.send(REGISTER_OK_TEXT)
                with self._condition:
                    self._registered_count = self._registered_count + 1
                    self._condition.notify_all()
            while True:
                try:
                    raw = await websocket.recv()
                except Exception as exc:
                    with self._condition:
                        self._close_codes.append(self._close_code(exc))
                        self._condition.notify_all()
                    return
                with self._condition:
                    self._received.append(raw)
                    parsed = self._parse_json(raw)
                    if isinstance(parsed, dict):
                        self._responses.append(parsed)
                    self._condition.notify_all()
        except Exception as exc:
            with self._condition:
                self._errors.append(type(exc).__name__ + ": " + str(exc))
                self._condition.notify_all()
        finally:
            sender.cancel()
            with self._condition:
                self._active_queue = None

    def _validate_register(self, parsed) -> dict:
        """Validate a register frame, returning booleans only."""
        if not isinstance(parsed, dict):
            return {
                "parsed": False,
                "jsonrpc_ok": False,
                "id_ok": False,
                "method_ok": False,
                "session_matches": False,
                "token_matches": False,
                "protocol_version_ok": False,
                "application_name_ok": False,
                "application_version_ok": False,
                "application_language_ok": False,
            }
        params = parsed.get("params") if isinstance(parsed.get("params"), dict) else {}
        application = (
            params.get("application") if isinstance(params.get("application"), dict) else {}
        )
        if self._expected_session_id is not None:
            session_matches = params.get("sessionId") == self._expected_session_id
        else:
            session_matches = isinstance(params.get("sessionId"), str)
        if self._expected_token is not None:
            token_matches = params.get("token") == self._expected_token
        else:
            token_matches = isinstance(params.get("token"), str) and params.get("token") != ""
        return {
            "parsed": True,
            "jsonrpc_ok": parsed.get("jsonrpc") == "2.0",
            "id_ok": parsed.get("id") == 1,
            "method_ok": parsed.get("method") == "taketurn/register",
            "session_matches": bool(session_matches),
            "token_matches": bool(token_matches),
            "protocol_version_ok": (
                params.get("protocolVersion") == 1 and type(params.get("protocolVersion")) is int
            ),
            "application_name_ok": application.get("name") == "favur-2048",
            "application_version_ok": application.get("version") == "1.0.0",
            "application_language_ok": application.get("language") == "python",
        }

    @staticmethod
    def _parse_json(raw):
        """Parse JSON, returning None on any failure."""
        try:
            return json.loads(raw)
        except Exception:
            return None

    @staticmethod
    def _close_code(exc) -> int | None:
        """Extract a close code without importing websockets."""
        rcvd = getattr(exc, "rcvd", None)
        code = getattr(rcvd, "code", None)
        if isinstance(code, int):
            return code
        sent = getattr(exc, "sent", None)
        code = getattr(sent, "code", None)
        if isinstance(code, int):
            return code
        return None

    async def _sender(self, websocket, queue) -> None:
        """Forward queued test-thread sends onto the connection."""
        while True:
            kind, value = await queue.get()
            if kind == "close":
                try:
                    await websocket.close(value)
                except Exception:
                    pass
                return
            try:
                await websocket.send(value)
            except Exception:
                return

    def send_text(self, text: str) -> None:
        """Queue a text frame onto the active connection."""
        with self._condition:
            queue = self._active_queue
        if queue is None:
            raise RuntimeError("listener double has no active connection")
        loop = self._loop
        if loop is None or not loop.is_running():
            raise RuntimeError("listener double loop is not running")
        loop.call_soon_threadsafe(queue.put_nowait, ("text", text))

    def send_close(self, code: int = 1000) -> None:
        """Queue a close onto the active connection."""
        with self._condition:
            queue = self._active_queue
        if queue is None:
            raise RuntimeError("listener double has no active connection")
        loop = self._loop
        if loop is None or not loop.is_running():
            raise RuntimeError("listener double loop is not running")
        loop.call_soon_threadsafe(queue.put_nowait, ("close", code))

    def wait_registered(self, count: int = 1, timeout_s: float = WAIT_TIMEOUT_S) -> int:
        """Block until count connections registered."""
        deadline = time.monotonic() + timeout_s
        with self._condition:
            while self._registered_count < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        "listener double did not register "
                        + str(count)
                        + " connection(s) within "
                        + str(timeout_s)
                        + " s"
                    )
                self._condition.wait(remaining)
            return self._registered_count

    def wait_response(self, request_id, timeout_s: float = WAIT_TIMEOUT_S) -> dict:
        """Block until a response with the id arrives."""
        deadline = time.monotonic() + timeout_s
        with self._condition:
            while True:
                for response in self._responses:
                    if response.get("id") == request_id:
                        return response
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        "no response for id "
                        + repr(request_id)
                        + " within "
                        + str(timeout_s)
                        + " s"
                    )
                self._condition.wait(remaining)

    def wait_response_count(self, count: int, timeout_s: float = WAIT_TIMEOUT_S) -> list:
        """Block until count responses arrive."""
        deadline = time.monotonic() + timeout_s
        with self._condition:
            while len(self._responses) < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        "fewer than " + str(count) + " responses within " + str(timeout_s) + " s"
                    )
                self._condition.wait(remaining)
            return list(self._responses)

    def wait_close(self, count: int = 1, timeout_s: float = WAIT_TIMEOUT_S):
        """Block until count connections closed."""
        deadline = time.monotonic() + timeout_s
        with self._condition:
            while len(self._close_codes) < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        "fewer than "
                        + str(count)
                        + " closed connections within "
                        + str(timeout_s)
                        + " s"
                    )
                self._condition.wait(remaining)
            return self._close_codes[count - 1]
