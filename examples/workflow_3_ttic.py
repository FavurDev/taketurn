"""Workflow 3: TTIC session lifecycle example."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from taketurn import OperationTiming, StorageManager, TakeTurn
from taketurn.session import SessionRegistry


class TticMockTarget:
    """Minimal in-script target double for workflow 3."""

    def __init__(self) -> None:
        self._key: str = "ttic_instrumented_app"

    def target_key(self) -> str:
        """Return the stable target identity."""
        return self._key

    def required_capabilities(self) -> frozenset[str]:
        """Return required capabilities (none)."""
        return frozenset()

    async def execute(
        self, op: str, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Execute an operation and report success."""
        return {"status": "SUCCESS", "op": op, "received_payload": dict(payload)}

    async def release(self) -> None:
        """Release TakeTurn-owned holds (no-op)."""
        return None


def main() -> int:
    """Run workflow 3 against an ephemeral storage root."""
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        storage: StorageManager = StorageManager(client.config)
        sessions: SessionRegistry = SessionRegistry(storage_manager=storage)
        print("[WORKFLOW 3] TakeTurn facade initialized for TTIC workflow")
        # [PHASE 5 NOT YET AVAILABLE]: start loopback listener and handshake
        target: TticMockTarget = TticMockTarget()
        session_id = sessions.create(target=target)
        print(f"[WORKFLOW 3] Created session for TTIC target: {session_id}")
        active_sessions = sessions.list_active()
        print(f"[WORKFLOW 3] Active sessions count: {len(active_sessions)}")
        # [PHASE 5 NOT YET AVAILABLE]: wait for hello handshake from target
        timing: OperationTiming = OperationTiming(before_ms=10, after_ms=10)
        result: Mapping[str, object] = sessions.execute(
            session_id=session_id,
            op="ttic_action_dispatch",
            payload={"command": "navigate", "url": "internal://settings"},
            timing=timing,
        )
        print(f"[WORKFLOW 3] Executed operation under TTIC session: {result['status']}")
        close_report = sessions.close(session_id=session_id)
        print(
            f"[WORKFLOW 3] Closed TTIC session: already_closed={close_report.already_closed}"
        )
        client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
