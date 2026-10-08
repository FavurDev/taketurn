"""Headless red-phase conditions suite for the Spike B page server."""

from __future__ import annotations

import ast
import http.client
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from probes.spikes import spike_b_page_server as ps

REPO_ROOT = Path(__file__).resolve().parents[2]
PROBE_SOURCE = REPO_ROOT / "probes" / "spikes" / "spike_b_page_server.py"


def _get(url: str, timeout: float = 5.0) -> tuple[bytes, Any]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body: bytes = resp.read()
        return body, resp


def _server_host_port(server: ps.ConditionServer) -> tuple[str, int]:
    raw: Any = server.server.server_address  # type: ignore[union-attr]
    return str(raw[0]), int(raw[1])


def _response_header(resp: Any, name: str) -> str | None:
    headers: http.client.HTTPMessage = resp.headers
    value: str | None = headers.get(name)
    return value


def test_page_server_serves_identical_body_modulo_ws_url() -> None:
    # Arrange
    ws_a = "ws://127.0.0.1:9001/"
    ws_b = "ws://127.0.0.1:9002/"
    shared_token = "d15-shared-determinism-token"
    # Act
    html_a = ps.generate_page_html(ws_a, token=shared_token)
    html_b = ps.generate_page_html(ws_b, token=shared_token)
    srv_a = ps.ConditionServer(condition=ps.ConditionType.HTTP, ws_url=ws_a, token=shared_token)
    srv_b = ps.ConditionServer(
        condition=ps.ConditionType.RESTRICTIVE_CSP, ws_url=ws_b, token=shared_token
    )
    try:
        srv_a.start()
        srv_b.start()
        body_a, _ = _get(srv_a.get_url())
        body_b, _ = _get(srv_b.get_url())
    finally:
        srv_a.stop()
        srv_b.stop()
    # Assert
    assert html_a != html_b
    assert html_a.replace(ws_a, "") == html_b.replace(ws_b, "")
    assert "new WebSocket" in html_a and "new WebSocket" in html_b
    assert body_a.decode("utf-8").replace(ws_a, "") == body_b.decode("utf-8").replace(ws_b, "")


def test_csp_header_value_matches_restrictive_connect_src() -> None:
    # Arrange
    server = ps.ConditionServer(
        condition=ps.ConditionType.RESTRICTIVE_CSP, ws_url="ws://127.0.0.1:8765/"
    )
    # Act
    try:
        server.start()
        _, resp = _get(server.get_url())
        csp = _response_header(resp, "Content-Security-Policy")
    finally:
        server.stop()
    # Assert
    assert csp is not None
    assert "connect-src 'none'" in csp
    assert "default-src 'self'" in csp


def test_condition_setup_fault_isolation() -> None:
    # Arrange
    harness = ps.ThreeConditionHarness(host="127.0.0.1", ws_port=8765)
    real_start = ps.ConditionServer.start

    def _flaky(self: ps.ConditionServer) -> int:
        if self.condition == ps.ConditionType.HTTPS:
            raise RuntimeError("Injected TLS failure")
        return real_start(self)

    # Act
    with mock.patch.object(ps.ConditionServer, "start", _flaky):
        results = harness.start_all()
    try:
        http_url = harness.servers[ps.ConditionType.HTTP].get_url()
        csp_url = harness.servers[ps.ConditionType.RESTRICTIVE_CSP].get_url()
    finally:
        harness.stop_all()
    # Assert
    assert http_url.startswith("http://127.0.0.1:")
    assert csp_url.startswith("http://127.0.0.1:")
    assert "Injected TLS failure" in results[ps.ConditionType.HTTPS]


def test_loopback_bind_source_check() -> None:
    # Arrange
    source = PROBE_SOURCE.read_text(encoding="utf-8")
    server = ps.ConditionServer(condition=ps.ConditionType.HTTP, ws_url="ws://127.0.0.1:8765/")
    # Act
    try:
        server.start()
        host, port = _server_host_port(server)
    finally:
        server.stop()
    # Assert
    assert host == "127.0.0.1"
    assert port > 0
    assert "127.0.0.1" in source
    assert "0.0.0.0" not in source
    with pytest.raises(ValueError):
        ps.ConditionServer(condition=ps.ConditionType.HTTP, host="0.0.0.0").start()


def test_stdlib_only_imports() -> None:
    # Arrange
    source = PROBE_SOURCE.read_text(encoding="utf-8")
    # Act
    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module.split(".")[0])
    # Assert
    banned = {"aiohttp", "flask", "fastapi", "uvicorn", "requests", "twisted", "websockets"}
    assert not (names & banned)


def test_harness_module_not_pytest_collected() -> None:
    # Arrange
    name = "probes/spikes/spike_b_page_server.py"
    # Act
    collected = getattr(ps, "__test__", True)
    # Assert
    assert not name.startswith("test_") and not name.endswith("_test.py")
    assert "/tests/" not in name.replace("\\", "/")
    assert collected is False
    assert Path(name).name == "spike_b_page_server.py"


