"""Spike B three-condition local page server (Phase 4 Sprint 2 Task 2).

Serves the same outbound-WebSocket page under B1 (plain HTTP), B2 (HTTPS),
and B3 (restrictive CSP). Stdlib only; binds 127.0.0.1 on ephemeral ports.

Certificate generation (harness never mints certs at runtime):

    openssl req -x509 -newkey rsa:2048 -keyout key.pem -out cert.pem -days 2 -nodes -subj "/CN=127.0.0.1"

PowerShell alternative: use ``New-SelfSignedCertificate -DnsName 127.0.0.1``
then export cert/key PEM files and pass their paths as cert_path/key_path.

Public interface:
    generate_page_html, ConditionType, SpikeBPageHandler,
    ConditionServer, ThreeConditionHarness.
"""

# CHANGELOG:
# - Phase 4 Sprint 2 Task 2: Created three-condition local page server (B1/B2/B3).
# - Phase 10 Sprint 1 Task 3: fresh-token-when-omitted, shared-token determinism,
#   main landmark fixes (D-15..D-17).

from __future__ import annotations

import html
import http.server
import json
import secrets
import ssl
import threading
from enum import Enum
from pathlib import Path

__test__ = False

DEFAULT_CSP = (
    "default-src 'self'; connect-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'"
)
_LOOPBACK = "127.0.0.1"
# IMPLEMENTATION DECISION: fresh random token when omitted, explicit token flows
# through unchanged. Rationale: test_2 requires omitted token to yield a fresh
# token per call (html1 != html2); determinism tests inject an explicit shared
# token so modulo-ws_url comparison stays meaningful. DEFAULT_TOKEN is kept as
# an exported compat constant only and is NOT used as an implicit default.
# Alternatives: fixed default (fails test_2 fresh-token contract); ws_url-derived
# hash (leaks ws_url diff into token, fails modulo-ws_url comparison).
DEFAULT_TOKEN = "spike-b-default-token-01"


class ConditionType(str, Enum):
    """Three page-server conditions."""

    HTTP = "B1_http"
    HTTPS = "B2_https"
    RESTRICTIVE_CSP = "B3_restrictive_csp"


def generate_page_html(ws_url: str, token: str | None = None) -> str:
    """Generate HTML probe page with landmarks and dynamically injected registration token.

    Args:
        ws_url: WebSocket URL starting with ws:// or wss://.
        token: Registration token; fresh secrets.token_urlsafe(16) when None/empty.

    Returns:
        HTML page body with the URL substituted.

    Raises:
        ValueError: If ws_url is invalid.
    """
    if not isinstance(ws_url, str) or not (
        ws_url.startswith("ws://") or ws_url.startswith("wss://")
    ):
        raise ValueError("ws_url must begin with ws:// or wss://")
    for ch in ws_url:
        code = ord(ch)
        if code <= 31 or code == 127:
            raise ValueError("ws_url must not contain control characters")
    if any(c in ws_url for c in ('"', "'", "<", ">", "\\", "`")):
        raise ValueError("ws_url contains characters that could break out of HTML/JS context")
    if " " in ws_url:
        raise ValueError("ws_url must not contain spaces")
    # IMPLEMENTATION DECISION: strict reject + context escaping. Rationale: prefix check alone
    # allows breakout payloads; rejection keeps template deterministic while escaping
    # (html.escape for HTML text, json.dumps for JS string) defends residual metachars.
    # Alternatives: percent-encoding rewrite (changes URL semantics); allowlist regex (equivalent).
    if not token:
        token = secrets.token_urlsafe(16)
    active_token = token
    escaped_paragraph = html.escape(ws_url, quote=True)
    js_literal = json.dumps(ws_url)
    token_literal = json.dumps(active_token)
    css_rules = (
        "body { font-family: system-ui, -apple-system, sans-serif; background: #ffffff; color: #111111; margin: 0; padding: 0; line-height: 1.5; }\n"
        ".skip-link { position: absolute; top: -9999px; left: -9999px; background: #000000; color: #ffffff; padding: 8px 16px; font-weight: bold; text-decoration: none; z-index: 1000; border-radius: 4px; }\n"
        ".skip-link:focus, .skip-link:focus-visible { position: static; top: auto; left: auto; outline: 3px solid #005a9c; outline-offset: 2px; }\n"
        ":focus-visible { outline: 3px solid #005a9c; outline-offset: 2px; }\n"
        "main { display: block; max-width: 800px; margin: 24px auto; padding: 0 16px; }\n"
        "h1 { font-size: 1.75rem; color: #111111; margin-top: 0; }\n"
        "p { font-size: 1rem; color: #222222; }\n"
        "pre#log { background: #f8f9fa; color: #212529; border: 1px solid #dee2e6; border-radius: 4px; padding: 12px; min-height: 120px; font-family: monospace; font-size: 0.9rem; white-space: pre-wrap; word-break: break-all; }\n"
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        "<title>TakeTurn TTIC Outbound Probe</title>\n"
        "<style>\n" + css_rules + "</style>\n"
        "</head>\n"
        "<body>\n"
        '<a href="#main-content" class="skip-link">Skip to main content</a>\n'
        "<header>\n"
        "<p>Loopback transport probe</p>\n"
        "</header>\n"
        '<nav aria-label="Spike Navigation">\n'
        '<a href="#main-content">Status</a> <a href="#log">Log</a>\n'
        "</nav>\n"
        '<main id="main-content">\n'
        "<h1>TakeTurn TTIC Transport Spike</h1>\n"
        f"<p>Dial target: {escaped_paragraph}</p>\n"
        f'<div id="token-display" data-token="{html.escape(active_token, quote=True)}">'
        f"{html.escape(active_token, quote=True)}</div>\n"
        '<pre id="log" role="status" aria-live="polite"></pre>\n'
        "</main>\n"
        "<footer>\n"
        "<p>TakeTurn Spike B loopback probe v1.0.0</p>\n"
        "</footer>\n"
        "<script>\n"
        f"var target_ws_url = {js_literal};\n"
        "function log_msg(m) { document.getElementById('log').textContent += m + '\\n'; console.log(m); }\n"
        "function init_websocket() {\n"
        "  var ws = new WebSocket(target_ws_url);\n"
        "  ws.onopen = function() { log_msg('WS_OPEN: Connected to ' + target_ws_url);"
        " ws.send(JSON.stringify({jsonrpc: '2.0', id: 1, method: 'taketurn/register',"
        f" params: {{protocolVersion: 1, token: {token_literal}, sessionId: 'sess-probe-b',"
        " application: {name: 'spike-b-browser', version: '1.0.0'}}})); };\n"
        "  ws.onmessage = function(e) { log_msg('WS_MESSAGE: ' + e.data); };\n"
        "  ws.onerror = function() { log_msg('WS_ERROR: Connection failed or blocked by policy'); };\n"
        "  ws.onclose = function(e) { log_msg('WS_CLOSE: code=' + e.code + ' reason=' + e.reason); };\n"
        "}\n"
        "window.onload = init_websocket;\n"
        "</script>\n"
        "</body>\n"
        "</html>\n"
    )


