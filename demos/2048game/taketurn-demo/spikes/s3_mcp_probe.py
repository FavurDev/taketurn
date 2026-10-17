# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Harness-side MCP probe (SP-E07/SP-E08 probe-local codes)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from spikes._common import GameProcess, LaunchTimeoutError, SpikeError, write_evidence
from taketurn import TakeTurn, get_library_version
from taketurn.instrument.models import HttpEndpoint

SPIKE_NAME = "s3_mcp_probe"
MCP_REVISION = "2026-07-28"
PORT_LINE_PATTERN = r"MCP_PORT=(\d+)"
PORT_TIMEOUT_S = 15
SHUTDOWN_TIMEOUT_S = 1.0
ATTACH_TIMEOUT_MS = 10000
CALL_TIMEOUT_MS = 10000
STORAGE_ROOT = ".taketurn"
TRANSCRIPT_RELPATH = "spikes/out/s3_transcript.json"
ENV_RECORD_RELPATH = "spikes/out/s3_env.json"
SERVER_RELPATH = "spikes/game_side/s3_mcp_server.py"
HELLO_TOOL_NAME = "hello"
HELLO_ARGUMENTS = {"name": "taketurn"}


class PortLineTimeoutError(SpikeError):
    spike_code = "SP-E07"

    def __init__(
        self, message: str = "MCP server did not print MCP_PORT within the bounded timeout"
    ) -> None:
        super().__init__(message)


class RevisionMismatchError(SpikeError):
    spike_code = "SP-E08"

    def __init__(self, actual: str = "") -> None:
        super().__init__(f"negotiated MCP revision {actual!r} != required {MCP_REVISION!r}")


class McpProbeTarget:
    def target_key(self) -> str:
        return "mcp-probe-target"

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: Any, payload: Any) -> Mapping:
        return {}

    async def release(self) -> None:
        return None


def _resolve_interpreter(demo_root: Path, env_record: Mapping | None) -> tuple[str, str]:
    if isinstance(env_record, Mapping) and "interpreter" in env_record:
        return (str(env_record["interpreter"]), "s3_env.json")
    venv_root = demo_root.parent / ".venv-spike"
    if os.name == "nt":
        candidate = venv_root / "Scripts" / "python.exe"
    else:
        candidate = venv_root / "bin" / "python"
    return (str(candidate), "fallback")


def _taketurn_version() -> str:
    return get_library_version()


def _mcp_sdk_version(env_record: Mapping | None) -> str:
    if isinstance(env_record, Mapping) and "mcp_version" in env_record:
        return str(env_record["mcp_version"])
    return "unknown"


def _parse_port_line(line: str | None) -> int:
    """Parse a child port line into an int port.

    Args:
        line: Raw port line, or None when the no-output deadline expired.

    Returns:
        Parsed integer port captured by PORT_LINE_PATTERN.

    Raises:
        PortLineTimeoutError: If line is None, blank after stripping,
            or does not match PORT_LINE_PATTERN.
    """
    if line is None:
        raise PortLineTimeoutError(
            "MCP server produced no port line before the bounded timeout (EOF / no output)"
        )
    if line.strip() == "":
        raise PortLineTimeoutError(
            "MCP server produced no port line before the bounded timeout (EOF / no output)"
        )
    match = re.search(PORT_LINE_PATTERN, line)
    if match is None:
        raise PortLineTimeoutError()
    return int(match.group(1))


def summarize_result(result: Any) -> dict:
    texts = [b.text for b in result.content if getattr(b, "text", None) is not None]
    return {
        "text": "\n".join(texts),
        "is_error": bool(result.is_error),
        "content_blocks": len(result.content),
    }


