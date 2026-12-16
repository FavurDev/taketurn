"""Guide-command verification for docs/integration-guide.md (TDD red phase)."""

import importlib
import re
import shlex
from pathlib import Path

import pytest

GUIDE_RELATIVE_PATH = "docs/integration-guide.md"
CONSOLE_BLOCK_PATTERN = re.compile(r"```console\s*\n(.*?)```", re.DOTALL)
SPIKE_MODULES = {
    "spikes.s2_blackbox_attach": "parse_args",
    "spikes.s3_mcp_probe": "build_parser",
    "spikes.s4_ttic_probe": "parse_args",
    "spikes.s5_recording_probe": "parse_args",
    "spikes.s6_per_move_capture": "build_parser",
}
# Game-launch commands added by the Phase 2 Sprint 3 enablement section.
# src.game.main takes no argv, so the only valid argument list is empty.
GAME_LAUNCH_MODULES = frozenset({"src.game.main"})
# Env names the enablement section may reference (I-6, settings.py).
KNOWN_ENV_VARS = frozenset(
    {
        "TAKETURN_ENABLED",
        "TAKETURN_TTIC_URL",
        "TAKETURN_TTIC_TOKEN",
        "TAKETURN_TTIC_SESSION",
        "FAVUR2048_MCP",
        "FAVUR2048_MCP_HOST",
        "FAVUR2048_MCP_PORT",
        "TAKETURN_ALLOW_NON_LOOPBACK",
    }
)


def _guide_path() -> Path:
    return Path(__file__).resolve().parents[2] / GUIDE_RELATIVE_PATH


def _extract_console_commands(guide_text: str) -> list[str]:
    commands = []
    for match in CONSOLE_BLOCK_PATTERN.finditer(guide_text):
        body = match.group(1).strip()
        if body and body.startswith("python -m"):
            commands.append(body)
    return commands


def _spike_factory(module_token: str):
    # Arrange lookup
    if module_token not in SPIKE_MODULES:
        raise AssertionError(f"unknown spike module token: {module_token}")
    # Act: import and resolve factory
    module = importlib.import_module(module_token)
    kind = SPIKE_MODULES[module_token]
    if kind == "parse_args":
        return module.parse_args
    return lambda args: module.build_parser().parse_args(args)


def _parse_game_launch(module_token: str, arg_list: list):
    # Arrange: src.game.main() takes no arguments
    # Act / Assert shape
    if module_token not in GAME_LAUNCH_MODULES:
        raise AssertionError(f"unknown game-launch module token: {module_token}")
    assert arg_list == [], f"game launch takes no argv, got: {arg_list}"
    return arg_list


def _parse_command(command: str):
    # Arrange
    tokens = shlex.split(command)
    # Act / Assert shape
    if len(tokens) < 3 or tokens[0] != "python" or tokens[1] != "-m":
        raise AssertionError(f"malformed guide command: {command}")
    module_token = tokens[2]
    arg_list = tokens[3:]
    if module_token in GAME_LAUNCH_MODULES:
        return _parse_game_launch(module_token, arg_list)
    factory = _spike_factory(module_token)
    return factory(arg_list)


def test_guide_commands_parse():
    # Arrange
    guide_text = _guide_path().read_text(encoding="utf-8")
    commands = _extract_console_commands(guide_text)
    # Act + Assert
    assert len(commands) >= 1, "no console commands extracted from guide"
    for command in commands:
        _parse_command(command)


def test_guide_covers_all_spikes():
    # Arrange
    guide_text = _guide_path().read_text(encoding="utf-8")
    commands = _extract_console_commands(guide_text)
    covered = {shlex.split(c)[2] for c in commands}
    # Act
    missing = [t for t in SPIKE_MODULES if t not in covered]
    # Assert
    assert not missing, f"guide missing spikes: {missing}"


def test_game_launch_commands_take_no_argv():
    # Arrange
    guide_text = _guide_path().read_text(encoding="utf-8")
    commands = _extract_console_commands(guide_text)
    game_commands = [c for c in commands if shlex.split(c)[2] in GAME_LAUNCH_MODULES]
    # Act + Assert
    assert game_commands, "no game-launch commands extracted from guide"
    for command in game_commands:
        _parse_command(command)


