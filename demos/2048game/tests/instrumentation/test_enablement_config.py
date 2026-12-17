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


def _invalid_activate_matrix():
    """Return (case_id, environ) rows mirroring Task 1's invalid matrix."""
    base_url = "ws://127.0.0.1:9000"
    rows = [
        ("flag-yes", {ENV_TTIC_ENABLED: "yes"}),
        ("port-70000", {ENV_MCP_PORT: "70000"}),
        ("port-abc", {ENV_MCP_PORT: "abc"}),
        (
            "scheme-http",
            {
                ENV_TTIC_ENABLED: "1",
                ENV_TTIC_URL: "http://127.0.0.1:9000",
                ENV_TTIC_TOKEN: SENTINEL_TOKEN,
            },
        ),
        ("url-missing", {ENV_TTIC_ENABLED: "1", ENV_TTIC_TOKEN: SENTINEL_TOKEN}),
        ("token-missing", {ENV_TTIC_ENABLED: "1", ENV_TTIC_URL: base_url}),
        ("token-empty", {ENV_TTIC_ENABLED: "1", ENV_TTIC_URL: base_url, ENV_TTIC_TOKEN: ""}),
        (
            "mcp-non-loopback",
            {ENV_MCP_ENABLED: "1", ENV_MCP_HOST: "10.0.0.5", ENV_ALLOW_NON_LOOPBACK: "1"},
        ),
        (
            "ttic-non-loopback-no-override",
            {
                ENV_TTIC_ENABLED: "1",
                ENV_TTIC_URL: "ws://192.0.2.10:9000",
                ENV_TTIC_TOKEN: SENTINEL_TOKEN,
            },
        ),
    ]
    return rows


def test_activate_disabled_installs_nothing(seeded_app):
    """Disabled config returns None and installs no hook."""
    # Arrange
    import io

    from src.instrumentation import activate

    app = seeded_app
    buffer = io.StringIO()
    # Act
    handle = activate(app, environ={}, stderr=buffer)
    # Assert
    assert handle is None
    assert app.render_frame.__func__ is app.__class__.render_frame
    assert "_favur_dispatcher_hook" not in vars(app)
    assert buffer.getvalue() == ""


@pytest.mark.parametrize("case_id,environ", _invalid_activate_matrix())
def test_activate_config_error_one_stderr_line(seeded_app, case_id, environ):
    """Each invalid config yields None plus exactly one sanitised stderr line."""
    # Arrange
    import io

    from src.instrumentation import activate

    app = seeded_app
    buffer = io.StringIO()
    # Act
    handle = activate(app, environ=dict(environ), stderr=buffer)
    # Assert
    assert handle is None, case_id
    lines = buffer.getvalue().splitlines()
    assert len(lines) == 1, case_id
    assert lines[0].startswith("favur2048: instrumentation disabled:"), case_id
    assert SENTINEL_TOKEN not in buffer.getvalue(), case_id
    assert "_favur_dispatcher_hook" not in vars(app), case_id


def test_activate_enabled_services_on_main_thread(seeded_app):
    """Enabled loopback config composes; worker submit completes on main-thread frame."""
    # Arrange
    import io
    import threading
    from unittest.mock import MagicMock

    from src.instrumentation import activate
    from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher

    app = seeded_app
    app.renderer = MagicMock()
    buffer = io.StringIO()
    environ = {ENV_MCP_ENABLED: "1"}
    # Act
    handle = activate(app, environ=environ, stderr=buffer)
    try:
        assert handle is not None
        assert handle.installed is True
        assert getattr(app.request_exit, "_favur_handle", None) is handle
        assert handle.adapters is not None, f"adapters missing; stderr={buffer.getvalue()!r}"
        assert "mcp" in handle.adapters.names
        assert isinstance(handle._dispatcher, MainThreadDispatcher)
        assert buffer.getvalue() == ""
        outcomes = []
        worker = threading.Thread(
            target=lambda: outcomes.append(handle._dispatcher.submit("get_state", timeout_s=5.0))
        )
        worker.start()
        app.render_frame()
        worker.join(timeout=10.0)
        # Assert
        assert not worker.is_alive()
        assert len(outcomes) == 1
        assert outcomes[0]["ok"] is True
    finally:
        # activate() with MCP enabled starts a real adapter; stop it so the
        # favur2048-mcp thread does not leak into other tests.
        if handle is not None:
            adapter_set = getattr(handle, "adapters", None)
            if adapter_set is not None:
                adapter_set.stop_all()
            handle.uninstall()


def test_main_guard_survives_activate_failure(monkeypatch, tmp_path):
    """Guarded main path survives an activate failure and exits on QUIT."""
    # Arrange
    import io

    import pygame
    import src.instrumentation as instrumentation_pkg
    from src.game import main as game_main

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv(ENV_MCP_ENABLED, "1")
    real_display_quit = pygame.display.quit
    monkeypatch.setattr(pygame.display, "quit", lambda: None)

    def _raise(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(instrumentation_pkg, "ModelPort", _raise, raising=False)
    posted = {"count": 0}
    original_render = None

    def _quit_after_frames(self):
        posted["count"] += 1
        if posted["count"] >= 3:
            pygame.event.post(pygame.event.Event(pygame.QUIT))
        return original_render(self)

    from src.game.app import App

    original_render = App.render_frame
    monkeypatch.setattr(App, "render_frame", _quit_after_frames)
    buffer = io.StringIO()
    # Act
    monkeypatch.setattr("sys.stderr", buffer)
    result = game_main.main()
    pygame.event.clear()
    real_display_quit()
    # Assert
    assert result == 0
    lines = buffer.getvalue().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("favur2048: instrumentation")
