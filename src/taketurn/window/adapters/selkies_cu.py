"""Loopback-only HTTP client for the Selkies Computer Use API (FR-1).

Sends JSON POST requests to the local Selkies Computer Use endpoint
(default ``http://127.0.0.1:5000/``). Non-loopback endpoints are rejected at
construction time with :class:`~taketurn.errors.EndpointPolicyError` (TT-131)
before any socket or transport call is made. Transport and HTTP failures are
mapped to :class:`~taketurn.window.adapters.base.WindowAdapterError` (TT-015)
preserving the original exception as ``origin`` and ``__cause__``.

Stdlib only; no third-party HTTP dependencies.
"""

# CHANGELOG:
# - Phase 8 Sprint 2 Task 2: Created loopback-only Selkies Computer Use API client (FR-1).

from __future__ import annotations

import base64
import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from taketurn.errors import EndpointPolicyError, ObservationError
from taketurn.window.adapters.base import WindowAdapterError
from taketurn.window.adapters.selkies_ipc import CU_TOKEN, desktop_settings

DEFAULT_CU_BASE_URL: str = "http://127.0.0.1:5000/"

CuTransport = Callable[[str, dict[str, Any], float], dict[str, Any]]

_CURSOR_POS_RE = re.compile(r"X\s*=\s*(-?\d+)\s*,\s*Y\s*=\s*(-?\d+)", re.IGNORECASE)