def test_unknown_module_control_rejected():
    # Arrange: a console line naming a module with no parser is a defect
    # Act + Assert
    with pytest.raises(AssertionError):
        _parse_command("python -m spikes.nonexistent_probe --assert")
    with pytest.raises(AssertionError):
        _parse_game_launch("src.game.main", ["--bogus-flag"])


def test_bad_flag_control_rejected():
    # Arrange
    bad_args = ["--assertt"]
    # Act + Assert
    for module_token in SPIKE_MODULES:
        factory = _spike_factory(module_token)
        with pytest.raises(SystemExit):
            factory(bad_args)


def test_s3_parser_option_strings_and_defaults_unchanged():
    # Arrange
    import spikes.s3_mcp_probe as s3

    parser = s3.build_parser()
    # Act
    option_strings = {o for a in parser._actions for o in a.option_strings}
    defaults = {a.dest: a.default for a in parser._actions}
    # Assert
    assert option_strings == {"-h", "--help", "--assert"}
    assert defaults["assert_mode"] is False


def test_s6_parser_option_strings_and_defaults_unchanged():
    # Arrange
    import spikes.s6_per_move_capture as s6

    parser = s6.build_parser()
    # Act
    option_strings = {o for a in parser._actions for o in a.option_strings}
    defaults = {a.dest: a.default for a in parser._actions}
    # Assert
    assert option_strings == {
        "-h",
        "--help",
        "--moves",
        "--out-dir",
        "--assert",
        "--webp",
        "--window-observe-observation-id",
    }
    assert defaults["moves"] == 1000
    assert defaults["out_dir"] == "spikes/out"
    assert defaults["check"] is False
    assert defaults["webp"] is False
    assert defaults["window_observe_observation_id"] == ""


import importlib.util
import os
import subprocess

from tests.conformance._launch import GAME_ROOT, _reap, launch_game

GAME_VENV = Path(__file__).resolve().parents[3] / ".venv-spike"
GAME_SKIP_REASON = (
    "ENVIRONMENT_LIMITED:toolchain - game-side venv .venv-spike is absent; "
    "build it with the README recipe to run this test"
)
GAME_TIMEOUT_S = 60.0
LISTENER_TIMEOUT_S = 30.0
GUIDE_TOKEN = "guide-sentinel-token-4b7e2a"
GUIDE_SESSION = "sess-guide"
ADAPTER_SECTION_MARKERS = (
    "## Adapter Enablement",
    "### Installing adapter dependencies",
    "### MCP Adapter",
    "### TTIC Adapter",
    "### Failure behaviour (class a)",
    "### Main-thread execution",
    "requirements-instrumentation.txt",
    "MCP_PORT=",
    "TAKETURN_TTIC_SESSION",
    "giving up",
    "1000",
    "unavailable:",
    "main thread",
)
SCRUB_PREFIXES = ("TAKETURN_", "FAVUR2048_")


def _game_python_path() -> Path:
    # Arrange / Act
    if os.name == "nt":
        return GAME_VENV / "Scripts" / "python.exe"
    # Assert
    return GAME_VENV / "bin" / "python"


def _console_commands_under_heading(guide_text: str, heading: str) -> list[str]:
    # Arrange
    lines = guide_text.splitlines()
    level = None
    collected: list[str] = []
    in_section = False
    index = 0
    # Act
    while index < len(lines):
        line = lines[index]
        if line.startswith("#"):
            hashes = len(line) - len(line.lstrip("#"))
            title = line[hashes:].strip()
            if not in_section and title == heading and hashes >= 2:
                level = hashes
                in_section = True
                index += 1
                continue
            if in_section and hashes <= (level or 99):
                break
        if in_section and line.strip() == "```console":
            index += 1
            body_lines = []
            while index < len(lines) and lines[index].strip() != "```":
                body_lines.append(lines[index])
                index += 1
            body = "\n".join(body_lines).strip()
            if body.startswith("python -m"):
                collected.append(body)
        index += 1
    # Assert
    return collected


