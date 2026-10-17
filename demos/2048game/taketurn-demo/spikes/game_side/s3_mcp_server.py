# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Game-side loopback hello-world MCP server (Phase 1 spike)."""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Callable

SPIKE_HEADER: str = "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})
DEFAULT_HOST: str = "127.0.0.1"
DEFAULT_PORT: int = 0
EXIT_NON_LOOPBACK: int = 2
TOOL_NAME: str = "hello"
TIMEOUT_KEEP_ALIVE_S: int = 5
LIMIT_CONCURRENCY: int = 8
MAX_BODY_BYTES: int = 2**20
MAX_PORT: int = 65535


class NonLoopbackHostError(ValueError):
    """Refusal for a non-loopback bind host (SP-E06)."""

    def __init__(self, host: str) -> None:
        self.host = host
        super().__init__(
            f"SP-E06: refusing non-loopback host {host}; "
            "only 127.0.0.1, ::1, localhost are permitted"
        )


def is_loopback_host(host: str) -> bool:
    """Return True iff host is in LOOPBACK_HOSTS. Never raises."""
    if not isinstance(host, str):
        return False
    return host in LOOPBACK_HOSTS


def validate_host(host: str) -> str:
    """Return host unchanged when loopback; raise NonLoopbackHostError otherwise."""
    if is_loopback_host(host):
        return host
    raise NonLoopbackHostError(host)


def format_port_line(port: int) -> str:
    """Return the single stdout line 'MCP_PORT=<port>' (no trailing newline)."""
    return f"MCP_PORT={port}"


def validate_port(port: int) -> int:
    """Return port when 0..65535; raise ValueError before any bind otherwise."""
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= MAX_PORT:
        raise ValueError(f"SP-E11: refusing out-of-range port {port!r}; expected 0..{MAX_PORT}")
    return port


def parse_args(argv: list[str] | None) -> tuple[str, int]:
    """Parse --host/--port from argv (None = sys.argv[1:]); return (host, port)."""
    parser = argparse.ArgumentParser(description="Phase 1 loopback spike MCP server.")
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help="Bind host; only loopback hosts are accepted.",
    )
    parser.add_argument(
        "--port",
        default=DEFAULT_PORT,
        type=int,
        help="Bind port; 0 selects an ephemeral port.",
    )
    args = parser.parse_args(argv)
    return (args.host, args.port)


def hello(name: str = "world") -> dict[str, str]:
    """Return {'greeting': 'hello, ' + name}."""
    return {"greeting": "hello, " + name}


def build_server() -> object:
    """Construct the MCP server and register hello with structured_output=True."""
    mcp_server_mod = importlib.import_module("mcp.server")
    server_cls = mcp_server_mod.MCPServer
    server = server_cls(
        name="s3-mcp-server",
        description="Phase 1 loopback spike server.",
    )
    server.tool(name="hello", structured_output=True)(hello)
    return server


def run_server(
    host: str,
    port: int,
    *,
    on_bound: Callable[[int], None] | None = None,
) -> int:
    """Validate host, build the app, run the port-reporting server; return exit code."""
    import asyncio

    validate_host(host)
    validate_port(port)
    mcp_server_mod = importlib.import_module("mcp.server")
    _ = mcp_server_mod.MCPServer  # resolved via build_server; kept for symmetry
    uvicorn_mod = importlib.import_module("uvicorn")

    server = build_server()
    app = server.streamable_http_app(streamable_http_path="/mcp", host=host)

    if on_bound is None:

        def _default_on_bound(bound_port: int) -> None:
            sys.stdout.write(format_port_line(bound_port) + "\n")
            sys.stdout.flush()

        callback = _default_on_bound
    else:
        callback = on_bound

    class _PortReportingServer(uvicorn_mod.Server):
        """Uvicorn server that reports the bound port after startup."""

        def __init__(self, config: object, on_bound_cb: Callable[[int], None]) -> None:
            self._on_bound_cb = on_bound_cb
            super().__init__(config)

        def _bound_port(self) -> int:
            return self.servers[0].sockets[0].getsockname()[1]

        async def startup(self, sockets: object = None) -> None:
            await super().startup(sockets)  # type: ignore[arg-type]
            self._on_bound_cb(self._bound_port())

    config = uvicorn_mod.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
        log_config=None,
        timeout_keep_alive=TIMEOUT_KEEP_ALIVE_S,
        limit_concurrency=LIMIT_CONCURRENCY,
        h11_max_incomplete_size=MAX_BODY_BYTES,
    )
    server_obj = _PortReportingServer(config, callback)
    asyncio.run(_serve(server_obj))
    return 0


async def _serve(server_obj: object) -> None:
    """Drive serve() in a coroutine so run_server stays sync-friendly."""
    try:
        await server_obj.serve()
    finally:
        shutdown = getattr(server_obj, "shutdown", None)
        if callable(shutdown):
            await shutdown()


def main(argv: list[str] | None = None, *, runner: Callable[..., int] = run_server) -> int:
    """CLI entry; return the process exit code (0 clean, 2 non-loopback)."""
    host, port = parse_args(argv)
    try:
        validate_host(host)
    except NonLoopbackHostError as exc:
        sys.stderr.write(str(exc) + "\n")
        return EXIT_NON_LOOPBACK
    try:
        return runner(host, port)
    except NonLoopbackHostError as exc:
        sys.stderr.write(str(exc) + "\n")
        return EXIT_NON_LOOPBACK
    except Exception as exc:
        sys.stderr.write(f"{exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