def run_spike(
    *,
    demo_root: Path,
    assert_mode: bool,
    turn_factory: Any = None,
    game_process_factory: Any = None,
    evidence_writer: Any = None,
    env_record: Mapping | None = None,
    port_timeout_s: float = 15,
    attach_timeout_ms: int = 10000,
) -> int:
    if turn_factory is None:
        turn_factory = TakeTurn
    if game_process_factory is None:
        game_process_factory = GameProcess
    if evidence_writer is None:
        evidence_writer = write_evidence
    if env_record is None:
        try:
            env_record = json.loads((demo_root / ENV_RECORD_RELPATH).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            env_record = {}
    venv_py, interpreter_source = _resolve_interpreter(demo_root, env_record)
    transcript_path = demo_root / TRANSCRIPT_RELPATH
    server_path = demo_root / SERVER_RELPATH
    turn = None
    process = None
    record: dict[str, Any] = {}
    detach_failed = False
    handshake = None
    try:
        process = game_process_factory(
            spike_name=SPIKE_NAME,
            cwd=demo_root,
            interpreter=venv_py,
            argv=[str(server_path)],
            ready=lambda: True,
            timeout_s=PORT_TIMEOUT_S,
        )
        process.start()
        try:
            line = process.stdout_line(PORT_LINE_PATTERN, timeout_s=port_timeout_s)
        except LaunchTimeoutError:
            raise PortLineTimeoutError()
        port = _parse_port_line(line)
        turn = turn_factory(storage_root=STORAGE_ROOT)
        session_id = turn.sessions.create(McpProbeTarget())
        endpoint = HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp")
        handshake = turn.instrument.attach_mcp(
            session_id, endpoint=endpoint, timeout_ms=attach_timeout_ms
        )
        record["negotiated_revision"] = handshake.protocol_version
        if handshake.protocol_version != MCP_REVISION:
            raise RevisionMismatchError(handshake.protocol_version)
        descriptors = turn.instrument.list_tools(session_id, timeout_ms=CALL_TIMEOUT_MS)
        record["tool_names"] = [d.name for d in descriptors]
        record["tools_call_request"] = {"name": HELLO_TOOL_NAME, "arguments": dict(HELLO_ARGUMENTS)}
        result = turn.instrument.call(
            session_id, HELLO_TOOL_NAME, dict(HELLO_ARGUMENTS), timeout_ms=CALL_TIMEOUT_MS
        )
        record["tools_call_response"] = summarize_result(result)
        try:
            turn.instrument.detach(session_id)
            record["detach_outcome"] = "ok"
        except Exception as exc:
            record["detach_outcome"] = f"{type(exc).__name__}: {exc}"
            detach_failed = True
        record["server_argv"] = [str(server_path)]
        record["port"] = port
        record["mcp_sdk_version"] = _mcp_sdk_version(env_record)
        record["taketurn_version"] = _taketurn_version()
        record["interpreter_source"] = interpreter_source
        transcript_path.parent.mkdir(parents=True, exist_ok=True)
        evidence_writer(str(transcript_path), record)
        if assert_mode and (bool(record["tools_call_response"]["is_error"]) or detach_failed):
            return 1
        return 0
    except PortLineTimeoutError:
        raise
    except RevisionMismatchError:
        record["negotiated_revision"] = handshake.protocol_version if handshake is not None else ""
        record["server_argv"] = [str(server_path)]
        record["mcp_sdk_version"] = _mcp_sdk_version(env_record)
        record["taketurn_version"] = _taketurn_version()
        transcript_path.parent.mkdir(parents=True, exist_ok=True)
        evidence_writer(str(transcript_path), record)
        if assert_mode:
            return 1
        raise
    finally:
        if turn is not None:
            try:
                turn.shutdown(timeout_s=SHUTDOWN_TIMEOUT_S)
            except Exception:
                pass
        if process is not None:
            try:
                process.stop()
            except Exception:
                pass


def build_parser() -> argparse.ArgumentParser:
    """Build the s3_mcp_probe argument parser.

    Returns:
        Configured parser with prog "s3_mcp_probe".
    """
    parser = argparse.ArgumentParser(prog="s3_mcp_probe")
    parser.add_argument(
        "--assert",
        dest="assert_mode",
        action="store_true",
        help="exit non-zero on revision mismatch, call error, or detach failure",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    demo_root = Path(__file__).resolve().parent.parent
    return run_spike(demo_root=demo_root, assert_mode=args.assert_mode)


if __name__ == "__main__":
    sys.exit(main())
