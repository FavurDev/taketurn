"""Red-phase unit suite for the Loguru logging seam (TEST-LOG-01..24)."""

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
    assert raw_output.getvalue().strip() == "Connecting to remote target with token [REDACTED]"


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
    sink_id = logging_seam.add_sink(raw_output, format_string="{message} {extra[session_id]}")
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


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_logging_module_is_leaf_importing_nothing_from_taketurn() -> None:
    # Arrange
    source = (_REPO_ROOT / "src" / "taketurn" / "_logging.py").read_text(encoding="utf-8")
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


def test_conditional_redaction_permits_conforming_ses_id() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(raw_output, format_string="{message} | {extra}")
    ses_id = "ses_" + "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    try:
        # Act
        logger = logging_seam.get_logger(session_id=ses_id)
        logger.info("Session event")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert ses_id in raw_output.getvalue()
    assert "[REDACTED]" not in raw_output.getvalue()


def test_conditional_redaction_permits_conforming_con_id() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    con_id = "con_" + "0123456789abcdef0123456789abcdef"
    try:
        # Act
        logger = logging_seam.get_logger(session_id=con_id)
        logger.info("Connection event")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["session_id"] == con_id


def test_conditional_redaction_redacts_token_secret_session_id() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    secret = "tok_sec_1234567890abcdef"
    try:
        # Act
        logger = logging_seam.get_logger(session_id=secret)
        logger.info("Attempted token leak")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["session_id"] == "[REDACTED]"
    assert secret not in str(extra)


def test_conditional_redaction_redacts_raw_hex_secret_session_id() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    raw_secret = "abcdef0123456789abcdef0123456789"
    try:
        # Act
        logger = logging_seam.get_logger(session_id=raw_secret)
        logger.info("Attempted raw secret leak")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["session_id"] == "[REDACTED]"
    assert raw_secret not in str(extra)


def test_conditional_redaction_redacts_malformed_session_ids() -> None:
    # Arrange
    invalid_values = [
        "tok_ses_short_12345678",
        "ses_A1B2C3D4E5F60718293A4B5C6D7E8F90",
        "ses_0123456789abcdef0123456789abcde",
    ]
    # Act & Assert
    for invalid_val in invalid_values:
        # Arrange
        captured: list[dict[str, object]] = []
        sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
        try:
            # Act
            logger = logging_seam.get_logger(session_id=invalid_val)
            logger.info("Malformed session id")
        finally:
            logging_seam.remove_sink(sink_id)
        # Assert
        assert len(captured) == 1
        extra = captured[0]["extra"]
        assert isinstance(extra, dict)
        assert extra["session_id"] == "[REDACTED]", f"Expected redaction for {invalid_val!r}"
        assert invalid_val not in str(extra)


def test_conditional_redaction_non_string_session_id_safe() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    num_val = 12345
    try:
        # Act
        logger = logging_seam.get_logger().bind(session_id=num_val)
        logger.info("Non-string session id")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["session_id"] == 12345


def test_conditional_redaction_unrelated_keys_standard_redaction() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    ses_id = "ses_0123456789abcdef0123456789abcdef"
    try:
        # Act
        logger = logging_seam.get_logger(session_id=ses_id)
        logger.bind(api_key="tok_live_12345678", custom_field="safe_data").info("Mixed record")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["session_id"] == ses_id
    assert extra["api_key"] == "[REDACTED]"
    assert extra["custom_field"] == "safe_data"


def test_observation_id_and_hex_handle_survive_redaction() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(raw_output, format_string="{message}")
    obs_id = "obs_0123456789abcdef0123456789abcdef"
    window_handle = "0x1A2B3C"
    try:
        logger = logging_seam.get_logger()
        # Act
        logger.info(f"Captured observation {obs_id} on window {window_handle}")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert obs_id in raw_output.getvalue()
    assert window_handle in raw_output.getvalue()
    assert "[REDACTED]" not in raw_output.getvalue()


def test_bare_uuid_survives_redaction() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(raw_output, format_string="{message}")
    bare_uuid = "12345678-1234-5678-1234-567812345678"
    try:
        logger = logging_seam.get_logger()
        # Act
        logger.info(f"Generated trace id {bare_uuid}")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert bare_uuid in raw_output.getvalue()
    assert "[REDACTED]" not in raw_output.getvalue()


def test_high_entropy_non_uuid_secret_is_masked() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(raw_output, format_string="{message}")
    secret_key = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6"
    try:
        logger = logging_seam.get_logger()
        # Act
        logger.info(f"Raw internal secret {secret_key}")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert secret_key not in raw_output.getvalue()
    assert "[REDACTED]" in raw_output.getvalue()


def test_token_credential_masked_even_when_obs_id_present() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(raw_output, format_string="{message}")
    token = "tok_live_secret123456789"
    obs_id = "obs_9876543210fedcba9876543210fedcba"
    try:
        logger = logging_seam.get_logger()
        # Act
        logger.info(f"Observation {obs_id} requested with token {token}")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert token not in raw_output.getvalue()
    assert obs_id in raw_output.getvalue()
    assert "[REDACTED]" in raw_output.getvalue()


def test_bearer_credential_masked_in_message() -> None:
    # Arrange
    raw_output = io.StringIO()
    sink_id = logging_seam.add_sink(raw_output, format_string="{message}")
    bearer = "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.t-IDcSemACt8x4iTMCda8Yhe3iZaWbvV5XKSTbuAn0M"
    try:
        logger = logging_seam.get_logger()
        # Act
        logger.info(f"Header: {bearer}")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert bearer not in raw_output.getvalue()
    assert "eyJhbGci" not in raw_output.getvalue()
    assert "[REDACTED]" in raw_output.getvalue()


def test_observation_id_and_hex_handle_in_extra_context() -> None:
    # Arrange
    captured: list[dict[str, object]] = []
    sink_id = logging_seam.add_sink(lambda msg: captured.append(msg.record))
    obs_id = "obs_abcdef0123456789abcdef0123456789"
    handle = "0x00000000001A2B3C"
    token = "tok_api_credential_9999"
    try:
        logger = logging_seam.get_logger().bind(
            observation_id=obs_id, window_handle=handle, api_token=token
        )
        # Act
        logger.info("Observation record context")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert len(captured) == 1
    extra = captured[0]["extra"]
    assert isinstance(extra, dict)
    assert extra["observation_id"] == obs_id
    assert extra["window_handle"] == handle
    assert extra["api_token"] == "[REDACTED]"
