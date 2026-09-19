"""Red-phase unit suite for the Loguru logging seam (TEST-LOG-01..08)."""

from __future__ import annotations

import ast
import io
import subprocess
import sys
from pathlib import Path

import taketurn._logging as logging_seam


def _run_inline(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_logging_import_installs_no_global_sinks() -> None:
    # Arrange
    script = (
        "import taketurn._logging as l; import loguru; "
        "assert len(loguru.logger._core.handlers) == 0, "
        "f'Expected 0 handlers, found {len(loguru.logger._core.handlers)}'"
    )
    # Act
    result = _run_inline(script)
    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""


def test_logging_import_performs_no_io() -> None:
    # Arrange
    script = (
        "import socket, ssl, asyncio, loguru, builtins, os\n"
        "def fail_io(*a, **k): raise RuntimeError('Unexpected I/O on import')\n"
        "builtins.open = fail_io\n"
        "os.open = fail_io\n"
        "def fail_socket(*a, **k): raise RuntimeError('Unexpected socket creation on import')\n"
        "socket.socket = fail_socket\n"
        "import taketurn._logging\n"
    )
    # Act
    result = _run_inline(script)
    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


def test_bound_session_id_carried_on_emitted_records() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    try:
        logger = logging_seam.get_logger(session_id="ses_abc12345")
        # Act
        logger.info("Testing bound session id propagation")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["session_id"] == "ses_abc12345"
    assert "Testing bound session id propagation" in str(captured[0]["message"])


def test_sub_logger_binding_preserves_and_overrides_session_id() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    try:
        root_logger = logging_seam.get_logger(session_id="ses_root")
        child_logger = root_logger.bind(session_id="ses_child", component="test_runner")
        # Act
        child_logger.warning("Child operation")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["session_id"] == "ses_child"
    assert extra["component"] == "test_runner"


def test_central_redaction_masks_secret_tokens_in_log_message() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(raw_output, format_string="{message}")
    secret_token = "tok_sec_998877665544332211aabbccddeeff"
    try:
        logger = logging_seam.get_logger()
        # Act
        logger.info(f"Connecting to remote target with token {secret_token}")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert secret_token not in raw_output.getvalue()
    assert "[REDACTED]" in raw_output.getvalue()
    assert (
        raw_output.getvalue().strip()
        == "Connecting to remote target with token [REDACTED]"
    )


def test_central_redaction_masks_secrets_in_extra_context() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    try:
        logger = logging_seam.get_logger().bind(
            auth_token="tok_secret_value_12345678",
            nested={"api_key": "tok_key_9988776655443322"},
        )
        # Act
        logger.debug("Executing with auth context")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["auth_token"] == "[REDACTED]"
    nested = extra["nested"]
    assert isinstance(nested, dict)
    assert nested["api_key"] == "[REDACTED]"
    assert "tok_secret_value_12345678" not in str(extra)
    assert "tok_key_9988776655443322" not in str(extra)


def test_session_id_is_not_redacted() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(
        raw_output, format_string="{message} {extra[session_id]}"
    )
    try:
        logger = logging_seam.get_logger(session_id="ses_abc12345")
        # Act
        logger.info("session check")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert "ses_abc12345" in raw_output.getvalue()
    assert "[REDACTED]" not in raw_output.getvalue()


def test_unbound_logger_emits_without_session_id_key_error() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(raw_output)
    try:
        logger = logging_seam.get_logger()
        # Act
        logger.info("unbound emission")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert "unbound emission" in raw_output.getvalue()


def test_logging_module_is_leaf_importing_nothing_from_taketurn() -> None:
    # Arrange
    source = Path("src/taketurn/_logging.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imports = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    # Assert
    for node in imports:
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "taketurn"
                assert not alias.name.startswith("taketurn.")
        else:
            assert node.level == 0
            if node.module is not None:
                assert node.module != "taketurn"
                assert not node.module.startswith("taketurn")


def test_reset_and_sink_removal_leaves_clean_state() -> None:
    # Arrange
    stream = io.StringIO()
    sink_id = logging_seam.add_sink(stream)
    logger = logging_seam.get_logger()
    logger.info("First emission")
    # Act
    logging_seam.remove_sink(sink_id)
    logger.info("Second emission after removal")
    # Assert
    assert "First emission" in stream.getvalue()
    assert "Second emission after removal" not in stream.getvalue()
