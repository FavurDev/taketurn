"""Standalone dual-mode loopback MCP fixture server (Phase 1, Sprint 1, Task 6).

Presents either the current revision (2026-07-28) or a deliberately older
handshake revision (default 2024-11-05) over stdio or Streamable HTTP bound
strictly to 127.0.0.1. Exposes one tool (echo_tool) and one resource
(fixture://info) for protocol-lock verification probes.

Standalone per ADR-013: imports only stdlib and the pinned mcp SDK.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created dual-mode loopback MCP fixture server for protocol-lock verification.
# - Phase 5 Sprint 2: Fixture server four-operation/error-shape hardening for M2 evidence (M2).

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from typing import Any

from mcp import types
from mcp.server import Server
from mcp.shared.exceptions import MCPError
from mcp.types.version import HANDSHAKE_PROTOCOL_VERSIONS


class _UnknownResourceError(MCPError, ValueError):
    """MCPError that is also a ValueError so the URI message survives the wire."""

    def __init__(self, message: str) -> None:
        MCPError.__init__(self, code=-32603, message=message)
        ValueError.__init__(self, message)


CURRENT_REVISION = "2026-07-28"
CAPPED_REVISION = "2025-11-25"
DEFAULT_FIXED_TIMESTAMP = "2026-07-28T00:00:00Z"
ALLOWED_REVISIONS = frozenset([CURRENT_REVISION, CAPPED_REVISION, *HANDSHAKE_PROTOCOL_VERSIONS])
SERVER_NAME = "taketurn-mcp-fixture-server"
RESOURCE_URI = "fixture://info"


def create_fixture_server(
    target_revision: str,
    unadvertised_capability: str | None = None,
    fixed_timestamp: str | None = "2026-07-28T00:00:00Z",
) -> Server:
    """Build the fixture Server presenting target_revision.

    Args:
        target_revision: MCP protocol revision the server presents.
        unadvertised_capability: Capability to omit from advertisement/handlers.
        fixed_timestamp: Deterministic timestamp for echo tool output, or None
            for live UTC time.

    Returns:
        Configured Server with echo_tool, fixture://info resource,
        and the revision-presentation seam.
    """

    async def handle_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        if unadvertised_capability == "tools":
            return types.ListToolsResult(tools=[])
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name="echo_tool",
                    description="Echoes input back with timestamp and structuredContent",
                    input_schema={
                        "type": "object",
                        "properties": {
                            "message": {
                                "type": "string",
                                "description": "Text message to echo",
                            },
                            "text": {
                                "type": "string",
                                "description": "Alternative text message to echo",
                            },
                        },
                        "required": [],
                    },
                )
            ]
        )

    async def handle_call_tool(ctx: Any, params: Any) -> Any:
        name = params.name
        arguments = params.arguments or {}
        if name not in ("echo_tool", "echo") or unadvertised_capability == "tools":
            return types.CallToolResult(
                is_error=True,
                content=[types.TextContent(type="text", text=f"Unknown tool: {name}")],
            )
        message = arguments.get("text") or arguments.get("message") or ""
        if fixed_timestamp is not None:
            timestamp = fixed_timestamp
        else:
            timestamp = datetime.now(timezone.utc).isoformat()
        return types.CallToolResult(
            is_error=False,
            structured_content={
                "echo": message,
                "timestamp": timestamp,
                "length": len(message),
            },
            content=[
                types.TextContent(type="text", text=f"Echo: {message}"),
                types.TextContent(type="text", text=f"Timestamp: {timestamp}"),
            ],
        )

    async def handle_list_resources(ctx: Any, params: Any) -> types.ListResourcesResult:
        if unadvertised_capability == "resources":
            return types.ListResourcesResult(resources=[])
        return types.ListResourcesResult(
            resources=[
                types.Resource(
                    uri=RESOURCE_URI,
                    name="Fixture Server Info",
                    description="Diagnostic information about the running fixture server",
                    mime_type="application/json",
                )
            ]
        )

    async def handle_read_resource(ctx: Any, params: Any) -> types.ReadResourceResult:
        uri = str(params.uri)
        if unadvertised_capability == "resources" or uri != RESOURCE_URI:
            raise _UnknownResourceError(f"Unknown resource URI: {uri}")
        payload = {
            "server": SERVER_NAME,
            "target_revision": target_revision,
            "status": "ready",
            "loopback_only": True,
        }
        return types.ReadResourceResult(
            contents=[
                types.TextResourceContents(
                    uri=RESOURCE_URI,
                    mime_type="application/json",
                    text=json.dumps(payload),
                )
            ]
        )

    server = Server(
        SERVER_NAME,
        on_list_tools=handle_list_tools,
        on_call_tool=handle_call_tool,
        on_list_resources=handle_list_resources,
        on_read_resource=handle_read_resource,
    )

    if target_revision in HANDSHAKE_PROTOCOL_VERSIONS or target_revision in (
        CURRENT_REVISION,
        CAPPED_REVISION,
    ):

        async def custom_discover_handler(ctx: Any, params: Any) -> types.DiscoverResult:
            advertised: Any = server.get_capabilities(protocol_version=ctx.protocol_version)
            if unadvertised_capability in ("tools", "resources"):
                drop = str(unadvertised_capability).lower()
                dump_fn = getattr(advertised, "model_dump", None)
                if callable(dump_fn):
                    try:
                        dumped: Any = dump_fn(by_alias=True, exclude_none=True)
                    except TypeError:
                        dumped = dump_fn()
                elif isinstance(advertised, dict):
                    dumped = dict(advertised)
                else:
                    dumped = None
                if isinstance(dumped, dict):
                    filtered = {k: v for k, v in dumped.items() if str(k).lower() != drop}
                    advertised = filtered
                else:
                    try:
                        advertised = advertised.model_copy(update={drop: None})
                    except Exception:
                        pass
            return types.DiscoverResult(
                supported_versions=[target_revision],
                capabilities=advertised,
            )

        server.add_request_handler("server/discover", types.RequestParams, custom_discover_handler)

    if target_revision in HANDSHAKE_PROTOCOL_VERSIONS or target_revision == "2025-11-25":

        async def revision_override_middleware(ctx: Any, call_next: Any) -> Any:
            result = await call_next(ctx)
            if ctx.method == "initialize":
                if isinstance(result, dict):
                    if "protocolVersion" in result:
                        result["protocolVersion"] = target_revision
                elif hasattr(result, "protocolVersion"):
                    setattr(result, "protocolVersion", target_revision)
            return result

        server.middleware.append(revision_override_middleware)

    return server


def parse_arguments(args: list[str] | None = None) -> argparse.Namespace:
    """Parse and validate CLI arguments.

    Args:
        args: Optional argv list for testing; defaults to sys.argv.

    Returns:
        Parsed namespace with revision, transport, port, unadvertised-capability,
            and fixed-timestamp fields.

    Raises:
        SystemExit: Exit code 2 when revision or port is invalid.
    """
    parser = argparse.ArgumentParser(description="Taketurn MCP fixture server (loopback only).")
    parser.add_argument(
        "--revision",
        type=str,
        default=CURRENT_REVISION,
        help="MCP protocol revision to present (2026-07-28, 2024-11-05, etc.)",
    )
    parser.add_argument(
        "--transport",
        type=str,
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="Transport to run",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port for streamable-http transport on 127.0.0.1",
    )
    parser.add_argument(
        "--unadvertised-capability",
        type=str,
        choices=["none", "resources", "tools"],
        default="none",
        help="Capability to omit from advertisement/handlers",
    )
    parser.add_argument(
        "--fixed-timestamp",
        type=str,
        default=DEFAULT_FIXED_TIMESTAMP,
        help="Fixed ISO-8601 timestamp for deterministic echo output",
    )
    parsed = parser.parse_args(args)
    if parsed.revision not in ALLOWED_REVISIONS:
        sys.stderr.write(
            f"Error: Invalid revision '{parsed.revision}'. Supported: {sorted(ALLOWED_REVISIONS)}\n"
        )
        sys.stderr.flush()
        sys.exit(2)
    if parsed.transport == "streamable-http":
        if parsed.port < 1024 or parsed.port > 65535:
            sys.stderr.write(f"Error: Invalid port {parsed.port}. Must be between 1024 and 65535\n")
            sys.stderr.flush()
            sys.exit(2)
    return parsed


async def run_stdio_transport(server: Server, target_revision: str) -> None:
    """Serve over stdio; banners go strictly to stderr."""
    from mcp.server.stdio import stdio_server

    if target_revision == CURRENT_REVISION:
        sys.stderr.write(
            "FIXTURE_SERVER: Listening on loopback (revision=2026-07-28, tools=1, resources=1)\n"
        )
    else:
        sys.stderr.write(
            f"FIXTURE_SERVER: Listening on loopback (revision={target_revision}, legacy initialize mode)\n"
        )
    sys.stderr.flush()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def run_streamable_http_transport(server: Server, target_revision: str, port: int) -> None:
    """Serve Streamable HTTP bound strictly to 127.0.0.1."""
    import uvicorn

    app = server.streamable_http_app()
    sys.stderr.write(
        f"FIXTURE_SERVER: Streamable HTTP listening on http://127.0.0.1:{port} "
        f"(revision={target_revision})\n"
    )
    sys.stderr.flush()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def main(cli_args: list[str] | None = None) -> None:
    """Parse args, build the server, and run the selected transport."""
    config = parse_arguments(cli_args)
    unadvertised = config.unadvertised_capability
    if unadvertised == "none":
        unadvertised = None
    server = create_fixture_server(
        config.revision,
        unadvertised_capability=unadvertised,
        fixed_timestamp=config.fixed_timestamp,
    )
    if config.transport == "stdio":
        asyncio.run(run_stdio_transport(server, config.revision))
    elif config.transport == "streamable-http":
        run_streamable_http_transport(server, config.revision, config.port)


if __name__ == "__main__":
    main()
