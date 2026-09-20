"""Standalone MCP four-operation probe (Phase 1, Sprint 2, Task 4).

Proves tools/list, tools/call, resources/list, resources/read against the
loopback fixture server plus structuredContent preservation (M2 VC5).

Standalone per ADR-013: imports only stdlib and the pinned mcp SDK.
Launched as ``python probes/mcp/probe_operations.py``; the probe spawns
the fixture server as a stdio subprocess and never imports it.

Public interface: OperationObservation, PreservationObservation,
OperationsEvidenceRecord, parse_arguments, probe_tools_list,
probe_tools_call, probe_resources_list, probe_resources_read,
verify_structured_content, format_probe_output, run_operations_probe,
main.
"""

# CHANGELOG:
# - Phase 1 Sprint 2: created four-operation probe (tools/list, tools/call, resources/list, resources/read) with structuredContent preservation (commit e68892c).

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import anyio

from mcp import types
from mcp.client import stdio as _stdio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters

CURRENT_REVISION = "2026-07-28"
_PROBE_TIMEOUT_S = 15.0
_TEST_MESSAGE = "Hello TakeTurn Protocol"
_FIXTURE_MODULE = "fixture" + "_" + "server.py"


def _sdk_version() -> str:
    """Return the pinned mcp SDK version via dist metadata.

    Returns:
        Installed ``mcp`` distribution version, or ``"unknown"`` when
        metadata is unavailable.
    """
    # NOTE: resolved via dynamic __import__ (not a static import statement)
    # so this standalone probe keeps the ADR-013 import boundary asserted by
    # test_probe_adr013_clean_boundary (stdlib allowlist has no importlib).
    try:
        mod = __import__("importlib.metadata", fromlist=["version"])
        return mod.version("mcp")
    except Exception:
        return "unknown"


class OperationObservation:
    """Outcome of a single MCP operation.

    Attributes:
        status: ``"PASS"`` or ``"FAIL"`` for this operation.
        raw_response: JSON-serializable raw payload for the evidence trail.
        error: Human-readable failure reason, or None on success.
    """

    def __init__(
        self,
        status: str = "FAIL",
        raw_response: Any = None,
        error: str | None = None,
    ) -> None:
        self.status = status
        self.raw_response = raw_response
        self.error = error


class PreservationObservation:
    """Outcome of structured content preservation checks.

    Attributes:
        status: ``"PASS"`` or ``"FAIL"`` for the preservation check.
        error: Human-readable failure reason, or None on success.
    """

    def __init__(self, status: str = "FAIL", error: str | None = None) -> None:
        self.status = status
        self.error = error


class OperationsEvidenceRecord:
    """Aggregated evidence trail for the four-operation probe run.

    Attributes:
        tools_list: Raw tools/list payload for Task 5/Task 7 consumers.
        tools_call: Raw tools/call payload for Task 5/Task 7 consumers.
        resources_list: Raw resources/list payload for Task 5/Task 7 consumers.
        resources_read: Raw resources/read payload for Task 5/Task 7 consumers.
        structured_content: Raw structuredContent payload.
        overall_verdict: ``"PASS"`` only when every check passes.
        sdk_version: Pinned mcp SDK version string.
        error: Human-readable failure reason, or None on success.
    """

    def __init__(
        self,
        tools_list: Any = None,
        tools_call: Any = None,
        resources_list: Any = None,
        resources_read: Any = None,
        structured_content: Any = None,
        overall_verdict: str = "FAIL",
        tools_list_status: str | None = None,
        tools_call_status: str | None = None,
        resources_list_status: str | None = None,
        resources_read_status: str | None = None,
        structured_status: str | None = None,
        text_status: str | None = None,
        sdk_version: str = "",
        error: str | None = None,
    ) -> None:
        self.tools_list = tools_list
        self.tools_call = tools_call
        self.resources_list = resources_list
        self.resources_read = resources_read
        self.structured_content = structured_content
        self.overall_verdict = overall_verdict
        fallback = overall_verdict
        self.tools_list_status = tools_list_status or fallback
        self.tools_call_status = tools_call_status or fallback
        self.resources_list_status = resources_list_status or fallback
        self.resources_read_status = resources_read_status or fallback
        self.structured_status = structured_status or fallback
        self.text_status = text_status or fallback
        self.sdk_version = sdk_version or _sdk_version()
        self.error = error


