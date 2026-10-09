"""Green-phase headless binding suite for Spike B page server (Phase 4 Sprint 2 Task 2).

Covers the blueprint Test Case Specifications (TEST 1..10) plus B1/B2
serving checks. Headless, deterministic, AAA-structured; stdlib only.
"""

from __future__ import annotations

import ast
import errno
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import pytest

from probes.spikes.spike_b_page_server import (
    DEFAULT_CSP,
    ConditionServer,
    ConditionType,
    ThreeConditionHarness,
    generate_page_html,
)

MODULE_PATH = Path("probes/spikes/spike_b_page_server.py")
BANNED = {"aiohttp", "flask", "fastapi", "uvicorn", "requests", "twisted", "websockets"}


def test_page_server_serves_identical_body_modulo_ws_url() -> None:
    # Arrange
    ws_url_a = "ws://127.0.0.1:9001/ws"
    ws_url_b = "ws://127.0.0.1:9002/ws"
    shared_token = "d15-shared-determinism-token"
    # Act
    html_a = generate_page_html(ws_url_a, token=shared_token)
    html_b = generate_page_html(ws_url_b, token=shared_token)
    # Assert
    assert html_a != html_b
    assert html_a.replace(ws_url_a, "") == html_b.replace(ws_url_b, "")
    assert "WebSocket" in html_a and "WebSocket" in html_b


def test_b1_plain_http_serves_page_200() -> None:
    # Arrange
    server = ConditionServer(
        condition=ConditionType.HTTP, host="127.0.0.1", port=0, ws_url="ws://127.0.0.1:8765/"
    )
    server.start()
    # Act
    try:
        with urllib.request.urlopen(server.get_url()) as resp:
            status, body = resp.status, resp.read().decode("utf-8")
    finally:
        server.stop()
    # Assert
    assert status == 200
    assert "TakeTurn TTIC Transport Spike" in body


def _is_aborted_loopback_error(exc: BaseException) -> bool:
    """Return True only for transient loopback aborts (WinError 10053 class)."""
    if isinstance(exc, ConnectionAbortedError):
        return True
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, ConnectionAbortedError):
        return True
    winerror = getattr(exc, "winerror", None)
    if winerror == 10053:
        return True
    reason = getattr(exc, "reason", None)
    if getattr(reason, "winerror", None) == 10053:
        return True
    err_no = getattr(exc, "errno", None)
    if err_no in (errno.WSAECONNABORTED if hasattr(errno, "WSAECONNABORTED") else 10053,):
        return True
    return False


def _connect_tls_with_retry(
    host: str, port: int, ctx: ssl.SSLContext, max_attempts: int = 3
) -> ssl.SSLSocket:
    """Connect+TLS-wrap with bounded retry on transient loopback aborts only."""
    last: BaseException | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            raw = socket.create_connection((host, port))
            return ctx.wrap_socket(raw, server_hostname=host)
        except (ConnectionAbortedError, urllib.error.URLError) as exc:
            if not _is_aborted_loopback_error(exc):
                raise
            last = exc
            if attempt == max_attempts:
                raise
            time.sleep(0.05)
    assert last is not None
    raise last


def _generate_self_signed_cert(tmp: Path) -> tuple[str, str]:
    cert = tmp / "cert.pem"
    key = tmp / "key.pem"
    result = subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "2",
            "-nodes",
            "-subj",
            "/CN=127.0.0.1",
        ],
        capture_output=True,
        timeout=60,
    )
    if result.returncode != 0 or not cert.exists() or not key.exists():
        pytest.skip("openssl unavailable for ephemeral cert generation")
    return str(cert), str(key)