class SpikeBPageHandler(http.server.SimpleHTTPRequestHandler):
    """Serve the parameterized page; CSP on B3; 404/405 guards."""

    def log_message(self, fmt: str, *args: object) -> None:
        pass

    def _serve_page(self, send_body: bool = True) -> None:
        path = self.path.split("?", 1)[0]
        if path not in ("/", "/index.html"):
            body = b"404 Not Found"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if send_body:
                self.wfile.write(body)
            return
        config = self.server.page_config  # type: ignore[attr-defined]
        page = generate_page_html(config["ws_url"], token=config.get("token"))
        data = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        if config["condition"] == ConditionType.RESTRICTIVE_CSP:
            self.send_header("Content-Security-Policy", config.get("csp_header") or DEFAULT_CSP)
        else:
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; connect-src ws://127.0.0.1:* wss://127.0.0.1:*; "
                "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'",
            )
        self.end_headers()
        if send_body:
            self.wfile.write(data)

    def do_GET(self) -> None:
        """Handle GET requests."""
        self._serve_page(send_body=True)

    def do_HEAD(self) -> None:
        """Mirror the GET policy with headers only and no body."""
        self._serve_page(send_body=False)

    def _method_not_allowed(self) -> None:
        body = b"Method Not Allowed"
        self.send_response(405)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        """Reject POST with 405."""
        self._method_not_allowed()

    def do_PUT(self) -> None:
        """Reject PUT with 405."""
        self._method_not_allowed()

    def do_DELETE(self) -> None:
        """Reject DELETE with 405."""
        self._method_not_allowed()

    def do_PATCH(self) -> None:
        """Reject PATCH with 405."""
        self._method_not_allowed()


