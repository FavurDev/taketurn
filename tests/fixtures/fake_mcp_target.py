"""Protocol-conforming test double specialized for MCP connection shapes."""

from __future__ import annotations

from collections.abc import Mapping


class FakeMcpTarget:
    """Protocol-conforming test double specialized for MCP connection definition shapes."""

    endpoint: str
    connection_id: str
    target_id: str
    alive: bool
    release_count: int
    markers: list[str]
    call_log: list[tuple[str, Mapping[str, object]]]

    def __init__(
        self,
        endpoint: str = "mcp://local/test_server",
        connection_id: str = "con_fake_mcp_1",
    ) -> None:
        """Initialize the fake MCP target.

        Args:
            endpoint: MCP endpoint URI.
            connection_id: MCP connection identifier.

        Raises:
            ValueError: If endpoint or connection_id is empty.
        """
        if not endpoint or not connection_id:
            raise ValueError("connection_id and endpoint must be non-empty")
        self.endpoint = endpoint
        self.connection_id = connection_id
        self.target_id = f"{endpoint}#{connection_id}"
        self.alive = True
        self.release_count = 0
        self.markers: list[str] = []
        self.call_log: list[tuple[str, Mapping[str, object]]] = []

    def target_key(self) -> str:
        """Return connection-definition-shaped target key string."""
        return self.target_id

    def required_capabilities(self) -> frozenset[str]:
        """Return required capabilities (empty frozenset)."""
        return frozenset()

    async def execute(
        self, op: str, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Simulate MCP operation execution without network or process creation."""
        self.call_log.append((op, dict(payload)))
        marker = f"mcp_execute:{op}:{len(self.call_log)}"
        self.markers.append(marker)
        return {
            "status": "ok",
            "op": op,
            "target_key": self.target_id,
            "endpoint": self.endpoint,
            "connection_id": self.connection_id,
            "result": payload,
            "simulated": True,
        }

    async def release(self) -> None:
        """Increment release count idempotently."""
        self.release_count += 1
        self.markers.append(f"mcp_release:{self.release_count}")
