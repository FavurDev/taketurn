"""Standalone dual-mode loopback MCP fixture server (Phase 1, Sprint 1, Task 6).

Presents either the current revision (2026-07-28) or a deliberately older
handshake revision (default 2024-11-05) over stdio or Streamable HTTP bound
strictly to 127.0.0.1. Exposes one tool (echo_tool) and one resource
(fixture://info) for protocol-lock verification probes.

Standalone per ADR-013: imports only stdlib and the pinned mcp SDK.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created dual-mode loopback MCP fixture server for protocol-lock verification.

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from typing import Any

from mcp import types
from mcp.server import Server
from mcp.types.version import HANDSHAKE_PROTOCOL_VERSIONS

CURRENT_REVISION = "2026-07-28"
ALLOWED_REVISIONS = frozenset([CURRENT_REVISION, *HANDSHAKE_PROTOCOL_VERSIONS])
SERVER_NAME = "taketurn-mcp-fixture-server"
RESOURCE_URI = "fixture://info"


def create_fixture_server(target_revision: str) -> Server:
    """Build the fixture Server presenting target_revision.

    Args:
        target_revision: MCP protocol revision the server presents
            (CURRENT_REVISION or OLDER_REVISION).

    Returns:
        Configured Server with echo_tool, fixture://info resource,
        and the revision-presentation seam.
    """

    async def handle_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name="echo_tool",
                    description="Echoes input back with timestamp and structuredContent",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "message": {
                                "type": "string",
                                "description": "Text message to echo",
                            },
                        },
                        "required": ["message"],
                    },
                )
            ]
        )

    async def handle_call_tool(ctx: Any, params: Any) -> Any:
        name = params.name
        arguments = params.arguments or {}
        if name != "echo_tool":
            return types.CallToolResult(
                isError=True,
                content=[types.TextContent(type="text", text=f"Unknown tool: {name}")],
            )
        message = arguments.get("message") or ""
        timestamp = datetime.now(timezone.utc).isoformat()
        return types.CallToolResult(
            structuredContent={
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
        return types.ListResourcesResult(
            resources=[
                types.Resource(
                    uri=RESOURCE_URI,
                    name="Fixture Server Info",
                    description="Diagnostic information about the running fixture server",
                    mimeType="application/json",
                )
            ]
        )

    async def handle_read_resource(ctx: Any, params: Any) -> types.ReadResourceResult:
        uri = str(params.uri)
        if uri != RESOURCE_URI:
            raise ValueError(f"Unknown resource URI: {uri}")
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
                    mimeType="application/json",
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

    if target_revision in HANDSHAKE_PROTOCOL_VERSIONS:

        async def custom_discover_handler(
            ctx: Any, params: Any
        ) -> types.DiscoverResult:
            return types.DiscoverResult(
                supported_versions=[target_revision],
                capabilities=server.get_capabilities(
                    protocol_version=ctx.protocol_version
                ),
            )

        server.add_request_handler(
            "server/discover", types.RequestParams, custom_discover_handler
        )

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
        Parsed namespace with revision, transport, and port fields.

    Raises:
        SystemExit: Exit code 2 when revision or port is invalid.
    """
    parser = argparse.ArgumentParser(
        description="Taketurn MCP fixture server (loopback only)."
    )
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
    parsed = parser.parse_args(args)
    if parsed.revision not in ALLOWED_REVISIONS:
        sys.stderr.write(
            f"Error: Invalid revision '{parsed.revision}'. Supported: {sorted(ALLOWED_REVISIONS)}\n"
        )
        sys.stderr.flush()
        sys.exit(2)
    if parsed.transport == "streamable-http":
        if parsed.port < 1024 or parsed.port > 65535:
            sys.stderr.write(
                f"Error: Invalid port {parsed.port}. Must be between 1024 and 65535\n"
            )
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


def run_streamable_http_transport(
    server: Server, target_revision: str, port: int
) -> None:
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
    server = create_fixture_server(config.revision)
    if config.transport == "stdio":
        asyncio.run(run_stdio_transport(server, config.revision))
    elif config.transport == "streamable-http":
        run_streamable_http_transport(server, config.revision, config.port)


if __name__ == "__main__":
    main()