def test_b2_https_serves_page_over_tls(tmp_path: Path) -> None:
    # Arrange
    cert_path, key_path = _generate_self_signed_cert(tmp_path)
    server = ConditionServer(
        condition=ConditionType.HTTPS,
        host="127.0.0.1",
        port=0,
        ws_url="wss://127.0.0.1:8765/",
        cert_path=cert_path,
        key_path=key_path,
    )
    server.start()
    # Act
    try:
        url = server.get_url()
        assert server.server is not None
        assert isinstance(server.server.socket, ssl.SSLSocket)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with _connect_tls_with_retry("127.0.0.1", server.get_port(), ctx) as tls:
            tls.sendall(b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
            raw = b""
            while True:
                chunk = tls.recv(65536)
                if not chunk:
                    break
                raw += chunk
        with pytest.raises(Exception):
            with socket.create_connection(("127.0.0.1", server.get_port()), timeout=5) as plain:
                plain.settimeout(5)
                plain.sendall(b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
                plain.recv(65536)
    finally:
        server.stop()
    # Assert
    assert url.startswith("https://127.0.0.1:")
    assert b"TakeTurn TTIC Transport Spike" in raw


def test_b2_https_none_cert_raises_honest_error() -> None:
    # Arrange
    server = ConditionServer(
        condition=ConditionType.HTTPS, host="127.0.0.1", port=0, ws_url="wss://127.0.0.1:8765/"
    )
    # Act
    with pytest.raises(FileNotFoundError, match="Missing SSL certificate material"):
        server.start()
    # Assert (via pytest.raises match; no silent plain-HTTP fallback)
    assert server.server is None


def test_csp_header_value_matches_restrictive_connect_src() -> None:
    # Arrange
    server = ConditionServer(
        condition=ConditionType.RESTRICTIVE_CSP,
        host="127.0.0.1",
        port=0,
        ws_url="ws://127.0.0.1:8765/",
    )
    server.start()
    # Act
    try:
        with urllib.request.urlopen(server.get_url()) as resp:
            headers = resp.headers
    finally:
        server.stop()
    # Assert
    csp = headers.get("Content-Security-Policy")
    assert csp is not None
    assert "connect-src 'none'" in csp
    assert "default-src 'self'" in csp


def test_condition_setup_fault_isolation() -> None:
    # Arrange
    harness = ThreeConditionHarness(host="127.0.0.1")
    real_start = ConditionServer.start

    def _flaky(self: ConditionServer) -> int:
        if getattr(self, "condition", None) == ConditionType.HTTPS:
            raise RuntimeError("Injected TLS failure")
        return real_start(self)

    # Act
    with mock.patch.object(ConditionServer, "start", _flaky):
        results = harness.start_all()
    harness.stop_all()
    # Assert
    assert results[ConditionType.HTTP].startswith("http://")
    assert results[ConditionType.RESTRICTIVE_CSP].startswith("http://")
    assert "Injected TLS failure" in results[ConditionType.HTTPS]


def test_loopback_bind_source_check() -> None:
    # Arrange
    source = MODULE_PATH.read_text(encoding="utf-8")
    server = ConditionServer(
        condition=ConditionType.HTTP, host="127.0.0.1", port=0, ws_url="ws://127.0.0.1:8765/"
    )
    # Act
    server.start()
    try:
        assert server.server is not None
        host = str(server.server.server_address[0])
        port = int(server.server.server_address[1])
    finally:
        server.stop()
    # Assert
    assert host == "127.0.0.1"
    assert port > 0
    assert "127.0.0.1" in source
    assert "0.0.0.0" not in source


def test_stdlib_only_imports() -> None:
    # Arrange
    source = MODULE_PATH.read_text(encoding="utf-8")
    # Act
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    # Assert
    assert not (imported & BANNED), f"Banned imports found: {imported & BANNED}"


def test_harness_module_not_pytest_collected() -> None:
    # Arrange
    source = MODULE_PATH.read_text(encoding="utf-8")
    name = MODULE_PATH.name
    # Act
    collected = name.startswith("test_") or name.endswith("_test.py")
    under_tests = "tests" in MODULE_PATH.parts
    tree = ast.parse(source)
    test_flags = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
        and target.id == "__test__"
        and isinstance(node.value, ast.Constant)
        and node.value.value is False
    ]
    collectable = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and (node.name.startswith("test_") or node.name.startswith("Test"))
    ]
    # Assert
    assert not collected
    assert not under_tests
    assert test_flags, "__test__ = False guard missing"
    assert collectable == [], f"Collectable names found: {collectable}"


def test_handler_method_not_allowed_on_post() -> None:
    # Arrange
    server = ConditionServer(
        condition=ConditionType.HTTP, host="127.0.0.1", port=0, ws_url="ws://127.0.0.1:8765/"
    )
    server.start()
    req = urllib.request.Request(server.get_url(), data=b"payload", method="POST")
    # Act
    try:
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(req)
    finally:
        server.stop()
    # Assert
    assert excinfo.value.code == 405


