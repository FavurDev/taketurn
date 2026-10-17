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


def _parse_command(command: str):
    # Arrange
    tokens = shlex.split(command)
    # Act / Assert shape
    if len(tokens) < 3 or tokens[0] != "python" or tokens[1] != "-m":
        raise AssertionError(f"malformed guide command: {command}")
    module_token = tokens[2]
    arg_list = tokens[3:]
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
    assert option_strings == {"-h", "--help", "--moves", "--out-dir", "--assert", "--webp",
                              "--window-observe-observation-id"}
    assert defaults["moves"] == 1000
    assert defaults["out_dir"] == "spikes/out"
    assert defaults["check"] is False
    assert defaults["webp"] is False
    assert defaults["window_observe_observation_id"] == ""
