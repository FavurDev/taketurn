"""Workflow 7: facade-only replay workflow example.

Drives the public surface end to end, headlessly, using only names exported
from the ``taketurn`` package root: record a sequence with
``handle.interact`` / ``handle.execute``, inspect it via ``client.runs.list``
and ``client.runs.load``, replay it into a fresh session with
``client.runs.replay``, compare original and replay with
``client.runs.compare``, and demonstrate an honest replay refusal with
guaranteed session cleanup in a ``finally`` block.

Expected output::

    [WORKFLOW 7] TakeTurn facade initialized
    [WORKFLOW 7] Session 1 created: ses_...
    [WORKFLOW 7] Interaction captured: in_...
    [WORKFLOW 7] SequenceResult 1: status=completed
    [WORKFLOW 7] Sequence result.status=completed
    [WORKFLOW 7] Sequence failing_operation_id=None
    [WORKFLOW 7] Step ... status=ok
    [WORKFLOW 7] Session 1 closed: already_closed=False
    [WORKFLOW 7] Catalog summaries count=...
    [WORKFLOW 7] Loaded package run_id=... schema_version=1
    [WORKFLOW 7] Session 2 created for replay: ses_...
    [WORKFLOW 7] SequenceResult 2 (replay): status=completed
    [WORKFLOW 7] Session 2 closed: already_closed=False
    [WORKFLOW 7] Comparison verdict: equivalent=True
    [WORKFLOW 7] Comparison differences count=0
    [WORKFLOW 7] Session 3 created for refusal demonstration: ses_...
    [WORKFLOW 7] Replay refused honestly: code=TT-...
    [WORKFLOW 7] Session 3 closed in finally: already_closed=...
    [WORKFLOW 7] Cleanup completed: runtime_stopped=True
"""

# CHANGELOG:
# - Phase 7 Sprint 4 Task 4: Created the facade-only replay example
#   (record -> list -> load -> replay -> compare -> refusal cleanup).

from __future__ import annotations

import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from taketurn import SessionId, TakeTurn, TakeTurnError
from taketurn.sequence.model import EvidencePolicy


class WorkflowSevenTarget:
    """Minimal headless target double for workflow 7 (local to this example)."""

    def __init__(self) -> None:
        """Bind the stable target identity."""
        self._key: str = "workflow_7_target"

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


def main(argv: Sequence[str] | None = None) -> int:
    """Run workflow 7 against an ephemeral storage root.

    Args:
        argv: Optional argument vector (accepted for CLI symmetry; unused).

    Returns:
        Exit code: 0 on completed sequence, 2 on unexpected status.
    """
    _ = argv
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        print("[WORKFLOW 7] TakeTurn facade initialized")

        # 1. Record original sequence.
        handle_1 = client.open(WorkflowSevenTarget())
        session_1_id: SessionId = handle_1.session_id
        print(f"[WORKFLOW 7] Session 1 created: {session_1_id}")
        try:
            builder = handle_1.interact(evidence=EvidencePolicy(retention="always"))
            builder.window.click(at={"x": 50, "y": 50}, button="left")
            builder.window.type_text("TakeTurn replay proof")
            builder.wait(50)
            interaction = builder.run()
            print(f"[WORKFLOW 7] Interaction captured: {interaction.interaction_id}")
            result_1 = handle_1.execute(interaction)
            print(f"[WORKFLOW 7] SequenceResult 1: status={result_1.status}")
            _report_result("[WORKFLOW 7]", result_1)
            if result_1.status != "completed":
                print(f"[WORKFLOW 7] Unexpected execution status: {result_1.status}")
                return 2
            recorded_run_id = result_1.run_id
        finally:
            close_report_1 = handle_1.close()
            print(f"[WORKFLOW 7] Session 1 closed: already_closed={close_report_1.already_closed}")

        # 2. Enumerate and load through tt.runs facade.
        summaries = client.runs.list()
        print(f"[WORKFLOW 7] Catalog summaries count={len(summaries)}")
        if not any(summary.run_id == recorded_run_id for summary in summaries):
            print("[WORKFLOW 7] Recorded run missing from catalog list")
            return 2
        loaded_package = client.runs.load(recorded_run_id)
        print(
            f"[WORKFLOW 7] Loaded package run_id={loaded_package.run_id} "
            f"schema_version={loaded_package.package_schema_version}"
        )
        if loaded_package.package_schema_version != 1:
            print(f"[WORKFLOW 7] Invalid schema version: {loaded_package.package_schema_version}")
            return 2

        # 3. Replay into a fresh session.
        handle_2 = client.open(WorkflowSevenTarget())
        session_2_id: SessionId = handle_2.session_id
        print(f"[WORKFLOW 7] Session 2 created for replay: {session_2_id}")
        try:
            replay_result = client.runs.replay(recorded_run_id, session_id=session_2_id)
            print(f"[WORKFLOW 7] SequenceResult 2 (replay): status={replay_result.status}")
            _report_result("[WORKFLOW 7]", replay_result)
            if replay_result.status != "completed":
                print(f"[WORKFLOW 7] Unexpected replay status: {replay_result.status}")
                return 2
            replay_run_id = replay_result.run_id
        finally:
            close_report_2 = handle_2.close()
            print(f"[WORKFLOW 7] Session 2 closed: already_closed={close_report_2.already_closed}")

        # 4. Compare original and replay runs.
        comparison = client.runs.compare(recorded_run_id, replay_run_id)
        print(f"[WORKFLOW 7] Comparison verdict: equivalent={comparison.equivalent}")
        print(f"[WORKFLOW 7] Comparison differences count={len(comparison.differences)}")
        if comparison.equivalent is not True or len(comparison.differences) != 0:
            print("[WORKFLOW 7] Comparison failed equivalence check")
            return 2

        # 5. Demonstrate honest refusal path with guaranteed session cleanup.
        handle_3 = client.open(WorkflowSevenTarget())
        session_3_id: SessionId = handle_3.session_id
        print(f"[WORKFLOW 7] Session 3 created for refusal demonstration: {session_3_id}")
        try:
            handle_3.close()
            unexpected_result = client.runs.replay(recorded_run_id, session_id=session_3_id)
            print(f"[WORKFLOW 7] Unexpected pass on refusal path: {unexpected_result}")
            return 2
        except TakeTurnError as err:
            print(f"[WORKFLOW 7] Replay refused honestly: code={err.code}")
        finally:
            close_report_3 = handle_3.close()
            print(
                "[WORKFLOW 7] Session 3 closed in finally: "
                f"already_closed={close_report_3.already_closed}"
            )

        shutdown_report = client.shutdown(timeout_s=5.0)
        print(f"[WORKFLOW 7] Cleanup completed: runtime_stopped={shutdown_report.runtime_stopped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