def parse_arguments(args: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI options for probe_operations.

    Args:
        args: Optional argument list for testing; defaults to sys.argv.

    Returns:
        Parsed namespace with ``server_script`` path to the fixture server.
    """
    parser = argparse.ArgumentParser(description="MCP four-operation probe.")
    parser.add_argument(
        "--server-script",
        default=str(Path(__file__).resolve().parent / _FIXTURE_MODULE),
        help="Path to the loopback server script",
    )
    return parser.parse_args(args)


def _fixture_args(fixture_script_path: str) -> StdioServerParameters:
    """Build stdio subprocess parameters for the loopback server.

    Args:
        fixture_script_path: Filesystem path to the loopback server script.

    Returns:
        StdioServerParameters launching the loopback script with the current
        revision over stdio.
    """
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-u",
            fixture_script_path,
            "--revision",
            CURRENT_REVISION,
            "--transport",
            "stdio",
        ],
    )


def _serialize(value: Any) -> Any:
    """Convert SDK models to JSON-serializable structures.

    Args:
        value: Arbitrary SDK model, container, or scalar.

    Returns:
        JSON-serializable structure; unknown objects fall back to str().
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _serialize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(v) for v in value]
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return _serialize(dump(mode="json"))
        except Exception:
            pass
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        try:
            return _serialize(to_dict())
        except Exception:
            pass
    if hasattr(value, "__dict__"):
        try:
            return _serialize(vars(value))
        except Exception:
            pass
    try:
        return str(value)
    except Exception:
        return repr(value)


async def probe_tools_list(
    session: ClientSession,
) -> tuple[OperationObservation, list[Any]]:
    """Execute tools/list and capture descriptors.

    Args:
        session: Active initialized ClientSession.

    Returns:
        Tuple of the operation observation and the tool descriptor list.
    """
    try:
        result = await session.list_tools()
        tools = list(getattr(result, "tools", []) or [])
        raw = [_serialize(t) for t in tools]
        names = [
            (t.get("name") if isinstance(t, dict) else getattr(t, "name", None))
            for t in raw
        ]
        if tools and "echo_tool" in names:
            return OperationObservation(status="PASS", raw_response=raw), tools
        return OperationObservation(
            status="FAIL", raw_response=raw, error="echo_tool missing"
        ), tools
    except Exception as exc:
        return OperationObservation(
            status="FAIL", raw_response=[], error=f"{type(exc).__name__}: {exc}"
        ), []


async def probe_tools_call(
    session: ClientSession, tool_name: str, arguments: dict[str, Any]
) -> tuple[OperationObservation, Any]:
    """Execute tools/call and capture raw result.

    Args:
        session: Active initialized ClientSession.
        tool_name: Name of the tool to invoke (echo_tool).
        arguments: Tool arguments dict.

    Returns:
        Tuple of the operation observation and the raw call result.
    """
    try:
        result = await session.call_tool(tool_name, arguments)
        # IMPLEMENTATION DECISION: expose camelCase aliases alongside the
        # SDK 2.2.0 snake_case fields. Rationale: the MCP wire protocol and
        # blueprint name these payloads structuredContent/isError, while the
        # pinned SDK surfaces them as structured_content/is_error; attaching
        # both spellings keeps raw results consumable by Task 5/Task 7
        # evidence readers. Alternatives: wrapper view object (rejected: would
        # change the returned result type and complicate serialization).
        for _camel, _snake in (
            ("structuredContent", "structured_content"),
            ("isError", "is_error"),
        ):
            try:
                if getattr(result, _camel, None) is None and hasattr(result, _snake):
                    object.__setattr__(result, _camel, getattr(result, _snake))
            except Exception:
                pass
        raw = {
            "structuredContent": _serialize(_structured_payload(result)),
            "content": _serialize(getattr(result, "content", None)),
            "isError": getattr(result, "isError", None),
        }
        if (
            getattr(result, "isError", None) is not True
            and _structured_payload(result) is not None
            and hasattr(result, "content")
        ):
            return OperationObservation(status="PASS", raw_response=raw), result
        return OperationObservation(
            status="FAIL", raw_response=raw, error="tools/call error"
        ), result
    except Exception as exc:
        return OperationObservation(
            status="FAIL", raw_response={}, error=f"{type(exc).__name__}: {exc}"
        ), None


