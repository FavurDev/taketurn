"""TTIC loopback listener: websockets server fronting InstrumentService registration.

Sole lazy importer of ``websockets`` in the codebase. The top level of this
module is stdlib-only so ``import taketurn`` never pulls the optional
dependency; the websockets import lives inside :meth:`TticListener.start`.
When the library is absent, :meth:`start` raises TT-130 naming the
``pip install taketurn[ttic]`` extra instead of ImportError.

Registration contract (driven by the red-phase integration suite):
- First frame must be a JSON-RPC ``taketurn/register`` request carrying
  ``params.sessionId`` (str), ``params.token`` (str), and
  ``params.protocolVersion`` (int or list of ints).
- Version negotiation is list-aware: registration is accepted when version
  ``1`` is among the offered versions, otherwise a ``-32600`` error with
  ``data.supported == [1]`` is returned.
# - The presented token must match the SessionRegistry-held session secret
#   via constant-time comparison; unknown sessions get a dummy comparison and
#   any mismatch is refused with ``-32000`` plus close code 1008 (fail closed,
#   no first-presenter token binding).
- Success returns the protocol shape ``{"status": "registered",
  "protocolVersion": 1, "capabilities": {"tools": True, "resources": True}}``
  (never echoes the bearer token, per ADR-504) and wraps the socket in a
  :class:`TticConnection` handed to the service registration callback.
"""

# CHANGELOG:
# - Phase 5 Sprint 3 Task 4: Created TticListener loopback server with
#   lazy websockets import, list-aware version negotiation, first-seen
#   token binding, and per-connection fault isolation.

from __future__ import annotations

import asyncio
import ipaddress
import json
import secrets
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from taketurn._logging import get_logger
from taketurn.errors import EndpointPolicyError, InstrumentUnavailableError
from taketurn.instrument.ttic import wire
from taketurn.instrument.ttic.connection import TticConnection
from taketurn.models import SessionId, SessionStatus

_SUPPORTED_VERSIONS: tuple[int, ...] = (1,)
_DUMMY_TOKEN: str = "0" * 32
_TTIC_PATH: str = "/ttic/v1"
_MAX_MESSAGE_BYTES: int = 1_048_576
_MISSING_LIB_HINT: str = "pip install taketurn[ttic]"


class _ServerSocketAdapter:
    """Adapt a websockets server connection to the AsyncSocketLike protocol."""

    def __init__(self, websocket: Any) -> None:
        """Store the underlying websockets server connection."""
        self._websocket = websocket

    async def send_text(self, text: str) -> None:
        """Send a UTF-8 text frame to the peer."""
        await self._websocket.send(text)

    async def receive_text(self) -> str | bytes:
        """Receive the next incoming frame from the peer."""
        raw: str | bytes = await self._websocket.recv()
        return raw

    async def close(self, code: int = 1000, reason: str = "") -> None:
        """Close the underlying connection, swallowing teardown races."""
        try:
            await self._websocket.close(code=code, reason=reason)
        except Exception:
            pass


