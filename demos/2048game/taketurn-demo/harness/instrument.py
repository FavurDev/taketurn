"""Instrumentation preparation and binding over the public TakeTurn facade.

Realises MCP connection and TTIC listener preparation/binding without ever
leaking TTIC tokens into ``repr()``, ``str()``, or wrapped
:class:`~harness.errors.InstrumentError` messages.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from taketurn.instrument.models import HttpEndpoint

from harness.errors import InstrumentError

_TOKEN_PATTERN = re.compile(r"(?i)(token\s*[=:]\s*|bearer\s+)([^\s,;\"']+)")


def _redact(text: str, secrets: Iterable[str] = ()) -> str:
    """Replace known secrets and token/bearer patterns with ``***``."""
    redacted = text
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, "***")
    return _TOKEN_PATTERN.sub(r"\1***", redacted)


@dataclass(frozen=True)
class TticPrep:
    """TTIC loopback endpoint details for launching the game child.

    The ``token`` field is excluded from ``repr``/``str`` so it cannot leak
    into logs or tracebacks; use :meth:`env` to build child environment vars.
    """

    url: str
    session: str
    token: str = field(repr=False)

    def __repr__(self) -> str:
        """Return a masked representation that hides the TTIC token."""
        return f"TticPrep(url={self.url!r}, session={self.session!r}, token='***')"

    def __str__(self) -> str:
        """Return a masked string representation that hides the TTIC token."""
        return self.__repr__()

    def env(self) -> dict[str, str]:
        """Return the frozen TTIC enablement environment variables for the child."""
        return {
            "TAKETURN_ENABLED": "1",
            "TAKETURN_TTIC_URL": self.url,
            "TAKETURN_TTIC_TOKEN": self.token,
            "TAKETURN_TTIC_SESSION": self.session,
        }


@dataclass(frozen=True)
class InstrumentBinding:
    """Opaque record of a bound instrumentation provider for a session."""

    session_id: str
    instrument_id: str
    endpoint_url: str
    handshake: object


def ttic_prepare(turn: Any, *, session_id: str) -> TticPrep:
    """Start or reuse the TTIC loopback listener and allocate an endpoint.

    Args:
        turn: Public TakeTurn facade (duck-typed; requires ``turn.instrument``).
        session_id: Session identifier to allocate the TTIC endpoint for.

    Returns:
        :class:`TticPrep` containing the listener URL, session id, and token.

    Raises:
        InstrumentError: With reason ``ttic_prepare_failed`` on facade failure,
            with any token-like substring redacted from the message.
    """
    try:
        turn.instrument.start_ttic_listener()
        info = turn.instrument.ttic_endpoint(session_id)
    except Exception as exc:
        raise InstrumentError(
            f"ttic_prepare failed: {_redact(str(exc))}",
            reason="ttic_prepare_failed",
        ) from exc
    return TticPrep(url=info.url, session=str(info.session_id), token=info.token)


def mcp_connect(
    turn: Any,
    session_id: str,
    game: Any,
    *,
    timeout_ms: int = 5000,
) -> InstrumentBinding:
    """Connect the TakeTurn MCP provider to the game's loopback MCP port.

    Args:
        turn: Public TakeTurn facade (duck-typed; requires ``turn.instrument``).
        session_id: Session identifier to attach the MCP instrument to.
        game: Live :class:`~harness.launch.GameProcess` with ``port`` set.
        timeout_ms: Connection timeout in milliseconds.

    Returns:
        :class:`InstrumentBinding` for ``instrument_id="mcp"``.

    Raises:
        InstrumentError: With reason ``missing_port`` or ``mcp_connect_failed``.
    """
    if game.port is None:
        raise InstrumentError(
            f"game has no MCP port (mode={game.mode})",
            reason="missing_port",
        )
    endpoint_url = f"http://127.0.0.1:{game.port}/mcp"
    endpoint = HttpEndpoint(url=endpoint_url)
    try:
        handshake = turn.instrument.attach_mcp(
            session_id,
            endpoint=endpoint,
            timeout_ms=timeout_ms,
        )
    except Exception as exc:
        raise InstrumentError(
            f"mcp_connect failed: {_redact(str(exc))}",
            reason="mcp_connect_failed",
        ) from exc
    return InstrumentBinding(
        session_id=str(session_id),
        instrument_id="mcp",
        endpoint_url=endpoint_url,
        handshake=handshake,
    )


def bind_instrument(
    turn: Any,
    session_id: str,
    *,
    instrument_id: str,
    game: Any,
    prep: TticPrep | None = None,
    timeout_ms: int = 10000,
) -> InstrumentBinding:
    """Bind an instrumentation provider (``"mcp"`` or ``"ttic"``) to a session.

    Args:
        turn: Public TakeTurn facade (duck-typed; requires ``turn.instrument``).
        session_id: Session identifier to bind.
        instrument_id: Either ``"mcp"`` or ``"ttic"``.
        game: Live :class:`~harness.launch.GameProcess`.
        prep: Required :class:`TticPrep` when ``instrument_id == "ttic"``.
        timeout_ms: MCP connection or TTIC handshake timeout in milliseconds.

    Returns:
        :class:`InstrumentBinding` describing the bound provider.

    Raises:
        InstrumentError: With reason ``missing_ttic_prep``, ``ttic_bind_failed``,
            ``unknown_instrument``, or any :func:`mcp_connect` error.
    """
    if instrument_id == "mcp":
        return mcp_connect(turn, session_id, game, timeout_ms=timeout_ms)
    if instrument_id == "ttic":
        if prep is None:
            raise InstrumentError(
                "ttic bind requires a TticPrep",
                reason="missing_ttic_prep",
            )
        secrets = (prep.token,) if prep.token else ()
        try:
            if str(session_id) != str(prep.session):
                handshake = turn.instrument.await_ttic(
                    prep.session, timeout_ms, bind_to=session_id
                )
            else:
                handshake = turn.instrument.await_ttic(session_id, timeout_ms)
        except Exception as exc:
            stderr_tail = ""
            stderr_tail_fn = getattr(game, "stderr_tail", None)
            stderr_snapshot_fn = getattr(game, "stderr_snapshot", None)
            try:
                if callable(stderr_tail_fn):
                    stderr_tail = str(stderr_tail_fn(20))
                elif callable(stderr_snapshot_fn):
                    lines = stderr_snapshot_fn()
                    stderr_tail = "\n".join(str(line) for line in lines[-20:])
            except Exception:  # noqa: BLE001 — best-effort diagnostic capture
                stderr_tail = ""
            redacted_stderr = _redact(stderr_tail, secrets)[-500:]
            message = f"ttic bind failed: {_redact(str(exc), secrets)}"
            if redacted_stderr:
                message = f"{message}; game stderr tail: {redacted_stderr}"
            err = InstrumentError(message, reason="ttic_bind_failed")
            try:
                alive_fn = getattr(game, "alive", None)
                game_alive = bool(alive_fn()) if callable(alive_fn) else None
            except Exception:  # noqa: BLE001 — best-effort diagnostic capture
                game_alive = None
            err.bind_diagnostic = {  # type: ignore[attr-defined]
                "stderr_tail": redacted_stderr,
                "game_alive": game_alive,
            }
            raise err from exc
        return InstrumentBinding(
            session_id=str(session_id),
            instrument_id="ttic",
            endpoint_url=prep.url,
            handshake=handshake,
        )
    raise InstrumentError(
        f"unknown instrument id: {instrument_id}",
        reason="unknown_instrument",
    )