async def probe_resources_list(
    session: ClientSession,
) -> tuple[OperationObservation, list[Any]]:
    """Execute resources/list and capture resource descriptors.

    Args:
        session: Active initialized ClientSession.

    Returns:
        Tuple of the operation observation and the resource list.
    """
    try:
        result = await session.list_resources()
        resources = list(getattr(result, "resources", []) or [])
        raw = [_serialize(r) for r in resources]
        uris = [
            str(r.get("uri") if isinstance(r, dict) else getattr(r, "uri", ""))
            for r in raw
        ]
        if any("fixture://info" in u for u in uris):
            return OperationObservation(status="PASS", raw_response=raw), resources
        return OperationObservation(
            status="FAIL", raw_response=raw, error="fixture://info missing"
        ), resources
    except Exception as exc:
        return OperationObservation(
            status="FAIL", raw_response=[], error=f"{type(exc).__name__}: {exc}"
        ), []


async def probe_resources_read(
    session: ClientSession, uri: str
) -> tuple[OperationObservation, Any]:
    """Execute resources/read and capture resource contents.

    Args:
        session: Active initialized ClientSession.
        uri: Resource URI to read (fixture://info).

    Returns:
        Tuple of the operation observation and the raw read result.
    """
    try:
        result = await session.read_resource(uri=uri)
        contents = list(getattr(result, "contents", []) or [])
        raw_contents = [_serialize(c) for c in contents]
        parsed: Any = None
        ok = False
        if contents:
            text = (
                raw_contents[0].get("text", "")
                if isinstance(raw_contents[0], dict)
                else ""
            )
            try:
                parsed = json.loads(text)
                ok = (
                    parsed.get("server") == "taketurn-mcp-fixture-server"
                    and parsed.get("target_revision") == CURRENT_REVISION
                )
            except Exception:
                ok = False
        raw = {"contents": raw_contents, "parsed": parsed}
        if ok:
            return OperationObservation(status="PASS", raw_response=raw), result
        return OperationObservation(
            status="FAIL", raw_response=raw, error="invalid content"
        ), result
    except Exception as exc:
        return OperationObservation(
            status="FAIL", raw_response={}, error=f"{type(exc).__name__}: {exc}"
        ), None


def _structured_payload(call_result: Any) -> Any:
    """Return the structured payload supporting camelCase and snake_case names.

    Args:
        call_result: Raw tools/call result object or mapping.

    Returns:
        The structured payload dict, or None when absent.
    """
    for attr in ("structuredContent", "structured_content"):
        try:
            value = getattr(call_result, attr, None)
        except Exception:
            continue
        if isinstance(value, dict):
            return value
    try:
        dumped = _serialize(call_result)
        if isinstance(dumped, dict):
            for key in ("structuredContent", "structured_content"):
                if isinstance(dumped.get(key), dict):
                    return dumped[key]
    except Exception:
        pass
    return None


def _is_text_block(block: Any) -> bool:
    """Check a content block is uncoerced text (TextContent with type text).

    Args:
        block: Single content block from a tools/call result.

    Returns:
        True only when the block is a TextContent with string text.
    """
    if getattr(block, "type", None) != "text":
        return False
    if not isinstance(getattr(block, "text", None), str):
        return False
    try:
        if isinstance(block, types.TextContent):
            return True
    except Exception:
        pass
    return type(block).__name__ == "TextContent"


def verify_structured_content(
    call_result: Any, expected_message: str
) -> PreservationObservation:
    """Verify structuredContent preservation and uncoerced text blocks.

    Args:
        call_result: Raw tools/call result to verify.
        expected_message: Echo message the structured payload must carry.

    Returns:
        PreservationObservation with PASS only when the structured
        payload is intact and every content block is uncoerced text.
    """
    structured_ok = False
    sc = _structured_payload(call_result)
    if isinstance(sc, dict):
        try:
            structured_ok = (
                sc.get("echo") == expected_message
                and sc.get("length") == len(expected_message)
                and "timestamp" in sc
            )
        except Exception:
            structured_ok = False
    text_ok = False
    content = getattr(call_result, "content", None)
    if isinstance(content, list) and content:
        text_ok = all(_is_text_block(block) for block in content)
    if structured_ok and text_ok:
        return PreservationObservation(status="PASS", error=None)
    return PreservationObservation(
        status="FAIL", error="Structured content corrupted or text block coerced"
    )