def test_head_mirrors_get_policy_without_body() -> None:
    # Arrange
    server = ps.ConditionServer(condition=ps.ConditionType.HTTP, ws_url="ws://127.0.0.1:8765/")
    # Act
    try:
        server.start()
        get_body, get_resp = _get(server.get_url())
        head_req = urllib.request.Request(server.get_url(), method="HEAD")
        with urllib.request.urlopen(head_req, timeout=5.0) as head_resp:
            head_body: bytes = head_resp.read()
            head_status: int = head_resp.status
            get_length = get_resp.headers.get("Content-Length")
            head_length = head_resp.headers.get("Content-Length")
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(server.get_url() + "nonexistent", timeout=5.0)
        head_404_req = urllib.request.Request(server.get_url() + "nonexistent", method="HEAD")
        with pytest.raises(urllib.error.HTTPError) as head_404:
            urllib.request.urlopen(head_404_req, timeout=5.0)
        head_404_body: bytes = head_404.value.read()
    finally:
        server.stop()
    # Assert
    assert head_status == 200
    assert head_body == b""
    assert get_length == head_length == str(len(get_body))
    assert excinfo.value.code == 404
    assert head_404.value.code == 404
    assert head_404_body == b""


def test_html_generation_rejects_hostile_ws_url() -> None:
    # Arrange
    hostile = 'ws://127.0.0.1:8765/"<script>alert(1)</script>'
    hostile_js = "ws://127.0.0.1:8765/'; alert(1); var x='"
    benign = "ws://127.0.0.1:8765/"
    # Act
    with pytest.raises(ValueError):
        ps.generate_page_html(hostile)
    with pytest.raises(ValueError):
        ps.generate_page_html(hostile_js)
    with pytest.raises(ValueError):
        ps.generate_page_html("ws://127.0.0.1:8765/\nInjected")
    rendered = ps.generate_page_html(benign)
    # Assert
    assert benign in rendered
    assert "<script>alert" not in rendered.replace("<script>\n", "").replace("</script>", "")


def test_stop_all_collects_stop_errors() -> None:
    # Arrange
    harness = ps.ThreeConditionHarness(host="127.0.0.1", ws_port=8765)
    harness.start_all()
    expected = len(harness.servers)
    assert expected > 0
    real_stop = ps.ConditionServer.stop

    def _boom(self: ps.ConditionServer) -> None:
        raise RuntimeError("Injected stop failure")

    # Act
    with mock.patch.object(ps.ConditionServer, "stop", _boom):
        harness.stop_all()
    # Assert
    assert len(harness.stop_errors) == expected
    assert all("Injected stop failure" in msg for msg in harness.stop_errors)
    assert harness.servers == {}
    assert real_stop is not None


def test_handler_method_not_allowed_on_post() -> None:
    # Arrange
    server = ps.ConditionServer(condition=ps.ConditionType.HTTP, ws_url="ws://127.0.0.1:8765/")
    # Act
    try:
        server.start()
        req = urllib.request.Request(server.get_url(), data=b"payload", method="POST")
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(req, timeout=5.0)
    finally:
        server.stop()
    # Assert
    assert excinfo.value.code == 405


def test_handler_not_found_on_unknown_path() -> None:
    # Arrange
    server = ps.ConditionServer(condition=ps.ConditionType.HTTP, ws_url="ws://127.0.0.1:8765/")
    # Act
    try:
        server.start()
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(server.get_url() + "nonexistent", timeout=5.0)
    finally:
        server.stop()
    # Assert
    assert excinfo.value.code == 404


def test_html_generation_rejects_invalid_ws_url() -> None:
    # Arrange
    invalid_url = "http://127.0.0.1:8000"
    # Act
    with pytest.raises(ValueError) as excinfo:
        ps.generate_page_html(invalid_url)
    # Assert
    assert "ws_url must begin with ws:// or wss://" in str(excinfo.value)


def test_https_missing_cert_honest_limited_failure() -> None:
    # Arrange
    server = ps.ConditionServer(
        condition=ps.ConditionType.HTTPS,
        ws_url="wss://127.0.0.1:8765/",
        cert_path="nonexistent.pem",
        key_path="nonexistent.key",
    )
    # Act
    with pytest.raises(FileNotFoundError) as excinfo:
        server.start()
    harness = ps.ThreeConditionHarness(host="127.0.0.1", ws_port=8765)
    results = harness.start_all()
    try:
        http_ok = ps.ConditionType.HTTP in harness.servers
        csp_ok = ps.ConditionType.RESTRICTIVE_CSP in harness.servers
    finally:
        harness.stop_all()
    # Assert
    assert "nonexistent.pem" in str(excinfo.value)
    assert "ENVIRONMENT_LIMITED" in results[ps.ConditionType.HTTPS]
    assert http_ok and csp_ok
