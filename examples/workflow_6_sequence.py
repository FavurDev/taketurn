"""Workflow 6: facade-only sequence workflow example.

Drives the public surface end to end, headlessly, using only names exported
from the ``taketurn`` package root: open a session with ``TakeTurn.open``,
capture interactions with ``handle.interact``, run them with
``handle.execute``, report each ``SequenceResult`` outcome (status,
failing_operation_id, per-step outcomes), and demonstrate the typed
``SessionAction`` dispatch path plus session summaries.

Expected output::

    [WORKFLOW 6] TakeTurn facade initialized
    [WORKFLOW 6] Session created: ses_...
    [WORKFLOW 6] Interaction 1 captured: in_...
    [WORKFLOW 6] Sequence result.status=completed
    [WORKFLOW 6] Sequence failing_operation_id=None
    [WORKFLOW 6] Step ... status=ok
    [WORKFLOW 6] Dispatch result status=ok
    [WORKFLOW 6] Session summary status=ACTIVE
    [WORKFLOW 6] Small-limits interaction failed honestly: code=TT-123
    [WORKFLOW 6] Session closed: already_closed=False
    [WORKFLOW 6] Cleanup completed
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 8: Created the Demo Carrier for the sequence core.
# - Phase 6 Sprint 2 Task 8: Extended the Demo Carrier with M2 serialization
#   and honest limits (interaction lock, TT-121/TT-123 boundaries, hold flow).
# - Phase 6 Sprint 3 Task 8: Added Interaction 4 (frames and evidence retention).
# - Phase 7 Sprint 2 Gauntlet 76a9ac9f: Rewrote facade-only (public imports
#   only, local headless target, SequenceResult outcome reporting).

from __future__ import annotations

import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from taketurn import SessionAction, SessionId, TakeTurn, TakeTurnError


class WorkflowSixTarget:
    """Minimal headless target double for workflow 6 (local to this example)."""

    def __init__(self) -> None:
        """Bind the stable target identity."""
        self._key: str = "workflow_6_target"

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
        """Release TakeTurn-owned holds (no-op)."""
        return


def _report_result(tag: str, result: Any) -> None:
    """Print the outcome of a sequence result.

    Args:
        tag: Workflow log tag prefix.
        result: SequenceResult with status, failing_operation_id, and steps.
    """
    print(f"{tag} Sequence result.status={result.status}")
    print(f"{tag} Sequence failing_operation_id={result.failing_operation_id}")
    for step in result.steps:
        print(
            f"{tag} Step {step.operation_id} index={step.index} "
            f"{step.family}.{step.verb} status={step.status}"
        )


def main() -> int:
    """Run workflow 6 against an ephemeral storage root.

    Returns:
        Exit code: 0 on completed sequence, 2 on unexpected status.
    """
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        print("[WORKFLOW 6] TakeTurn facade initialized")
        handle = client.open(WorkflowSixTarget())
        session_id: SessionId = handle.session_id
        print(f"[WORKFLOW 6] Session created: {session_id}")
        try:
            builder = handle.interact()
            builder.window.click(at={"x": 40, "y": 40}, button="left")
            builder.window.type_text("TakeTurn sequence demo")
            builder.hold_key("shift", duration_ms=50)
            builder.wait(50)
            interaction_1 = builder.run()
            print(f"[WORKFLOW 6] Interaction 1 captured: {interaction_1.interaction_id}")
            result_1 = handle.execute(interaction_1)
            print(f"[WORKFLOW 6] SequenceResult 1: status={result_1.status}")
            _report_result("[WORKFLOW 6]", result_1)
            if result_1.status != "completed":
                print(f"[WORKFLOW 6] Unexpected status: {result_1.status}")
                return 2
            print("[WORKFLOW 6] Starting Interaction 2 (serialized)...")
            builder_2 = handle.interact()
            builder_2.window.click(at={"x": 80, "y": 80}, button="left")
            builder_2.window.type_text("Serialized step")
            interaction_2 = builder_2.run()
            print(f"[WORKFLOW 6] Interaction 2 captured: {interaction_2.interaction_id}")
            result_2 = handle.execute(interaction_2)
            print(f"[WORKFLOW 6] SequenceResult 2: status={result_2.status}")
            _report_result("[WORKFLOW 6]", result_2)
            if result_2.status != "completed":
                print(f"[WORKFLOW 6] Unexpected status: {result_2.status}")
                return 2
            dispatch_result = handle.dispatch(
                SessionAction(verb="click", payload={"x": 10, "y": 10})
            )
            print(f"[WORKFLOW 6] Dispatch result status={dispatch_result.get('status')}")
            summary = handle.get_summary()
            print(f"[WORKFLOW 6] Session summary status={summary.status.value}")
            print("[WORKFLOW 6] Starting Interaction 3 (small limits demonstration)...")
            builder_3 = handle.interact(max_runtime_ms=10)
            builder_3.wait(50)
            interaction_3 = builder_3.run()
            try:
                result_3 = client.execute(interaction_3)
                print(f"[WORKFLOW 6] Unexpected pass for small limits: status={result_3.status}")
                return 2
            except TakeTurnError as err:
                print(f"[WORKFLOW 6] Small-limits interaction failed honestly: code={err.code}")
        finally:
            close_report = handle.close()
            print(f"[WORKFLOW 6] Session closed: already_closed={close_report.already_closed}")
            client.shutdown()
            print("[WORKFLOW 6] Cleanup completed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