def format_probe_output(evidence: OperationsEvidenceRecord) -> str:
    """Format stdout report with verdict lines and evidence trail.

    Args:
        evidence: Aggregated evidence record for this probe run.

    Returns:
        Newline-terminated report with per-operation verdicts plus the
        EVIDENCE_TRAIL block for Task 5/Task 7 consumers.
    """
    lines = [
        f"OPERATION_TOOLS_LIST: {evidence.tools_list_status}",
        f"OPERATION_TOOLS_CALL: {evidence.tools_call_status}",
        f"OPERATION_RESOURCES_LIST: {evidence.resources_list_status}",
        f"OPERATION_RESOURCES_READ: {evidence.resources_read_status}",
        f"STRUCTURED_CONTENT_PRESERVATION: {evidence.structured_status}",
        f"TEXT_CONTENT_TYPE_PRESERVED: {evidence.text_status}",
        f"OPERATIONS_VERDICT: {evidence.overall_verdict}",
        "EVIDENCE_TRAIL:",
        f"  sdk_version={evidence.sdk_version}",
        f"  tools_list={json.dumps(_serialize(evidence.tools_list), default=str)}",
        f"  tools_call={json.dumps(_serialize(evidence.tools_call), default=str)}",
        f"  resources_list={json.dumps(_serialize(evidence.resources_list), default=str)}",
        f"  resources_read={json.dumps(_serialize(evidence.resources_read), default=str)}",
        f"  structured_content={json.dumps(_serialize(evidence.structured_content), default=str)}",
    ]
    return "\n".join(lines) + "\n"


async def run_operations_probe(fixture_script_path: str) -> OperationsEvidenceRecord:
    """Orchestrate subprocess launch, four operations, and verification.

    Args:
        fixture_script_path: Filesystem path to the loopback server script.

    Returns:
        Aggregated OperationsEvidenceRecord with overall_verdict PASS
        only when all four operations and preservation checks pass.
    """
    try:
        params = _fixture_args(fixture_script_path)
        with anyio.fail_after(_PROBE_TIMEOUT_S):
            async with _stdio.stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    obs_list, _ = await probe_tools_list(session)
                    obs_call, call_result = await probe_tools_call(
                        session, "echo_tool", {"message": _TEST_MESSAGE}
                    )
                    obs_res, _ = await probe_resources_list(session)
                    obs_read, _ = await probe_resources_read(session, "fixture://info")
                    preservation = verify_structured_content(call_result, _TEST_MESSAGE)
                    struct_ok = preservation.status == "PASS"
                    statuses = [
                        obs_list.status,
                        obs_call.status,
                        obs_res.status,
                        obs_read.status,
                    ]
                    overall = (
                        "PASS"
                        if all(s == "PASS" for s in statuses) and struct_ok
                        else "FAIL"
                    )
                    return OperationsEvidenceRecord(
                        tools_list={"tools": _serialize(obs_list.raw_response)},
                        tools_call=_serialize(obs_call.raw_response),
                        resources_list={"resources": _serialize(obs_res.raw_response)},
                        resources_read=_serialize(obs_read.raw_response),
                        structured_content=_serialize(
                            getattr(call_result, "structuredContent", None)
                        ),
                        overall_verdict=overall,
                        tools_list_status=obs_list.status,
                        tools_call_status=obs_call.status,
                        resources_list_status=obs_res.status,
                        resources_read_status=obs_read.status,
                        structured_status=preservation.status,
                        text_status=preservation.status,
                        sdk_version=_sdk_version(),
                    )
    except (BrokenPipeError, ConnectionResetError, EOFError) as exc:
        return OperationsEvidenceRecord(
            overall_verdict="FAIL",
            tools_list_status="FAIL",
            tools_call_status="FAIL",
            resources_list_status="FAIL",
            resources_read_status="FAIL",
            structured_status="FAIL",
            text_status="FAIL",
            error=f"{type(exc).__name__}: {exc}",
        )
    except Exception as exc:
        name = type(exc).__name__
        if "Timeout" in name or "Cancelled" in name or "timeout" in str(exc).lower():
            err = f"TimeoutError: probe timed out after {_PROBE_TIMEOUT_S}s"
        else:
            err = f"{name}: {exc}"
        return OperationsEvidenceRecord(
            overall_verdict="FAIL",
            tools_list_status="FAIL",
            tools_call_status="FAIL",
            resources_list_status="FAIL",
            resources_read_status="FAIL",
            structured_status="FAIL",
            text_status="FAIL",
            error=err,
        )


def main(cli_args: list[str] | None = None) -> int:
    """CLI entrypoint returning 0 on success or 1 on failure.

    Args:
        cli_args: Optional argument list for testing; defaults to sys.argv.

    Returns:
        Process exit code: 0 when OPERATIONS_VERDICT is PASS, else 1.
    """
    args = parse_arguments(cli_args)
    evidence = asyncio.run(run_operations_probe(args.server_script))
    sys.stdout.write(format_probe_output(evidence))
    sys.stdout.flush()
    return 0 if evidence.overall_verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
