"""Red-phase config tests for InstrumentationConfig (Phase 2 Sprint 3 Task 1).

Stdlib + pytest only, headless, deterministic. AAA-structured.
Production module src.instrumentation.config does not exist yet, so every
test exercising it fails red (ImportError) until Task 1 green phase.
"""

from __future__ import annotations

import ast
import socket
from dataclasses import FrozenInstanceError, fields
from pathlib import Path

import pytest
from src.instrumentation.config import (
    DEFAULT_MCP_HOST,
    DEFAULT_MCP_PORT,
    ENV_ALLOW_NON_LOOPBACK,
    ENV_MCP_ENABLED,
    ENV_MCP_HOST,
    ENV_MCP_PORT,
    ENV_TTIC_ENABLED,
    ENV_TTIC_SESSION,
    ENV_TTIC_TOKEN,
    ENV_TTIC_URL,
    MAX_PORT,
    MIN_PORT,
    ConfigError,
    InstrumentationConfig,
    is_loopback_host,
)

SENTINEL_TOKEN = "SENTINEL-TOKEN-DO-NOT-LEAK-9f3a"

ALLOWLIST = {
    "__future__",
    "dataclasses",
    "ipaddress",
    "urllib",
    "typing",
    "collections",
    "re",
    "sys",
}


@pytest.fixture
def getaddrinfo_spy(monkeypatch):
    """Replace socket.getaddrinfo with a loud recorder."""
    # Arrange
    calls: list = []
    original = socket.getaddrinfo

    def _spy(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("DNS lookup attempted")

    # Act (install)
    monkeypatch.setattr(socket, "getaddrinfo", _spy)
    yield calls
    # Assert/teardown: restore
    monkeypatch.setattr(socket, "getaddrinfo", original)


@pytest.fixture
def valid_ttic_env():
    """Return a fresh valid TTIC env mapping."""
    # Arrange/Act
    return {
        ENV_TTIC_ENABLED: "1",
        ENV_TTIC_URL: "ws://127.0.0.1:9000",
        ENV_TTIC_TOKEN: SENTINEL_TOKEN,
    }


def assert_reason_names(reason, variable_name):
    """Assert a ConfigError reason is a single non-empty line naming a variable."""
    # Arrange
    text = str(reason)
    # Act: (no call; pure assertion helper)
    # Assert
    assert text, "reason must be non-empty"
    assert "\n" not in text, "reason must be a single line"
    assert variable_name in text


def test_from_env_empty_is_disabled():
    """Empty mapping yields disabled config with documented defaults."""
    # Arrange
    environ = {}
    # Act
    config = InstrumentationConfig.from_env(environ)
    # Assert
    assert config.enabled is False
    assert config.ttic_enabled is False
    assert config.mcp_enabled is False
    assert config.mcp_host == "127.0.0.1"
    assert config.mcp_port == 0
    assert config.allow_non_loopback is False
    assert config.ttic_url is None
    assert config.ttic_token is None
    assert config.ttic_session is None
    assert environ == {}


def test_mcp_non_loopback_refused_even_with_override():
    """MCP non-loopback host refused even with the override set."""
    # Arrange
    environ = {ENV_MCP_ENABLED: "1", ENV_MCP_HOST: "10.0.0.5", ENV_ALLOW_NON_LOOPBACK: "1"}
    # Act
    with pytest.raises(ConfigError) as exc_info:
        InstrumentationConfig.from_env(environ)
    # Assert
    assert_reason_names(exc_info.value.reason, ENV_MCP_HOST)
    assert "loopback" in str(exc_info.value).lower()
    assert SENTINEL_TOKEN not in str(exc_info.value)


def test_ttic_non_loopback_requires_override():
    """TTIC non-loopback refused without override, accepted with it."""
    # Arrange (refusal)
    environ = {
        ENV_TTIC_ENABLED: "1",
        ENV_TTIC_URL: "ws://192.0.2.10:9000",
        ENV_TTIC_TOKEN: SENTINEL_TOKEN,
    }
    # Act (refusal)
    with pytest.raises(ConfigError) as exc_info:
        InstrumentationConfig.from_env(environ)
    # Assert (refusal)
    assert_reason_names(exc_info.value.reason, ENV_TTIC_URL)
    assert ENV_ALLOW_NON_LOOPBACK in str(exc_info.value)
    assert SENTINEL_TOKEN not in str(exc_info.value)
    # Arrange (acceptance)
    environ_ok = dict(environ)
    environ_ok[ENV_ALLOW_NON_LOOPBACK] = "1"
    # Act (acceptance)
    config = InstrumentationConfig.from_env(environ_ok)
    # Assert (acceptance)
    assert config.ttic_enabled is True
    assert config.allow_non_loopback is True
    assert config.ttic_url == "ws://192.0.2.10:9000"
    assert config.enabled is True


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("127.5.5.5", True),
        ("::1", True),
        ("[::1]", True),
        ("LOCALHOST", True),
        ("localhost", True),
        ("example.com", False),
    ],
)
def test_is_loopback_host_no_dns(getaddrinfo_spy, host, expected):
    """Loopback matrix classifies correctly with zero DNS calls."""
    # Arrange: spy installed via fixture
    # Act
    result = is_loopback_host(host)
    # Assert
    assert result is expected
    assert getaddrinfo_spy == []


