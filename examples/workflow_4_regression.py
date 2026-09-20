"""Workflow 4: regression replay session lifecycle example."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from taketurn import OperationTiming, StorageManager, TakeTurn
from taketurn.session import SessionRegistry


class RegressionAppTarget:
    """Minimal in-script target double for workflow 4."""

    def __init__(self) -> None:
        self._key: str = "regression_target_app"

    def target_key(self) -> str:
        """Return the stable target identity."""
        return self._key

    def required_capabilities(self) -> frozenset[str]:
        """Return required capabilities (none)."""
        return frozenset()

    async def execute(
        self, op: str, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Execute a regression step and report OK status."""
        return {"status": "OK", "op": op, "step": payload.get("step")}

    async def release(self) -> None:
        """Release TakeTurn-owned holds (no-op)."""
        return None


def main() -> int:
    """Run workflow 4 against an ephemeral storage root."""
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        storage: StorageManager = StorageManager(client.config)
        sessions: SessionRegistry = SessionRegistry(storage_manager=storage)
        print("[WORKFLOW 4] TakeTurn facade initialized for regression workflow")
        # [PHASE 6 NOT YET AVAILABLE]: start run recorder session
        target: RegressionAppTarget = RegressionAppTarget()
        session_id = sessions.create(target=target)
        print(f"[WORKFLOW 4] Created session for test run: {session_id}")
        step_timing: OperationTiming = OperationTiming(before_ms=20, after_ms=10)
        res_1: Mapping[str, object] = sessions.execute(
            session_id=session_id,
            op="step_1_login",
            payload={"step": 1, "user": "test_runner"},
            timing=step_timing,
        )
        print(f"[WORKFLOW 4] Step 1 executed: {res_1['status']}")
        res_2: Mapping[str, object] = sessions.execute(
            session_id=session_id,
            op="step_2_checkout",
            payload={"step": 2, "item": "item_abc"},
            timing=step_timing,
        )
        print(f"[WORKFLOW 4] Step 2 executed: {res_2['status']}")
        # [PHASE 6 NOT YET AVAILABLE]: finalize run package
        # [PHASE 8 NOT YET AVAILABLE]: generate standalone pytest regression suite
        close_report = sessions.close(session_id=session_id)
        print(
            f"[WORKFLOW 4] Test session finalized. Warnings: {len(close_report.warnings)}"
        )
        client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
