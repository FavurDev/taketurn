"""Sub-suite 3: default-launch zero-socket proof via subprocess bootstrap.

Headless integration suite; launches _socket_audit_boot.py in a child
interpreter with bounded timeouts. Never imports pygame or src.game.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

GAME_ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP_PATH = Path(__file__).resolve().parent / "_socket_audit_boot.py"
EVIDENCE_MARKER = "FAVUR2048_SOCKET_AUDIT:"
POSITIVE_CONTROL_ENV = "_FAVUR2048_BOOT_POSITIVE_CONTROL"
REFUSAL_PREFIX = "favur2048: instrumentation disabled:"
TIMEOUT = 60
FRAME_LIMIT = 5
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
EXPECTED_EVIDENCE_KEYS = {
    "events",
    "exit_code",
    "socket_events",
    "modules_present",
    "frames",
    "stderr_line_frames",
}
I10_EVENTS = frozenset({"socket.__new__", "socket.bind", "socket.connect", "socket.getaddrinfo"})
OPT_IN_VARS = (
    "TAKETURN_ENABLED",
    "TAKETURN_TTIC_URL",
    "TAKETURN_TTIC_TOKEN",
    "TAKETURN_TTIC_SESSION",
    "FAVUR2048_MCP",
    "FAVUR2048_MCP_HOST",
    "FAVUR2048_MCP_PORT",
    "TAKETURN_ALLOW_NON_LOOPBACK",
)
SENTINEL_TOKEN = "favur-sentinel-token-9f3a7c1d"


def _refusal_env() -> dict[str, str]:
    """Return a fresh invalid-TTIC refusal environment mapping.

    Returns:
        New three-key dict; callers may mutate their copy freely.
    """
    return {
        "TAKETURN_ENABLED": "1",
        "TAKETURN_TTIC_URL": "http://127.0.0.1:9000",
        "TAKETURN_TTIC_TOKEN": SENTINEL_TOKEN,
    }


def run_bootstrap(env_overrides: dict[str, str], timeout: int) -> subprocess.CompletedProcess[str]:
    """Launch the bootstrap child with a bounded timeout; return the result.

    Args:
        env_overrides: Environment variables applied on top of the child env.
        timeout: Maximum seconds to wait for the child process.

    Returns:
        Completed process with captured stdout, stderr, and return code.
    """
    child_env = dict(os.environ)
    for name in OPT_IN_VARS:
        if name not in env_overrides:
            child_env.pop(name, None)
    child_env["SDL_VIDEODRIVER"] = "dummy"
    child_env["SDL_AUDIODRIVER"] = "dummy"
    child_env.update(env_overrides)
    return subprocess.run(
        [sys.executable, str(BOOTSTRAP_PATH)],
        env=child_env,
        cwd=str(GAME_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def parse_evidence(stdout: str) -> dict:
    """Extract and parse the single marker-prefixed JSON evidence line.

    Args:
        stdout: Captured child stdout text containing the evidence line.

    Returns:
        Parsed evidence mapping with events and exit_code keys.
    """
    lines = [line for line in stdout.splitlines() if line.startswith(EVIDENCE_MARKER)]
    assert len(lines) == 1, f"expected exactly one evidence line, got {len(lines)}: {stdout!r}"
    try:
        parsed = json.loads(lines[0][len(EVIDENCE_MARKER) :])
    except json.JSONDecodeError as exc:
        raise AssertionError(f"malformed evidence JSON: {lines[0]!r}: {exc}") from exc
    assert isinstance(parsed, dict), f"evidence must be a mapping: {parsed!r}"
    assert "events" in parsed and "exit_code" in parsed, f"evidence missing keys: {parsed!r}"
    return parsed


def count_socket_events(evidence: dict) -> int:
    """Return the number of recorded I-10 socket events in the evidence.

    Args:
        evidence: Parsed evidence mapping containing an events list.

    Returns:
        Number of recorded socket event names.
    """
    return len(evidence["events"])


def test_default_launch_opens_no_socket() -> None:
    # Arrange
    env_overrides: dict[str, str] = {}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert count_socket_events(evidence) == 0, f"events: {evidence['events']!r}"
    assert evidence["exit_code"] == 0


def test_default_launch_is_headless(monkeypatch) -> None:
    # Arrange
    monkeypatch.setenv("SDL_VIDEODRIVER", "x11")
    env_overrides = {}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"


def test_positive_control_records_socket_event() -> None:
    # Arrange
    env_overrides = {POSITIVE_CONTROL_ENV: "1"}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert count_socket_events(evidence) >= 1, f"events: {evidence['events']!r}"
    assert all(name in I10_EVENTS for name in evidence["events"])


def test_refusal_path_opens_no_socket() -> None:
    # Arrange
    env_overrides = _refusal_env()
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert count_socket_events(evidence) == 0
    refusal = [line for line in result.stderr.splitlines() if line.startswith(REFUSAL_PREFIX)]
    assert len(refusal) == 1, f"stderr: {result.stderr!r}"
    assert "disabled:" in refusal[0]
    assert SENTINEL_TOKEN not in result.stderr
    assert SENTINEL_TOKEN not in result.stdout


def test_refusal_line_has_no_secret() -> None:
    # Arrange
    env_overrides = _refusal_env()
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    # Assert
    assert SENTINEL_TOKEN not in result.stdout
    assert SENTINEL_TOKEN not in result.stderr


def test_evidence_is_single_json_line() -> None:
    # Arrange
    env_overrides: dict[str, str] = {}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    marker_lines = [line for line in result.stdout.splitlines() if line.startswith(EVIDENCE_MARKER)]
    assert len(marker_lines) == 1
    assert set(evidence.keys()) == EXPECTED_EVIDENCE_KEYS
    assert isinstance(evidence["events"], list)
    assert all(isinstance(name, str) and name in I10_EVENTS for name in evidence["events"])
    assert isinstance(evidence["socket_events"], list)
    assert all(set(e.keys()) == {"event", "address"} for e in evidence["socket_events"])
    assert isinstance(evidence["modules_present"], list)
    assert all(isinstance(n, str) for n in evidence["modules_present"])
    assert isinstance(evidence["frames"], int)
    assert isinstance(evidence["stderr_line_frames"], list)
    assert all(isinstance(n, int) for n in evidence["stderr_line_frames"])


def test_bootstrap_does_not_import_game_before_hook() -> None:
    # Arrange
    text = (Path(__file__).resolve().parent / "_socket_audit_boot.py").read_text(encoding="utf-8")
    # Act
    hook_pos = text.find("sys.addaudithook")
    pygame_pos = text.find("import pygame")
    game_pos = text.find("src.game")
    first_game = min(p for p in (pygame_pos, game_pos) if p >= 0)
    # Assert
    assert hook_pos >= 0, "audit-hook registration missing"
    assert first_game >= 0, "no game import found"
    assert hook_pos < first_game, "hook must precede game imports"


def test_regression_activate_disabled_returns_none_silently() -> None:
    # Arrange
    env_overrides: dict[str, str] = {}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert "disabled:" not in result.stderr
    assert count_socket_events(evidence) == 0


def test_regression_config_error_refusal_is_single_line() -> None:
    # Arrange
    env_overrides = {"TAKETURN_ENABLED": "yes"}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    # Assert
    prefixed = [
        line for line in result.stderr.splitlines() if line.startswith("favur2048: instrumentation")
    ]
    assert len(prefixed) == 1, f"stderr: {result.stderr!r}"


def test_suite_does_not_import_game_at_module_scope() -> None:
    # Arrange
    text = Path(__file__).read_text(encoding="utf-8")
    # Act
    top_imports = [line for line in text.splitlines() if line.startswith(("import ", "from "))]
    # Assert
    assert not any("pygame" in line for line in top_imports), top_imports
    assert not any("src.game" in line for line in top_imports), top_imports


def test_suite_leaves_parent_env_unchanged() -> None:
    # Arrange
    before = dict(os.environ)
    # Act
    run_bootstrap(env_overrides={}, timeout=TIMEOUT)
    run_bootstrap(env_overrides={POSITIVE_CONTROL_ENV: "1"}, timeout=TIMEOUT)
    run_bootstrap(env_overrides=_refusal_env(), timeout=TIMEOUT)
    after = dict(os.environ)
    changed = {key for key in set(before) | set(after) if before.get(key) != after.get(key)}
    # Assert
    assert not changed, f"parent env changed: {sorted(changed)!r}"


def test_refusal_env_helper_returns_fresh_copy() -> None:
    # Arrange
    first = _refusal_env()
    second = _refusal_env()
    # Assert
    assert first == second
    assert first is not second
    assert set(first.keys()) == {"TAKETURN_ENABLED", "TAKETURN_TTIC_URL", "TAKETURN_TTIC_TOKEN"}
    assert first["TAKETURN_TTIC_TOKEN"] == SENTINEL_TOKEN
    first["TAKETURN_TTIC_TOKEN"] = "mutated-by-test"
    assert second["TAKETURN_TTIC_TOKEN"] == SENTINEL_TOKEN


def _host_of(address: object) -> str | None:
    # Arrange
    if not isinstance(address, str) or ":" not in address:
        return None
    # Act
    return address.rsplit(":", 1)[0].strip("[]")


def test_default_launch_imports_no_adapter_or_third_party_modules() -> None:
    # Arrange
    env_overrides: dict[str, str] = {}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert evidence["modules_present"] == [], f"modules: {evidence['modules_present']!r}"
    assert evidence["exit_code"] == 0
    assert count_socket_events(evidence) == 0
    assert evidence["frames"] == FRAME_LIMIT


def test_mcp_launch_binds_loopback_only_and_never_connects() -> None:
    # Arrange
    env_overrides = {"FAVUR2048_MCP": "1"}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    assert evidence["exit_code"] == 0
    assert evidence["frames"] == FRAME_LIMIT
    connect_entries = [e for e in evidence["socket_events"] if e["event"] == "socket.connect"]
    non_loopback = [e for e in connect_entries if _host_of(e["address"]) not in LOOPBACK_HOSTS]
    assert non_loopback == [], f"non-loopback connects: {non_loopback!r}"
    bind_entries = [e for e in evidence["socket_events"] if e["event"] == "socket.bind"]
    assert len(bind_entries) >= 1, f"socket_events: {evidence['socket_events']!r}"
    for entry in bind_entries:
        assert _host_of(entry["address"]) in LOOPBACK_HOSTS, f"entry: {entry!r}"
    assert any(str(e["address"]).startswith("127.0.0.1:") for e in bind_entries)
    for entry in evidence["socket_events"]:
        if entry["event"] in ("socket.bind", "socket.connect"):
            assert _host_of(entry["address"]) in LOOPBACK_HOSTS, f"entry: {entry!r}"
    assert SENTINEL_TOKEN not in result.stdout
    assert SENTINEL_TOKEN not in result.stderr


def test_positive_control_records_address() -> None:
    # Arrange
    env_overrides = {POSITIVE_CONTROL_ENV: "1"}
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert result.returncode == 0, f"stderr: {result.stderr!r}"
    bind_entries = [e for e in evidence["socket_events"] if e["event"] == "socket.bind"]
    assert len(bind_entries) >= 1
    assert any(str(e["address"]).startswith("127.0.0.1:") for e in bind_entries)
    assert all(e["event"] in I10_EVENTS for e in evidence["socket_events"])


def test_default_launch_imports_none_of_mcp_uvicorn_websockets() -> None:
    # Arrange
    env_overrides: dict[str, str] = {}
    watched = ("mcp", "uvicorn", "websockets")
    # Act
    result = run_bootstrap(env_overrides, TIMEOUT)
    evidence = parse_evidence(result.stdout)
    # Assert
    assert (
        result.returncode == 0
    ), f"bootstrap exited {result.returncode}; stderr: {result.stderr!r}"
    assert evidence["exit_code"] == 0, f"child exit_code={evidence['exit_code']!r}"
    assert count_socket_events(evidence) == 0, f"unexpected socket events: {evidence['events']!r}"
    modules_present = evidence["modules_present"]
    for name in watched:
        matches = [m for m in modules_present if m == name or m.startswith(name + ".")]
        assert not matches, f"default launch unexpectedly imported {name!r}: {matches!r}"
    adapter_matches = [m for m in modules_present if m.startswith("src.instrumentation.adapters")]
    assert (
        not adapter_matches
    ), f"default launch unexpectedly imported adapters: {adapter_matches!r}"