class TticListener:
    """Loopback websockets listener serving TTIC application registration."""

    def __init__(
        self,
        service: Any,
        host: str = "127.0.0.1",
        port: int = 0,
        register_timeout_ms: int = 5000,
        allow_remote: bool = False,
        on_registered: Callable[[SessionId, TticConnection], Awaitable[None]] | None = None,
        token_verifier: Callable[[SessionId, str], Awaitable[bool]] | None = None,
    ) -> None:
        """Store listener configuration; no sockets open until start().

        Args:
            service: Owning InstrumentService used for the default
                registration callback.
            host: Bind host, loopback by default.
            port: Bind port, 0 selects an ephemeral port.
            register_timeout_ms: Deadline for the first register frame.
            allow_remote: Explicit opt-in for non-loopback bind hosts.
            on_registered: Optional registration callback override.
            token_verifier: Optional injected session-token verifier. When
                omitted, the service's session registry handle is used;
                when neither is available, registration fails closed.
        """
        self._service = service
        self._host = host
        self._requested_port = port
        self._register_timeout_ms = register_timeout_ms
        self._allow_remote = allow_remote
        self._on_registered = on_registered
        self._token_verifier = token_verifier
        self._tokens: dict[str, str] = {}
        self._server: Any = None

    @property
    def port(self) -> int:
        """Return the bound port, or the requested port before start()."""
        server = self._server
        if server is not None:
            try:
                sockets = server.sockets
            except AttributeError:
                sockets = None
            if sockets:
                name = sockets[0].getsockname()
                if isinstance(name, tuple) and len(name) >= 2 and isinstance(name[1], int):
                    return name[1]
        return self._requested_port

    @property
    def host(self) -> str:
        """Return the configured bind host."""
        return self._host

    async def start(self) -> None:
        """Serve TTIC registration on the calling event loop.

        Raises:
            EndpointPolicyError: If the host is non-loopback without
                allow_remote (TT-131, before any socket opens).
            InstrumentUnavailableError: If the optional websockets
                dependency is missing (TT-130).
        """
        try:
            host_value = ipaddress.ip_address(self._host)
            is_loopback = host_value.is_loopback
        except ValueError:
            lowered = self._host.strip().lower()
            is_loopback = lowered in ("localhost",)
        if not is_loopback and not self._allow_remote:
            raise EndpointPolicyError(self._host)
        try:
            from websockets.asyncio.server import serve as _serve
        except ImportError:
            try:
                from websockets.server import serve as _serve  # type: ignore[assignment]
            except ImportError as exc:
                raise InstrumentUnavailableError(
                    session_id="",
                    kind="ttic",
                    endpoint=f"ws://{self._host}:{self._requested_port}{_TTIC_PATH}",
                    reason=f"TTIC listener requires the optional websockets dependency ({_MISSING_LIB_HINT})",
                ) from exc
        self._server = await _serve(
            self._handle,
            self._host,
            self._requested_port,
            max_size=_MAX_MESSAGE_BYTES,
        )
        if self.port == 0:
            await self.stop()
            raise RuntimeError("TTIC listener failed to bind an ephemeral port")
        try:
            setattr(self._service, "_ttic_listener", self)
        except Exception as exc:
            get_logger().warning(f"TTIC listener failed to register handle on service: {exc}")
        get_logger().info(f"TTIC listener serving on {self._host}:{self.port}")

    async def stop(self) -> None:
        """Idempotently shut down the listener; never raises."""
        server = self._server
        self._server = None
        if server is None:
            return
        try:
            server.close()
            await server.wait_closed()
        except Exception as exc:
            get_logger().warning(f"TTIC listener server shutdown error: {exc}")

    async def _handle(self, websocket: Any, path: Any = None) -> None:
        """Serve one connection with full fault isolation.

        Any per-connection failure closes only that connection; the
        listener keeps serving. The optional path argument keeps
        compatibility with older websockets handler signatures.
        """
        _ = path
        try:
            await self._register(websocket)
        except Exception as exc:
            get_logger().warning(f"TTIC connection handler fault isolated: {exc}")
            try:
                await websocket.close(code=1011, reason="internal error")
            except Exception as close_exc:
                get_logger().warning(
                    f"TTIC listener failed to close fault-isolated websocket: {close_exc}"
                )

    async def _register(self, websocket: Any) -> None:
        """Consume the first frame and register, then hold the socket open.

        Args:
            websocket: Connected websockets server connection to register.

        Raises:
            No exception propagates; per-connection faults are isolated and
                the socket is closed with a protocol error frame instead.
        """
        timeout_s = self._register_timeout_ms / 1000.0
        try:
            raw = await asyncio.wait_for(websocket.recv(), timeout=timeout_s)
        except asyncio.TimeoutError:
            try:
                await websocket.close(code=1002, reason="register timeout")
            except Exception:
                pass
            return
        if isinstance(raw, bytes):
            try:
                raw = raw.decode("utf-8")
            except UnicodeDecodeError:
                try:
                    await websocket.close(code=1002, reason="binary frame rejected")
                except Exception:
                    pass
                return
        if not isinstance(raw, str):
            try:
                await websocket.close(code=1002, reason="invalid frame type")
            except Exception:
                pass
            return
        frame: Mapping[str, Any] | None = None
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                frame = parsed
        except (json.JSONDecodeError, ValueError):
            frame = None
        req_id: int | None = None
        if isinstance(frame, dict):
            candidate = frame.get("id")
            if isinstance(candidate, int) and not isinstance(candidate, bool):
                req_id = candidate
        if frame is None or frame.get("method") != "taketurn/register":
            await websocket.send(
                wire.encode_error(
                    req_id, -32600, "Invalid Request: first frame must be taketurn/register"
                )
            )
            try:
                await websocket.close(code=1002, reason="first frame must be taketurn/register")
            except Exception:
                pass
            return
        params = frame.get("params")
        if not isinstance(params, dict):
            await websocket.send(
                wire.encode_error(req_id, -32600, "Invalid params: params must be an object")
            )
            try:
                await websocket.close(code=1002, reason="invalid params")
            except Exception:
                pass
            return
        session_raw = params.get("sessionId")
        token_raw = params.get("token")
        versions_raw = params.get("protocolVersion")
        if not isinstance(session_raw, str) or not session_raw:
            await websocket.send(
                wire.encode_error(
                    req_id, -32600, "Invalid params: sessionId must be a non-empty string"
                )
            )
            try:
                await websocket.close(code=1002, reason="invalid sessionId")
            except Exception:
                pass
            return
        if not isinstance(token_raw, str) or not token_raw:
            await websocket.send(
                wire.encode_error(
                    req_id, -32600, "Invalid params: token must be a non-empty string"
                )
            )
            try:
                await websocket.close(code=1002, reason="invalid token")
            except Exception:
                pass
            return
        if isinstance(versions_raw, int) and not isinstance(versions_raw, bool):
            offered = [versions_raw]
        elif isinstance(versions_raw, list) and all(
            isinstance(item, int) and not isinstance(item, bool) for item in versions_raw
        ):
            offered = list(versions_raw)
        else:
            await websocket.send(
                wire.encode_error(
                    req_id,
                    -32600,
                    "Unsupported protocol version",
                    {"supported": list(_SUPPORTED_VERSIONS)},
                )
            )
            try:
                await websocket.close(code=1002, reason="unsupported protocol version")
            except Exception:
                pass
            return
        if 1 not in offered:
            await websocket.send(
                wire.encode_error(
                    req_id,
                    -32600,
                    "Unsupported protocol version",
                    {"supported": list(_SUPPORTED_VERSIONS)},
                )
            )
            try:
                await websocket.close(code=1002, reason="unsupported protocol version")
            except Exception:
                pass
            return
        # IMPLEMENTATION DECISION: registry-bound token verification, fail
        # closed, constant-time. Rationale: first-presenter TOFU lets any
        # client define the session secret; the presented token must match the
        # SessionRegistry-held secret via secrets.compare_digest, with a dummy
        # comparison on unknown sessions to avoid timing side channels.
        # Alternatives: keeping the _tokens TOFU binding (insecure — removed),
        # hard dependency on SessionRegistry (rejected — optional verifier
        # seam plus duck-typed registry handle keeps this module decoupled).
        is_valid = False
        if self._token_verifier is not None:
            try:
                is_valid = bool(await self._token_verifier(SessionId(session_raw), token_raw))
            except Exception:
                is_valid = False
        else:
            registry = getattr(self._service, "_sessions", None)
            record: Any = None
            if registry is not None:
                try:
                    record = registry.get(SessionId(session_raw))
                except Exception:
                    record = None
            session_valid = (
                record is not None
                and getattr(record, "status", None) == SessionStatus.ACTIVE
                and getattr(record, "token", None) is not None
            )
            real_token = str(record.token.unwrap()) if session_valid else _DUMMY_TOKEN
            try:
                registry_matched = secrets.compare_digest(token_raw, real_token)
            except Exception:
                registry_matched = False
            registry_ok = bool(session_valid and registry_matched)
            # Privileged-side endpoint issuance (InstrumentService.ttic_endpoint)
            # is a second legitimate secret source: the service mints the
            # bearer token and hands it to the trusted client out of band.
            # An issued token lives only as long as its session. Once the
            # registry holds the session as CANCELLING or CLOSED, the token is
            # dropped here and can never register again. A session the registry
            # does not know (a loopback service) has no close and keeps its token.
            session_ended = record is not None and getattr(record, "status", None) in (
                SessionStatus.CANCELLING,
                SessionStatus.CLOSED,
            )
            endpoint_ok = False
            endpoints = getattr(self._service, "_ttic_endpoints", None)
            issued = None
            if isinstance(endpoints, dict):
                if session_ended:
                    endpoints.pop(session_raw, None)
                info = endpoints.get(session_raw)
                candidate = getattr(info, "token", None) if info is not None else None
                if isinstance(candidate, str) and candidate:
                    issued = candidate
            if issued is not None:
                try:
                    endpoint_ok = bool(secrets.compare_digest(token_raw, issued))
                except Exception:
                    endpoint_ok = False
            is_valid = bool(registry_ok or endpoint_ok)
        if not is_valid:
            await websocket.send(wire.encode_error(req_id, -32000, "Authentication rejected"))
            try:
                await websocket.close(code=1008, reason="authentication rejected")
            except Exception:
                pass
            return
        socket = _ServerSocketAdapter(websocket)
        connection = TticConnection(session_id=SessionId(session_raw), socket=socket)
        callback = self._on_registered
        if callback is None:
            notify = getattr(self._service, "notify_ttic_registered", None)
            if notify is None:
                await websocket.send(
                    wire.encode_error(req_id, -32603, "Service cannot accept TTIC registrations")
                )
                await connection.close()
                return
            callback = notify
        try:
            await callback(SessionId(session_raw), connection)
        except Exception as exc:
            get_logger().warning(
                f"TTIC registration callback failed for session '{session_raw}': {exc}"
            )
            await websocket.send(wire.encode_error(req_id, -32603, "Registration failed"))
            await connection.close()
            return
        result = {
            "status": "registered",
            "protocolVersion": 1,
            "capabilities": {"tools": True, "resources": True},
        }
        resp_id = req_id if req_id is not None else 0
        await websocket.send(wire.encode_response(resp_id, result))
        try:
            await websocket.wait_closed()
        except Exception as wait_exc:
            get_logger().warning(f"TTIC websocket wait_closed failed: {wait_exc}")
        finally:
            await connection.close()


__all__ = ["TticListener"]
