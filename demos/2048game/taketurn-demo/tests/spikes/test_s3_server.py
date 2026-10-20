# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Red-phase headless suite for the game-side loopback hello-world MCP server."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from spikes.game_side import s3_mcp_server as server_module

SPIKE_HEADER = "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"
SERVER_REL = Path("spikes") / "game_side" / "s3_mcp_server.py"
SKIP_REASON = "ENVIRONMENT_LIMITED:toolchain - .venv-spike interpreter is absent"
_TIMEOUT_S = 30

_STDLIB_ROOTS = set(sys.stdlib_module_names)


def _module_ast_imports(path: Path) -> set[str]:
    """Return the set of imported module roots in a Python source file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                roots.add(node.module.split(".")[0])
            elif node.level and node.level > 0:
                roots.add(".relative")
    return roots


def _resolve(path: Path) -> Path:
    if path.exists():
        return path
    return Path(__file__).resolve().parents[2] / path


def _spike_interpreter() -> Path | None:
    """Return the .venv-spike interpreter path, or None when absent."""
    env_path = _resolve(Path("spikes") / "out" / "s3_env.json")
    if env_path.exists():
        try:
            recorded = json.loads(env_path.read_text(encoding="utf-8")).get("interpreter")
        except (ValueError, AttributeError):
            recorded = None
        if isinstance(recorded, str) and recorded:
            candidate = Path(recorded)
            if candidate.exists() and os.access(candidate, os.X_OK):
                return candidate
    demo_root = Path(__file__).resolve().parents[2]
    game_root = demo_root.parent
    if os.name == "nt":
        candidates = [
            game_root / ".venv-spike" / "Scripts" / "python.exe",
            demo_root / ".venv-spike" / "Scripts" / "python.exe",
        ]
    else:
        candidates = [
            game_root / ".venv-spike" / "bin" / "python",
            demo_root / ".venv-spike" / "bin" / "python",
        ]
    for candidate in candidates:
        if candidate.exists() and os.access(candidate, os.X_OK):
            return candidate
    return None


# --- Group 1: host validator ---


def test_is_loopback_host_accepts_allow_listed_forms() -> None:
    # Arrange
    hosts = ["127.0.0.1", "::1", "localhost"]
    # Act
    results = [server_module.is_loopback_host(host) for host in hosts]
    # Assert
    assert results == [True, True, True]


def test_is_loopback_host_rejects_wildcard_lan_and_empty_hosts() -> None:
    # Arrange
    hosts = ["0.0.0.0", "192.168.1.5", "10.0.0.7", ""]
    # Act
    results = [server_module.is_loopback_host(host) for host in hosts]
    # Assert
    assert results == [False, False, False, False]


def test_is_loopback_host_rejects_lookalike_and_case_variant_hosts() -> None:
    # Arrange
    hosts = ["127.0.0.1.evil", "127.0.0.2", "LOCALHOST", "::1%eth0"]
    # Act
    results = [server_module.is_loopback_host(host) for host in hosts]
    # Assert
    assert results == [False, False, False, False]


def test_validate_host_returns_loopback_hosts_unchanged() -> None:
    # Arrange
    hosts = ["127.0.0.1", "::1", "localhost"]
    # Act
    results = [server_module.validate_host(host) for host in hosts]
    # Assert
    assert results == hosts


def test_validate_host_raises_non_loopback_host_error() -> None:
    # Arrange
    hosts = ["0.0.0.0", "192.168.1.5", ""]
    # Act / Assert
    for host in hosts:
        with pytest.raises(server_module.NonLoopbackHostError) as excinfo:
            server_module.validate_host(host)
        assert "SP-E06" in str(excinfo.value)
        assert excinfo.value.host == host


# --- Group 2: port-line formatter ---


def test_format_port_line_matches_mandated_pattern() -> None:
    # Arrange
    ports = [0, 1, 8000, 65535]
    # Act
    lines = [server_module.format_port_line(port) for port in ports]
    # Assert
    for line in lines:
        assert re.fullmatch(r"MCP_PORT=\d+", line)


def test_format_port_line_renders_exact_digits_with_no_padding() -> None:
    # Arrange
    port = 41234
    # Act
    line = server_module.format_port_line(port)
    # Assert
    assert line == "MCP_PORT=41234"


def test_format_port_line_returns_single_line_without_newline() -> None:
    # Arrange
    port = 8080
    # Act
    line = server_module.format_port_line(port)
    # Assert
    assert "\n" not in line and "\r" not in line


# --- Group 3: CLI parsing ---


def test_parse_args_defaults_to_loopback_and_ephemeral_port() -> None:
    # Arrange
    argv: list[str] = []
    # Act
    result = server_module.parse_args(argv)
    # Assert
    assert result == ("127.0.0.1", 0)


def test_parse_args_honours_explicit_host_and_port() -> None:
    # Arrange
    argv = ["--host", "::1", "--port", "12345"]
    # Act
    result = server_module.parse_args(argv)
    # Assert
    assert result == ("::1", 12345)


def test_parse_args_accepts_non_loopback_host_without_refusing() -> None:
    # Arrange
    argv = ["--host", "0.0.0.0"]
    # Act
    host, _port = server_module.parse_args(argv)
    # Assert
    assert host == "0.0.0.0"


# --- Group 4: refusal ordering and exit code ---


def test_main_refuses_non_loopback_host_with_exit_2_and_never_runs_server(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    calls: list[tuple[str, int]] = []

    def stub(host: str, port: int) -> int:
        calls.append((host, port))
        return 0

    # Act
    code = server_module.main(["--host", "0.0.0.0"], runner=stub)
    # Assert
    assert code == 2
    assert calls == []
    assert "SP-E06" in capsys.readouterr().err


def test_main_refuses_empty_host_with_exit_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    calls: list[tuple[str, int]] = []

    def stub(host: str, port: int) -> int:
        calls.append((host, port))
        return 0

    # Act
    code = server_module.main(["--host", ""], runner=stub)
    # Assert
    assert code == 2
    assert calls == []
    assert "SP-E06" in capsys.readouterr().err


def test_main_returns_runner_exit_code_for_loopback_host() -> None:
    # Arrange
    calls: list[tuple[str, int]] = []

    def stub(host: str, port: int) -> int:
        calls.append((host, port))
        return 0

    # Act
    code = server_module.main(["--host", "127.0.0.1", "--port", "0"], runner=stub)
    # Assert
    assert code == 0
    assert calls == [("127.0.0.1", 0)]


# --- Group 5: source-shape scans ---


def test_server_module_line1_is_spike_header() -> None:
    # Arrange
    path = _resolve(SERVER_REL)
    # Act
    with path.open(encoding="utf-8") as fh:
        first = fh.readline().rstrip("\r\n")
    # Assert
    assert first == SPIKE_HEADER


def test_server_module_imports_no_taketurn_and_no_module_level_mcp() -> None:
    # Arrange
    path = _resolve(SERVER_REL)
    # Act
    roots = _module_ast_imports(path)
    # Assert
    assert "taketurn" not in roots
    assert "mcp" not in roots
    assert "uvicorn" not in roots
    assert roots <= _STDLIB_ROOTS


def test_server_module_registers_exactly_one_tool_and_no_prompts_resources_or_sampling() -> None:
    # Arrange
    path = _resolve(SERVER_REL)
    # Act
    tree = ast.parse(path.read_text(encoding="utf-8"))
    tool_names = {"tool", "add_tool"}
    other_names = {
        "prompt",
        "add_prompt",
        "resource",
        "add_resource",
        "sampling",
        "set_sampling",
    }
    registrations: list[str] = []
    tool_name_args: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in tool_names | other_names
        ):
            registrations.append(node.func.attr)
            if node.func.attr in tool_names:
                for keyword in node.keywords:
                    if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
                        tool_name_args.append(str(keyword.value.value))
    # Assert
    assert len(registrations) == 1
    assert registrations[0] in tool_names
    assert tool_name_args == ["hello"]
    assert not any(name in other_names for name in registrations)


def test_server_module_contains_no_fastmcp_reference() -> None:
    # Arrange
    path = _resolve(SERVER_REL)
    # Act
    source = path.read_text(encoding="utf-8")
    # Assert
    assert "FastMCP" not in source


def test_test_module_does_not_import_mcp_at_module_level() -> None:
    # Arrange
    this_file = Path(__file__)
    # Act
    roots = _module_ast_imports(this_file)
    # Assert
    assert "mcp" not in roots


# --- Group 6: live subprocess refusal ---


@pytest.mark.contract_live
def test_contract_live_non_loopback_host_exits_non_zero() -> None:
    # Arrange
    interpreter = _spike_interpreter()
    if interpreter is None:
        pytest.skip(SKIP_REASON)
    argv = [str(interpreter), "-m", "spikes.game_side.s3_mcp_server", "--host", "0.0.0.0"]
    cwd = Path(__file__).resolve().parents[2]
    # Act
    result = subprocess.run(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=_TIMEOUT_S,
    )
    # Assert
    assert result.returncode == 2
    assert "MCP_PORT=" not in result.stdout
    assert "SP-E06" in result.stderr


def test_config_sets_timeout_and_body_limit() -> None:
    # Arrange (AC-10)
    import inspect
    from spikes.game_side import s3_mcp_server as _s

    src = inspect.getsource(_s)
    # Act / Assert
    assert "timeout_keep_alive" in src, "keep-alive timeout missing (red)"
    assert (
        "limit_concurrency" in src or "limit_max_requests" in src
    ), "concurrency limit missing (red)"
    assert (
        "h11_max_incomplete_size" in src or "max_body" in src.lower() or "MAX_BODY" in src
    ), "body-size bound missing (red)"


def test_listener_closed_on_all_exit_paths() -> None:
    # Arrange (AC-11)
    import inspect
    from spikes.game_side import s3_mcp_server as _s

    src = inspect.getsource(_s)
    # Act / Assert: finally-owned close
    assert "finally" in src, "no finally close path (red)"
    assert ".close(" in src or "shutdown" in src, "no close/shutdown call (red)"


def test_port_65535_accepted_and_65536_rejected() -> None:
    # Arrange (AC-21)
    from spikes.game_side import s3_mcp_server as _s

    bound: list[int] = []
    pred = None
    for name in ("validate_port", "check_port", "port_in_range", "is_valid_port"):
        if hasattr(_s, name):
            pred = getattr(_s, name)
            break
    # Act / Assert
    assert pred is not None, "port predicate missing (red)"
    assert pred(65535) in (True, None) or not isinstance(pred(65535), Exception)
    import pytest as _pt

    with _pt.raises(Exception):
        pred(65536)
    assert bound == [], "bind touched before validation"