@pytest.mark.parametrize(
    "case_id",
    [
        "flag-yes",
        "flag-true",
        "port-70000",
        "port-abc",
        "port-negative",
        "scheme-http",
        "scheme-https",
        "url-missing",
        "url-empty",
        "token-missing",
        "token-empty",
        "token-blank",
    ],
)
def test_invalid_values_raise_config_error(valid_ttic_env, case_id):
    """Each invalid value raises ConfigError without leaking the token."""
    # Arrange
    mapping: dict[str, str]
    if case_id == "flag-yes":
        mapping = {ENV_TTIC_ENABLED: "yes"}
    elif case_id == "flag-true":
        mapping = {ENV_MCP_ENABLED: "true"}
    elif case_id == "port-70000":
        mapping = {ENV_MCP_PORT: "70000"}
    elif case_id == "port-abc":
        mapping = {ENV_MCP_PORT: "abc"}
    elif case_id == "port-negative":
        mapping = {ENV_MCP_PORT: "-1"}
    else:
        mapping = dict(valid_ttic_env)
        if case_id == "scheme-http":
            mapping[ENV_TTIC_URL] = "http://127.0.0.1:9000"
        elif case_id == "scheme-https":
            mapping[ENV_TTIC_URL] = "https://127.0.0.1:9000"
        elif case_id == "url-missing":
            del mapping[ENV_TTIC_URL]
        elif case_id == "url-empty":
            mapping[ENV_TTIC_URL] = ""
        elif case_id == "token-missing":
            del mapping[ENV_TTIC_TOKEN]
        elif case_id == "token-empty":
            mapping[ENV_TTIC_TOKEN] = ""
        elif case_id == "token-blank":
            mapping[ENV_TTIC_TOKEN] = "   "
    # Act
    with pytest.raises(ConfigError) as exc_info:
        InstrumentationConfig.from_env(mapping)
    # Assert
    assert str(exc_info.value), "reason must be non-empty"
    assert "\n" not in str(exc_info.value), "reason must be a single line"
    assert SENTINEL_TOKEN not in str(exc_info.value)


def test_token_never_in_repr_or_error(valid_ttic_env):
    """Sentinel token never appears in repr/str of config or error."""
    # Arrange
    config = InstrumentationConfig.from_env(valid_ttic_env)
    direct = InstrumentationConfig(ttic_token=SENTINEL_TOKEN)
    bad = dict(valid_ttic_env)
    bad[ENV_TTIC_URL] = "http://127.0.0.1:9000"
    # Act
    try:
        InstrumentationConfig.from_env(bad)
        error = None
    except ConfigError as exc:
        error = exc
    # Assert
    assert error is not None
    assert SENTINEL_TOKEN not in repr(config)
    assert SENTINEL_TOKEN not in str(config)
    assert "***" in repr(config)
    assert config.ttic_token == SENTINEL_TOKEN
    assert SENTINEL_TOKEN not in str(error)
    assert SENTINEL_TOKEN not in repr(error)
    assert SENTINEL_TOKEN not in repr(direct)