def test_handler_not_found_on_unknown_path() -> None:
    # Arrange
    server = ConditionServer(
        condition=ConditionType.HTTP, host="127.0.0.1", port=0, ws_url="ws://127.0.0.1:8765/"
    )
    server.start()
    # Act
    try:
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(server.get_url() + "/nonexistent")
    finally:
        server.stop()
    # Assert
    assert excinfo.value.code == 404


def test_html_generation_rejects_invalid_ws_url() -> None:
    # Arrange
    invalid_url = "http://127.0.0.1:8000"
    # Act
    with pytest.raises(ValueError, match="ws_url must begin with ws:// or wss://"):
        generate_page_html(invalid_url)
    # Assert (via pytest.raises match)


def test_https_missing_cert_honest_limited_failure() -> None:
    # Arrange
    server = ConditionServer(
        condition=ConditionType.HTTPS,
        host="127.0.0.1",
        port=0,
        ws_url="wss://127.0.0.1:8765/",
        cert_path="nonexistent.pem",
        key_path="nonexistent.key",
    )
    # Act
    with pytest.raises(FileNotFoundError, match="nonexistent.pem"):
        server.start()
    # Assert (via pytest.raises match)


def test_html_contains_lang_attribute() -> None:
    # Arrange
    ws_url = "ws://127.0.0.1:8765/"
    # Act
    result_html = generate_page_html(ws_url)
    # Assert
    assert '<html lang="en">' in result_html


def test_html_contains_skip_link_and_main_landmark() -> None:
    # Arrange
    ws_url = "ws://127.0.0.1:8765/"
    # Act
    result_html = generate_page_html(ws_url)
    # Assert
    assert '<a href="#main-content" class="skip-link">Skip to main content</a>' in result_html
    assert '<main id="main-content">' in result_html
    assert "</main>" in result_html
    skip_idx = result_html.index('<a href="#main-content"')
    main_idx = result_html.index('<main id="main-content">')
    end_idx = result_html.index("</main>")
    assert skip_idx < main_idx
    for marker in ("<h1>", "<p>Dial target:", '<pre id="log"'):
        marker_idx = result_html.index(marker)
        assert main_idx < marker_idx < end_idx, f"{marker} not inside main landmark"


def test_html_log_has_aria_live_polite_status() -> None:
    # Arrange
    ws_url = "ws://127.0.0.1:8765/"
    # Act
    result_html = generate_page_html(ws_url)
    # Assert
    assert 'role="status"' in result_html
    assert 'aria-live="polite"' in result_html
    assert '<pre id="log" role="status" aria-live="polite"></pre>' in result_html


def test_html_contains_focus_visible_contrast_css() -> None:
    # Arrange
    ws_url = "ws://127.0.0.1:8765/"
    # Act
    result_html = generate_page_html(ws_url)
    # Assert
    assert "<style>" in result_html
    assert "</style>" in result_html
    assert ":focus-visible" in result_html
    assert "#005a9c" in result_html
    assert ".skip-link:focus" in result_html
    assert "position: static" in result_html
    assert "#111111" in result_html or "#222222" in result_html


def test_default_csp_includes_style_src_unsafe_inline() -> None:
    # Arrange
    csp = DEFAULT_CSP
    # Act
    _ = csp
    # Assert
    assert "style-src 'unsafe-inline'" in csp
    assert "connect-src 'none'" in csp
    assert "default-src 'self'" in csp


def test_html_generation_rejects_hostile_ws_url() -> None:
    # Arrange
    hostile = [
        'ws://127.0.0.1:8765/"<script>',
        "http://127.0.0.1",
        "ws://127.0.0.1\n",
        "ws://127.0.0.1/ ",
    ]
    benign = "ws://127.0.0.1:8765/"
    # Act
    results = []
    for payload in hostile:
        try:
            generate_page_html(payload)
            results.append(False)
        except ValueError:
            results.append(True)
    benign_html = generate_page_html(benign)
    # Assert
    assert all(results), "hostile payload must raise ValueError"
    assert benign in benign_html or "ws://127.0.0.1:8765/" in benign_html
    assert "var target_ws_url" in benign_html