def _load_listener_double():
    # Arrange
    path = GAME_ROOT / "tests" / "instrumentation" / "_ttic_listener_double.py"
    # Act
    spec = importlib.util.spec_from_file_location("_guide_ttic_listener_double", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Assert
    return module.TticListenerDouble


def _spawn_game(env_overrides: dict) -> subprocess.Popen:
    # Arrange
    child_env = dict(os.environ)
    for key in [k for k in child_env if k.startswith(SCRUB_PREFIXES)]:
        del child_env[key]
    child_env["SDL_VIDEODRIVER"] = "dummy"
    child_env["SDL_AUDIODRIVER"] = "dummy"
    child_env["PYTHONUNBUFFERED"] = "1"
    child_env.update(env_overrides)
    # Act
    return subprocess.Popen(
        [str(_game_python_path()), "-m", "src.game.main"],
        cwd=str(GAME_ROOT),
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def test_guide_has_adapter_sections() -> None:
    # Arrange
    guide_text = _guide_path().read_text(encoding="utf-8")
    # Act
    missing = [marker for marker in ADAPTER_SECTION_MARKERS if marker not in guide_text]
    # Assert
    assert missing == [], f"missing markers: {missing}"
    assert _console_commands_under_heading(guide_text, "MCP Adapter") == ["python -m src.game.main"]
    assert _console_commands_under_heading(guide_text, "TTIC Adapter") == ["python -m src.game.main"]


def test_mcp_adapter_command_emits_port_line(tmp_path) -> None:
    # Arrange
    game_python = _game_python_path()
    if not game_python.exists():
        pytest.skip(GAME_SKIP_REASON)
    guide_text = _guide_path().read_text(encoding="utf-8")
    commands = _console_commands_under_heading(guide_text, "MCP Adapter")
    assert commands == ["python -m src.game.main"]
    # Act
    with launch_game(
        {"FAVUR2048_MCP": "1"},
        interpreter=game_python,
        timeout_s=GAME_TIMEOUT_S,
        cwd=GAME_ROOT,
        evidence_dir=tmp_path / "evidence",
    ) as handle:
        port = handle.port
        stdout_lines = list(handle.stdout_lines)
        stderr_lines = list(handle.stderr_lines)
    # Assert
    assert isinstance(port, int) and 0 < port <= 65535
    assert ("MCP_PORT=" + str(port)) in stdout_lines
    assert not any("unavailable" in line for line in stderr_lines)
    assert GUIDE_TOKEN not in "\n".join(stdout_lines + stderr_lines)


def test_ttic_adapter_command_registers_with_loopback_listener(tmp_path) -> None:
    # Arrange
    game_python = _game_python_path()
    if not game_python.exists():
        pytest.skip(GAME_SKIP_REASON)
    guide_text = _guide_path().read_text(encoding="utf-8")
    commands = _console_commands_under_heading(guide_text, "TTIC Adapter")
    assert commands == ["python -m src.game.main"]
    TticListenerDouble = _load_listener_double()
    listener = TticListenerDouble("accept", expected_session_id=GUIDE_SESSION, expected_token=GUIDE_TOKEN)
    listener.start()
    # Act
    proc = _spawn_game(
        {
            "TAKETURN_ENABLED": "1",
            "TAKETURN_TTIC_URL": listener.url,
            "TAKETURN_TTIC_TOKEN": GUIDE_TOKEN,
            "TAKETURN_TTIC_SESSION": GUIDE_SESSION,
        }
    )
    try:
        registered = listener.wait_registered(count=1, timeout_s=LISTENER_TIMEOUT_S)
        validations = list(listener.register_validations)
    finally:
        _reap(proc, wait_timeout=5.0)
        stdout_text, stderr_text = proc.communicate(timeout=5)
        listener.stop()
    # Assert
    assert registered >= 1
    assert len(validations) >= 1
    assert all(validations[0].values())
    assert GUIDE_TOKEN not in stdout_text and GUIDE_TOKEN not in stderr_text
    assert not any("unavailable" in line for line in stderr_text.splitlines())