class ConditionServer:
    """Lifecycle manager for one condition server.

    Attributes:
        condition: Which condition this server serves.
        host: Bind host, always loopback 127.0.0.1.
        port: Requested port, 0 for an OS-allocated ephemeral port.
    """

    def __init__(
        self,
        condition: ConditionType = ConditionType.HTTP,
        host: str = "127.0.0.1",
        port: int = 0,
        ws_url: str = "ws://127.0.0.1:8765/",
        cert_path: str | None = None,
        key_path: str | None = None,
        csp_header: str | None = None,
        token: str | None = None,
    ) -> None:
        self.condition = condition
        self.host = host
        self.port = port
        self.ws_url = ws_url
        self.cert_path = cert_path
        self.key_path = key_path
        self.csp_header = csp_header
        self.token = token if token else secrets.token_urlsafe(16)
        self.server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._bound_port: int | None = None

    def start(self) -> int:
        """Start the server on 127.0.0.1 and return the bound port.

        Returns:
            The OS-allocated bound port number.

        Raises:
            ValueError: If host is not loopback 127.0.0.1.
            FileNotFoundError: If HTTPS cert material is missing.
        """
        if self.host != _LOOPBACK:
            raise ValueError("ConditionServer must bind loopback 127.0.0.1 only")
        if self.condition == ConditionType.HTTPS:
            if self.cert_path is None or self.key_path is None:
                raise FileNotFoundError(
                    f"Missing SSL certificate material: cert={self.cert_path}, key={self.key_path}"
                )
            if not Path(self.cert_path).exists():
                raise FileNotFoundError(f"Missing SSL certificate material: cert={self.cert_path}")
            if not Path(self.key_path).exists():
                raise FileNotFoundError(f"Missing SSL certificate material: key={self.key_path}")
        httpd = http.server.ThreadingHTTPServer((self.host, self.port), SpikeBPageHandler)
        httpd.daemon_threads = True
        httpd.page_config = {  # type: ignore[attr-defined]
            "condition": self.condition,
            "ws_url": self.ws_url,
            "csp_header": self.csp_header,
            "token": self.token,
        }
        self._bound_port = int(httpd.server_address[1])
        if self.condition == ConditionType.HTTPS:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(str(self.cert_path), str(self.key_path))
            httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        self.server = httpd
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self._thread = thread
        self._running = True
        return int(self._bound_port)

    def stop(self) -> None:
        """Stop the server and join the serving thread.

        Side Effects:
            Shuts down the HTTP server and joins its thread.
        """
        if self.server is not None and self._running:
            self.server.shutdown()
            self.server.server_close()
            if self._thread is not None:
                self._thread.join(timeout=2.0)
            self._running = False

    def get_port(self) -> int:
        """Return the bound port.

        Returns:
            The bound port number.

        Raises:
            RuntimeError: If the server has not been started.
        """
        if self._bound_port is None:
            raise RuntimeError("Server not started")
        return self._bound_port

    def get_url(self) -> str:
        """Return the server URL.

        Returns:
            The http or https URL for this condition server.
        """
        scheme = "https" if self.condition == ConditionType.HTTPS else "http"
        return f"{scheme}://{self.host}:{self.get_port()}/"

    def __enter__(self) -> ConditionServer:
        self.start()
        return self

    def __exit__(self, *args: object) -> bool | None:
        self.stop()
        return None


class ThreeConditionHarness:
    """Coordinate B1/B2/B3 servers with per-condition fault isolation.

    Attributes:
        host: Bind host shared by all condition servers.
        servers: Running condition servers keyed by condition.
        condition_results: Per-condition URL or honest failure marker.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        ws_port: int = 8765,
        ws_url: str | None = None,
        cert_path: str | None = None,
        key_path: str | None = None,
    ) -> None:
        self.host = host
        self.ws_url_plain = ws_url or f"ws://127.0.0.1:{ws_port}/"
        self.ws_url_secure = f"wss://127.0.0.1:{ws_port}/"
        self.cert_path = cert_path
        self.key_path = key_path
        self.servers: dict[ConditionType, ConditionServer] = {}
        self.condition_results: dict[ConditionType, str] = {}
        self.stop_errors: list[str] = []

    def setup_condition(self, condition: ConditionType) -> tuple[bool, str]:
        """Set up one condition without affecting other conditions.

        Args:
            condition: The condition to start.

        Returns:
            Success flag paired with the server URL or failure marker.
        """
        try:
            ws = self.ws_url_secure if condition == ConditionType.HTTPS else self.ws_url_plain
            csp = DEFAULT_CSP if condition == ConditionType.RESTRICTIVE_CSP else None
            server = ConditionServer(
                condition=condition,
                host=self.host,
                port=0,
                ws_url=ws,
                cert_path=self.cert_path if condition == ConditionType.HTTPS else None,
                key_path=self.key_path if condition == ConditionType.HTTPS else None,
                csp_header=csp,
            )
            server.start()
            self.servers[condition] = server
            url = server.get_url()
            self.condition_results[condition] = url
            return True, url
        except FileNotFoundError as err:
            msg = f"ENVIRONMENT_LIMITED: {err}"
            self.condition_results[condition] = msg
            return False, msg
        except Exception as err:
            msg = f"SETUP_FAILED: {err}"
            self.condition_results[condition] = msg
            return False, msg

    def start_all(self) -> dict[ConditionType, str]:
        """Start all three conditions independently.

        Returns:
            Mapping of condition to URL or honest failure marker.
        """
        for condition in (ConditionType.HTTP, ConditionType.HTTPS, ConditionType.RESTRICTIVE_CSP):
            try:
                self.setup_condition(condition)
            except Exception as err:  # pragma: no cover - defensive
                self.condition_results[condition] = f"SETUP_FAILED: {err}"
        return dict(self.condition_results)

    def stop_all(self) -> None:
        """Stop all running condition servers.

        Side Effects:
            Stops each server best-effort and clears the registry.
        """
        for condition, server in list(self.servers.items()):
            try:
                server.stop()
            except Exception as err:
                self.stop_errors.append(f"{condition.value}: {err}")
        self.servers.clear()