def _validate_loopback_url(base_url: str) -> str:
    """Validate that ``base_url`` uses http/https and targets a loopback host.

    Args:
        base_url: Candidate Computer Use API base URL.

    Returns:
        Validated base URL string.

    Raises:
        EndpointPolicyError: If the scheme is not http/https, the host is
            missing, or the host is not loopback (127.0.0.0/8, ::1, localhost).
    """
    if not isinstance(base_url, str) or not base_url.strip():
        raise EndpointPolicyError(
            host=str(base_url),
            opt_in_flag="loopback_only",
            message="Selkies Computer Use API requires a non-empty loopback URL",
        )
    parsed = urllib.parse.urlparse(base_url.strip())
    if parsed.scheme not in ("http", "https"):
        raise EndpointPolicyError(
            host=parsed.hostname or base_url,
            opt_in_flag="loopback_only",
            message=f"Unsupported scheme '{parsed.scheme}'; only http/https loopback URLs are permitted",
        )
    host = parsed.hostname
    if not host:
        raise EndpointPolicyError(
            host=base_url,
            opt_in_flag="loopback_only",
            message="Missing hostname in Selkies Computer Use API URL",
        )
    if host.lower() == "localhost":
        return base_url.strip()
    try:
        addr = ipaddress.ip_address(host)
    except ValueError as exc:
        raise EndpointPolicyError(
            host=host,
            opt_in_flag="loopback_only",
            message="Selkies Computer Use API only permits loopback endpoints (127.0.0.0/8, ::1, localhost)",
        ) from exc
    if not addr.is_loopback:
        raise EndpointPolicyError(
            host=host,
            opt_in_flag="loopback_only",
            message="Selkies Computer Use API only permits loopback endpoints (127.0.0.0/8, ::1, localhost)",
        )
    return base_url.strip()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def direct_opener() -> urllib.request.OpenerDirector:
    """Return what opens a URL on this computer: with no proxy, and no redirect to elsewhere."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _default_transport(
    url: str, payload: dict[str, Any], timeout: float, token: str = ""
) -> dict[str, Any]:
    """Send a JSON POST request using stdlib urllib and decode the JSON body.

    Args:
        url: Loopback endpoint URL.
        payload: JSON-serializable request dictionary.
        timeout: Socket timeout in seconds.
        token: Token of the API, on a desktop that asks for one.

    Returns:
        Parsed JSON response dictionary.

    Raises:
        urllib.error.URLError: On connection or HTTP transport failure.
        OSError: On socket-level failure.
        ValueError: If the response body is not a JSON object.
    """
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with direct_opener().open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object from CU API, got {type(parsed).__name__}")
    return parsed


class CuClient:
    """Loopback-only JSON POST client for the Selkies Computer Use API.

    Args:
        base_url: Loopback URL for the Computer Use API server.
        timeout: Per-request timeout in seconds (must be > 0).
        transport: Optional injectable ``(url, payload, timeout) -> dict`` callable
            for testing or custom loopback transport wiring.
        token: Token of the API. Selkies 2.3 asks for one, and older desktops ignore it. When it is
            omitted, the client looks for it in the settings of the desktop.

    Raises:
        EndpointPolicyError: If ``base_url`` is not a loopback http/https URL.
        ValueError: If ``timeout`` is not positive.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_CU_BASE_URL,
        *,
        timeout: float = 10.0,
        transport: CuTransport | None = None,
        token: str | None = None,
    ) -> None:
        self._base_url: str = _validate_loopback_url(base_url)
        if timeout <= 0:
            raise ValueError(f"timeout must be positive, got {timeout}")
        self._timeout: float = float(timeout)
        self._transport: CuTransport = transport if transport is not None else self._send
        self._token = token

    def _send(self, url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if self._token is None:
            self._token = desktop_settings().get(CU_TOKEN, "").strip()
        if not (self._token.isascii() and self._token.isprintable()):
            raise ValueError(f"{CU_TOKEN} has characters that a token cannot have")
        if self._token and url == self._base_url:  # where newer desktops take actions
            url = urllib.parse.urljoin(url, "computer-use")
        return _default_transport(url, payload, timeout, self._token)

    @property
    def base_url(self) -> str:
        """Return the validated loopback base URL."""
        return self._base_url

    def post(self, action: str, **params: Any) -> dict[str, Any]:
        """Dispatch a Computer Use API action and return the JSON response.

        Args:
            action: CU API action name (e.g. ``"screenshot"``, ``"key"``).
            **params: Additional JSON fields for the action payload.

        Returns:
            Parsed response dictionary.

        Raises:
            WindowAdapterError: On transport, connection, HTTP, or JSON decode failure.
            ObservationError: If the CU API returns a JSON payload containing ``"error"``.
        """
        payload: dict[str, Any] = {"action": action, **params}
        try:
            response = self._transport(self._base_url, payload, self._timeout)
        except (
            urllib.error.URLError,
            OSError,
            TimeoutError,
            json.JSONDecodeError,
            ValueError,
            TypeError,
        ) as exc:
            raise WindowAdapterError(
                exc,
                f"Selkies Computer Use API request failed for action '{action}': {exc}",
            ) from exc
        if not isinstance(response, dict):
            err = ValueError(
                f"CU API returned non-dict response for '{action}': {type(response).__name__}"
            )
            raise WindowAdapterError(err, str(err)) from err
        error_text = response.get("error")
        if error_text:
            raise ObservationError(
                backend="selkies-wayland",
                reason=f"cu_api_error: Selkies CU API action '{action}' returned error: {error_text}",
            )
        return response

    def screenshot(self) -> bytes:
        """Capture the full desktop as PNG bytes via ``{"action": "screenshot"}``.

        Returns:
            Raw PNG byte stream.

        Raises:
            WindowAdapterError: On transport failure or invalid base64 payload.
            ObservationError: If the CU API returns an error or omits ``"data"``.
        """
        response = self.post("screenshot")
        return _decode_png_field(response, "screenshot")

    def zoom(self, region: tuple[int, int, int, int]) -> bytes:
        """Capture a cropped desktop region as PNG bytes via ``{"action": "zoom"}``.

        Args:
            region: ``(x1, y1, x2, y2)`` screen rectangle in pixels.

        Returns:
            Raw PNG byte stream.
        """
        response = self.post("zoom", region=list(region))
        return _decode_png_field(response, "zoom")

    def record_status(self) -> dict[str, Any]:
        """Return what the desktop's own video recorder is doing."""
        return self._recorder("record_status", {})

    def record_start(self, path: str) -> dict[str, Any]:
        """Start recording the whole desktop as H.264 into an MP4 file. Needs no viewer."""
        return self._recorder("record_start", {"path": path})

    def record_stop(self) -> dict[str, Any]:
        """Finish the recording and close its file."""
        return self._recorder("record_stop", {})

    def _recorder(self, verb: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = urllib.parse.urljoin(self._base_url, verb)
        try:
            response = self._transport(url, payload, self._timeout)
        except (OSError, ValueError, TypeError) as exc:
            raise WindowAdapterError(exc, f"The desktop's recorder did not answer: {exc}") from exc
        if not isinstance(response, dict):
            err = ValueError(f"unexpected answer of type {type(response).__name__}")
            raise WindowAdapterError(err, f"The desktop's recorder did not answer: {err}") from err
        # The status keeps the error of the last recording. Only the other two report their own.
        if response.get("error") and verb != "record_status":
            err = ValueError(str(response["error"]))
            raise WindowAdapterError(err, f"The desktop's recorder refused: {err}") from err
        return response

    def cursor_position(self) -> tuple[int, int]:
        """Query the current pointer position on the desktop.

        Returns:
            ``(x, y)`` integer coordinates.
        """
        response = self.post("cursor_position")
        pos = response.get("position")
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            return int(pos[0]), int(pos[1])
        text = str(response.get("text", ""))
        match = _CURSOR_POS_RE.search(text)
        if match:
            return int(match.group(1)), int(match.group(2))
        raise ObservationError(
            backend="selkies-wayland",
            reason=f"invalid_cursor_position: Could not parse cursor_position response: {response!r}",
        )

    def mouse_move(self, x: int, y: int) -> dict[str, Any]:
        """Move the pointer to ``(x, y)``."""
        return self.post("mouse_move", coordinate=[int(x), int(y)])

    def key(self, text: str) -> dict[str, Any]:
        """Send a key press/release via the CU API ``key`` action."""
        return self.post("key", text=text)

    def hold_key(self, text: str, duration: float = 0.1) -> dict[str, Any]:
        """Hold a key for ``duration`` seconds via the CU API ``hold_key`` action."""
        return self.post("hold_key", text=text, duration=float(duration))

    def left_click(self, x: int, y: int) -> dict[str, Any]:
        """Left-click at ``(x, y)``."""
        return self.post("left_click", coordinate=[int(x), int(y)])

    def right_click(self, x: int, y: int) -> dict[str, Any]:
        """Right-click at ``(x, y)``."""
        return self.post("right_click", coordinate=[int(x), int(y)])

    def middle_click(self, x: int, y: int) -> dict[str, Any]:
        """Middle-click at ``(x, y)``."""
        return self.post("middle_click", coordinate=[int(x), int(y)])

    def double_click(self, x: int, y: int) -> dict[str, Any]:
        """Double-click at ``(x, y)``."""
        return self.post("double_click", coordinate=[int(x), int(y)])

    def left_mouse_down(self, x: int, y: int) -> dict[str, Any]:
        """Press left mouse button at ``(x, y)``."""
        return self.post("left_mouse_down", coordinate=[int(x), int(y)])

    def left_mouse_up(self, x: int, y: int) -> dict[str, Any]:
        """Release left mouse button at ``(x, y)``."""
        return self.post("left_mouse_up", coordinate=[int(x), int(y)])

    def scroll(self, x: int, y: int, direction: str, amount: int = 3) -> dict[str, Any]:
        """Scroll at ``(x, y)`` in ``direction`` by ``amount``."""
        return self.post(
            "scroll",
            coordinate=[int(x), int(y)],
            scroll_direction=direction,
            scroll_amount=int(amount),
        )

    def wait(self, duration: float) -> dict[str, Any]:
        """Ask the CU API to wait for ``duration`` seconds."""
        return self.post("wait", duration=float(duration))


def _decode_png_field(response: dict[str, Any], action: str) -> bytes:
    """Extract and base64-decode the ``data`` PNG field from a CU response."""
    encoded = response.get("data")
    if not isinstance(encoded, str) or not encoded:
        raise ObservationError(
            backend="selkies-wayland",
            reason=f"missing_image_data: Selkies CU API '{action}' response missing base64 'data' field",
        )
    try:
        return base64.b64decode(encoded)
    except (ValueError, TypeError) as exc:
        raise WindowAdapterError(
            exc,
            f"Selkies CU API '{action}' returned invalid base64 image data: {exc}",
        ) from exc
