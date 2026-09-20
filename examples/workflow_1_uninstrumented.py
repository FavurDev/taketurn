"""Workflow 1: uninstrumented GUI session lifecycle example."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from taketurn import OperationTiming, StorageManager, TakeTurn
from taketurn.session import SessionRegistry


class ExampleTarget:
    """Minimal in-script target double for workflow 1."""

    def __init__(self) -> None:
        self._key: str = "uninstrumented_app_target"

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
    """Run workflow 1 against an ephemeral storage root."""
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        storage: StorageManager = StorageManager(client.config)
        sessions: SessionRegistry = SessionRegistry(storage_manager=storage)
        print("[WORKFLOW 1] TakeTurn facade initialized")
        # [PHASE 3 NOT YET AVAILABLE]: target discovery via facade
        # [PHASE 3 NOT YET AVAILABLE]: window = client.window.find(title="Calculator")
        target: ExampleTarget = ExampleTarget()
        session_id = sessions.create(target=target)
        print(f"[WORKFLOW 1] Session created with ID: {session_id}")
        # [PHASE 3 NOT YET AVAILABLE]: window focus and observation capture
        timing: OperationTiming = OperationTiming(before_ms=50, after_ms=25)
        result: Mapping[str, object] = sessions.execute(
            session_id=session_id,
            op="click_element",
            payload={"target": "button_one", "action": "left_click"},
            timing=timing,
        )
        print(f"[WORKFLOW 1] Executed timed action: {result['status']}")
        # [PHASE 3 NOT YET AVAILABLE]: verify visual response via observation
        close_report = sessions.close(session_id=session_id)
        print(
            f"[WORKFLOW 1] Session closed. already_closed={close_report.already_closed}"
        )
        client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
