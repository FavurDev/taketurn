"""Workflow 2: MCP loopback instrumentation example."""

# CHANGELOG:
# - Phase 5 Sprint 4 Task 7: Drove MCP loopback fixture through tt.instrument.

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from taketurn import ConnectionDefinition, ConnectionId, TakeTurn
from taketurn.instrument.models import StdioEndpoint
from taketurn.instrument.providers.mcp import McpProvider
from taketurn.session import SessionRegistry


class McpExampleTarget:
    """Minimal in-script target double for workflow 2.

    Attributes:
        _key: Stable target identity used by the session registry.
    """

    def __init__(self) -> None:
        self._key: str = "mcp_example_target"

    def target_key(self) -> str:
        """Return the stable target identity.

        Returns:
            Stable non-empty target key string.
        """
        return self._key

    def required_capabilities(self) -> frozenset[str]:
        """Return required capabilities (none).

        Returns:
            Empty frozenset; this double requires no gating.
        """
        return frozenset()

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        """Execute an op as a no-op success.

        Args:
            op: Operation name being dispatched.
            payload: Operation payload mapping.

        Returns:
            No-op success mapping echoing the op name.
        """
        return {"status": "ok", "op": op}

    async def release(self) -> None:
        """Release TakeTurn-owned holds (no-op).

        Returns:
            None; idempotent with no side effects.
        """
        return None


class _SilenceChildStderr:
    """Redirect OS fd 2 to devnull so stdio fixture banners stay out of stderr."""

    def __init__(self) -> None:
        self._saved: int | None = None
        self._devnull: int | None = None

    def __enter__(self) -> None:
        self._saved = os.dup(2)
        dev = os.open(os.devnull, os.O_WRONLY)
        self._devnull = dev
        os.dup2(dev, 2)

    def __exit__(self, *exc: object) -> None:
        try:
            if self._saved is not None:
                os.dup2(self._saved, 2)
        finally:
            if self._saved is not None:
                os.close(self._saved)
            if self._devnull is not None:
                os.close(self._devnull)
            self._saved = None
            self._devnull = None


def main() -> int:
    """Run workflow 2 against an ephemeral storage root."""
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        print("[WORKFLOW 2] TakeTurn facade initialized")
        definition: ConnectionDefinition = ConnectionDefinition(
            connection_id=ConnectionId("con_example_mcp_001"),
            name="local_mcp_service",
            provider_kind="mcp",
            transport="stdio",
            endpoint="probes/mcp/fixture_server.py",
            created_at=datetime.now(timezone.utc),
            secret_ref=None,
        )
        registered_id = client.connections.register(definition)
        print(f"[WORKFLOW 2] Registered MCP connection definition: {registered_id}")
        retrieved_def = client.connections.get(registered_id)
        print(f"[WORKFLOW 2] Retrieved connection name: {retrieved_def.name}")
        # Facade-gap note: TakeTurn exposes no public session accessor, so the
        # example uses the facade-owned SessionRegistry directly.
        sessions: SessionRegistry = client._sessions
        session_id = sessions.create(McpExampleTarget())
        try:
            fixture: Path = Path("probes/mcp/fixture_server.py").resolve()
            endpoint = StdioEndpoint(
                command=(
                    sys.executable,
                    str(fixture),
                    "--revision",
                    "2026-07-28",
                    "--transport",
                    "stdio",
                )
            )
            provider = McpProvider(endpoint=endpoint)
            with _SilenceChildStderr():
                client.instrument.attach_mcp(session_id, provider=provider, timeout_ms=10000)
            print("[WORKFLOW 2] Attached MCP provider: mcp")
            tools = client.instrument.list_tools(session_id, timeout_ms=10000)
            names: list[str] = [tool.name for tool in tools]
            print(f"[WORKFLOW 2] Discovered tools: {', '.join(names)}")
            result = client.instrument.call(
                session_id,
                "echo_tool",
                arguments={"message": "hello from workflow 2"},
                timeout_ms=10000,
            )
            text: str = result.content[0].text if result.content else ""
            if text.startswith("Echo: "):
                text = text[len("Echo: ") :]
            print(f"[WORKFLOW 2] Echo result text: {text}")
            resources = client.instrument.list_resources(session_id, timeout_ms=10000)
            uris: list[str] = [res.uri for res in resources]
            print(f"[WORKFLOW 2] Discovered resources: {', '.join(uris)}")
            content = client.instrument.read(session_id, uri="fixture://info", timeout_ms=10000)
            print(f"[WORKFLOW 2] Read resource content: {content.text}")
            client.instrument.detach(session_id)
            print("[WORKFLOW 2] Detached MCP provider")
        finally:
            sessions.close(session_id=session_id)
            client.shutdown()
            print("[WORKFLOW 2] Cleanup completed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