def test_config_is_frozen():
    """Config is frozen; mutation raises FrozenInstanceError."""
    # Arrange
    config = InstrumentationConfig.from_env({})
    # Act
    with pytest.raises(FrozenInstanceError):
        config.ttic_enabled = True
    # Assert
    assert config.ttic_enabled is False


def test_enabled_property_is_derived():
    """enabled is derived and not a dataclass field."""
    # Arrange
    neither = InstrumentationConfig()
    ttic = InstrumentationConfig(ttic_enabled=True)
    mcp = InstrumentationConfig(mcp_enabled=True)
    # Act
    results = (neither.enabled, ttic.enabled, mcp.enabled)
    # Assert
    assert results == (False, True, True)
    assert "enabled" not in {f.name for f in fields(InstrumentationConfig)}


def test_production_module_has_no_forbidden_imports():
    """settings.py has no socket/taketurn/third-party imports."""
    # Arrange
    settings_path = Path(__file__).parents[2] / "src" / "instrumentation" / "config" / "settings.py"
    source = settings_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.append(node.module)
    # Assert
    for name in mods:
        assert name != "socket" and not name.startswith("socket.")
        assert name != "taketurn" and not name.startswith("taketurn.")
        assert name.split(".")[0] in ALLOWLIST


def test_env_names_match_i6():
    """Module constants match the I-6 literals."""
    # Arrange: (constants imported at module top)
    # Act: (no call; direct comparison)
    # Assert
    assert ENV_TTIC_ENABLED == "TAKETURN_ENABLED"
    assert ENV_TTIC_URL == "TAKETURN_TTIC_URL"
    assert ENV_TTIC_TOKEN == "TAKETURN_TTIC_TOKEN"
    assert ENV_TTIC_SESSION == "TAKETURN_TTIC_SESSION"
    assert ENV_MCP_ENABLED == "FAVUR2048_MCP"
    assert ENV_MCP_HOST == "FAVUR2048_MCP_HOST"
    assert ENV_MCP_PORT == "FAVUR2048_MCP_PORT"
    assert ENV_ALLOW_NON_LOOPBACK == "TAKETURN_ALLOW_NON_LOOPBACK"
    assert DEFAULT_MCP_HOST == "127.0.0.1"
    assert DEFAULT_MCP_PORT == 0
    assert MIN_PORT == 0 and MAX_PORT == 65535


def test_port_bounds_are_inclusive():
    """Ports 0 and 65535 are accepted."""
    # Arrange
    low = {ENV_MCP_PORT: "0"}
    high = {ENV_MCP_PORT: "65535"}
    # Act
    low_cfg = InstrumentationConfig.from_env(low)
    high_cfg = InstrumentationConfig.from_env(high)
    # Assert
    assert low_cfg.mcp_port == 0
    assert high_cfg.mcp_port == 65535


def test_ttic_session_passthrough(valid_ttic_env):
    """Session passes through unvalidated; absent yields None."""
    # Arrange
    with_session = dict(valid_ttic_env)
    with_session[ENV_TTIC_SESSION] = "session-abc"
    # Act
    config = InstrumentationConfig.from_env(with_session)
    # Assert
    assert config.ttic_session == "session-abc"
    # Arrange
    without = dict(valid_ttic_env)
    # Act
    config2 = InstrumentationConfig.from_env(without)
    # Assert
    assert config2.ttic_session is None


def test_disabled_ttic_endpoint_is_not_validated():
    """Disabled TTIC endpoint is recorded but inert."""
    # Arrange
    mapping = {ENV_TTIC_URL: "http://example.com:9000"}
    # Act
    config = InstrumentationConfig.from_env(mapping)
    # Assert
    assert config.ttic_enabled is False
    assert config.enabled is False
    assert config.ttic_url == "http://example.com:9000"
