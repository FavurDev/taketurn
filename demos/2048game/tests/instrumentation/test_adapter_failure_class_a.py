"""Class (a) adapter start-failure suite (Phase 3 Sprint 3 Task 3)."""

from __future__ import annotations

import importlib.util
import socket
from pathlib import Path


def _load_enablement_helpers():
    path = Path(__file__).resolve().parent / "test_enablement_default.py"
    spec = importlib.util.spec_from_file_location("_enablement_default_helpers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_helpers = _load_enablement_helpers()
SENTINEL_TOKEN = _helpers.SENTINEL_TOKEN
TIMEOUT = _helpers.TIMEOUT
parse_evidence = _helpers.parse_evidence
run_bootstrap = _helpers.run_bootstrap

DIAGNOSTIC_PREFIX = "favur2048: instrumentation "
FRAME_LIMIT = 5
FRAME_DELAY_MS = 300
FRAME_DELAY_ENV = "_FAVUR2048_BOOT_FRAME_DELAY_MS"
FRAME_LIMIT_ENV = "_FAVUR2048_BOOT_FRAME_LIMIT"
# Unreachable TTIC needs a wider window: loopback connect to a closed
# port can take ~2 s while 5 x 300 ms = 1.5 s. 12 x 300 ms ~= 3.6 s.
UNREACHABLE_FRAME_LIMIT = 12
SESSION_ID = "sess-1"


def _free_loopback_port() -> int:
    # Arrange
    sock = socket.socket()
    # Act
    try:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    finally:
        sock.close()
    # Assert
    return port


def _diagnostic_lines(stderr_text: str) -> list[str]:
    # Arrange / Act / Assert
    return [
        line
        for line in stderr_text.splitlines()
        if line.startswith(DIAGNOSTIC_PREFIX) and "TTIC_BRIDGE=started" not in line
    ]


def _frames_at_first_diagnostic(evidence: dict, stderr_text: str) -> int | None:
    # Arrange
    lines = stderr_text.splitlines()
    frames = evidence.get("stderr_line_frames", [])
    # Act
    if len(frames) != len(lines):
        return None
    for index, line in enumerate(lines):
        if line.startswith(DIAGNOSTIC_PREFIX) and "TTIC_BRIDGE=started" not in line:
            return frames[index]
    # Assert
    return None


def test_taken_mcp_port_emits_one_token_free_line_and_frames_advance() -> None:
    # Arrange
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    taken_port = holder.getsockname()[1]
    env_overrides = {
        "FAVUR2048_MCP": "1",
        "FAVUR2048_MCP_PORT": str(taken_port),
        FRAME_DELAY_ENV: str(FRAME_DELAY_MS),
    }
    try:
        # Act
        result = run_bootstrap(env_overrides, TIMEOUT)
        evidence = parse_evidence(result.stdout)
    finally:
        holder.close()
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert evidence["exit_code"] == 0
    lines = _diagnostic_lines(result.stderr)
    assert len(lines) == 1, f"stderr: {result.stderr!r}"
    assert (
        lines[0] == DIAGNOSTIC_PREFIX + "mcp unavailable: port " + str(taken_port) + " unavailable"
    )
    assert SENTINEL_TOKEN not in result.stderr
    assert SENTINEL_TOKEN not in result.stdout
    assert evidence["frames"] == FRAME_LIMIT
    at = _frames_at_first_diagnostic(evidence, result.stderr)
    assert at is not None, f"frames mismatch: {evidence['stderr_line_frames']!r}"
    assert at == 0
    assert evidence["frames"] > at


def test_unreachable_ttic_url_emits_one_token_free_line_and_frames_advance() -> None:
    # Arrange
    closed_port = _free_loopback_port()
    env_overrides = {
        "TAKETURN_ENABLED": "1",
        "TAKETURN_TTIC_URL": "ws://127.0.0.1:" + str(closed_port) + "/ttic",
        "TAKETURN_TTIC_TOKEN": SENTINEL_TOKEN,
        "TAKETURN_TTIC_SESSION": SESSION_ID,
        FRAME_DELAY_ENV: str(FRAME_DELAY_MS),
        FRAME_LIMIT_ENV: str(UNREACHABLE_FRAME_LIMIT),
    }
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert evidence["exit_code"] == 0
    lines = _diagnostic_lines(result.stderr)
    assert len(lines) == 1, f"stderr: {result.stderr!r}"
    assert lines[0].startswith(DIAGNOSTIC_PREFIX + "ttic unavailable: connect failed ("), lines[0]
    assert lines[0].endswith(")"), lines[0]
    assert SENTINEL_TOKEN not in result.stderr
    assert SENTINEL_TOKEN not in result.stdout
    assert evidence["frames"] == UNREACHABLE_FRAME_LIMIT
    at = _frames_at_first_diagnostic(evidence, result.stderr)
    assert (
        at is not None and at < UNREACHABLE_FRAME_LIMIT
    ), f"at={at!r} frames={evidence['stderr_line_frames']!r}"
    assert evidence["frames"] > at


def test_rejecting_ttic_listener_emits_one_token_free_line_and_frames_advance(
    ttic_listener_factory,
) -> None:
    # Arrange
    listener = ttic_listener_factory(
        "reject",
        expected_session_id=SESSION_ID,
        expected_token=SENTINEL_TOKEN,
        register_error_code=-32001,
    )
    env_overrides = {
        "TAKETURN_ENABLED": "1",
        "TAKETURN_TTIC_URL": listener.url,
        "TAKETURN_TTIC_TOKEN": SENTINEL_TOKEN,
        "TAKETURN_TTIC_SESSION": SESSION_ID,
        FRAME_DELAY_ENV: str(FRAME_DELAY_MS),
    }
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert evidence["exit_code"] == 0
    lines = _diagnostic_lines(result.stderr)
    assert len(lines) == 1, f"stderr: {result.stderr!r}"
    assert lines[0] == DIAGNOSTIC_PREFIX + "ttic unavailable: registration rejected (-32001)"
    assert SENTINEL_TOKEN not in result.stderr
    assert SENTINEL_TOKEN not in result.stdout
    assert len(listener.register_frames) >= 1
    assert listener.register_validations[0]["token_matches"] is True
    assert listener.register_validations[0]["session_matches"] is True
    assert evidence["frames"] == FRAME_LIMIT
    at = _frames_at_first_diagnostic(evidence, result.stderr)
    assert at is not None and at < FRAME_LIMIT, f"at={at!r}"
    assert evidence["frames"] > at
