"""Workflow 2: MCP connection definition registration example."""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from taketurn import ConnectionDefinition, ConnectionId, TakeTurn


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
            transport="streamable_http",
            endpoint="http://127.0.0.1:8000/mcp",
            created_at=datetime.now(timezone.utc),
            allow_remote=False,
            secret_ref="env:MCP_API_KEY",
            protocol_version="2026-07-28",
        )
        registered_id = client.connections.register(
            definition=definition, replace=False
        )
        print(f"[WORKFLOW 2] Registered MCP connection definition: {registered_id}")
        retrieved_def = client.connections.get(connection_id=registered_id)
        print(f"[WORKFLOW 2] Retrieved connection name: {retrieved_def.name}")
        print(f"[WORKFLOW 2] Transport: {retrieved_def.transport}")
        print(f"[WORKFLOW 2] Secret reference: {retrieved_def.secret_ref}")
        all_defs = client.connections.list()
        print(f"[WORKFLOW 2] Total registered connections in storage: {len(all_defs)}")
        # [PHASE 5 NOT YET AVAILABLE]: open live client session and call tools
        # [PHASE 5 NOT YET AVAILABLE]: mcp_session = client.instrument.connect(connection_id=registered_id)
        client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
