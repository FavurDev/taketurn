"""Workflow 6: facade-only sequence workflow example (Phase 6 Sprint 1 Task 8).

Drives the public surface end to end, headlessly: tt.sessions.create,
tt.instrument.attach_mcp with an endpoint only (ADR-610), tt.interact capture
of a mixed interaction (instrument call + click + type_text + hold_key +
wait + screenshot + read), tt.execute, and a printed SequenceResult.
Also demonstrates evidence/frames/video output via a frames-enabled,
always-retention interaction persisted with EvidenceWriter.
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 8: Created the Demo Carrier for the sequence core.
# - Phase 6 Sprint 2 Task 8: Extended the Demo Carrier with M2 serialization
#   and honest limits (interaction lock, TT-121/TT-123 boundaries, hold flow).
# - Phase 6 Sprint 3 Task 8: Added Interaction 4 (frames and evidence retention).

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from taketurn import SessionId, TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.errors import TakeTurnError
from taketurn.instrument.models import StdioEndpoint
from taketurn.sequence.evidence import EvidenceWriter
from taketurn.sequence.model import EvidencePolicy, RecordingPolicy
from taketurn.sequence.results import RunRecord


class SequenceExampleTarget:
    """Minimal in-script headless target double for workflow 6.

    Attributes:
        _key: Stable target identity used by the session registry.
    """

    def __init__(self) -> None:
        self._key: str = "sequence_example_target"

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
        """Execute a window/observe op as a no-op success.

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
    """Run workflow 6 against an ephemeral storage root.

    Returns:
        Exit code: 0 on completed sequence, 2 on unexpected status.
    """
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        print("[WORKFLOW 6] TakeTurn facade initialized")
        session_id: SessionId = client.sessions.create(SequenceExampleTarget())
        print(f"[WORKFLOW 6] Session created: {session_id}")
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
            # ADR-610: provider omitted — the service constructs McpProvider
            # from the endpoint and connects; TT-132 is never raised for it.
            with _SilenceChildStderr():
                client.instrument.attach_mcp(session_id, endpoint=endpoint, timeout_ms=10000)
            print("[WORKFLOW 6] Attached MCP provider from endpoint only")
            builder = client.interact(session_id)
            builder.instrument.call(
                "echo_tool",
                arguments={"message": "hello from workflow 6"},
                timeout_ms=10000,
            )
            builder.window.click(at={"x": 40, "y": 40}, button="left")
            builder.window.type_text("TakeTurn sequence demo")
            builder.hold_key("shift", duration_ms=50)
            builder.wait(50)
            builder.observe.screenshot(label="seq_obs")
            builder.instrument.read(uri="fixture://info", timeout_ms=10000)
            interaction_1 = builder.run()
            print(f"[WORKFLOW 6] Interaction 1 captured: {interaction_1.interaction_id}")
            result_1 = client.execute(interaction_1)
            print(f"[WORKFLOW 6] SequenceResult 1: status={result_1.status}")
            for step in result_1.steps:
                print(
                    f"[WORKFLOW 6] Step {step.operation_id} index={step.index} "
                    f"{step.family}.{step.verb} status={step.status}"
                )
            if result_1.status != "completed":
                print(f"[WORKFLOW 6] Unexpected status: {result_1.status}")
                return 2
            print("[WORKFLOW 6] Starting Interaction 2 (serialized)...")
            builder_2 = client.interact(session_id)
            builder_2.window.click(at={"x": 80, "y": 80}, button="left")
            builder_2.window.type_text("Serialized step")
            interaction_2 = builder_2.run()
            print(f"[WORKFLOW 6] Interaction 2 captured: {interaction_2.interaction_id}")
            result_2 = client.execute(interaction_2)
            print(f"[WORKFLOW 6] SequenceResult 2: status={result_2.status}")
            for step in result_2.steps:
                print(
                    f"[WORKFLOW 6] Step {step.operation_id} index={step.index} "
                    f"{step.family}.{step.verb} status={step.status}"
                )
            if result_2.status != "completed":
                print(f"[WORKFLOW 6] Unexpected status: {result_2.status}")
                return 2
            print("[WORKFLOW 6] Starting Interaction 3 (small limits demonstration)...")
            builder_3 = client.interact(session_id, max_runtime_ms=10)
            builder_3.wait(50)
            interaction_3 = builder_3.run()
            try:
                result_3 = client.execute(interaction_3)
                print(f"[WORKFLOW 6] Unexpected pass for small limits: status={result_3.status}")
                return 2
            except TakeTurnError as err:
                print(f"[WORKFLOW 6] Small-limits interaction failed honestly: code={err.code}")
            print("[WORKFLOW 6] Starting Interaction 4 (frames and evidence retention)...")
            policy_evidence = EvidencePolicy(retention="always")
            policy_recording = RecordingPolicy(
                frames=True, frame_interval_ms=250, video="if_available"
            )
            builder_4 = client.interact(
                session_id, evidence=policy_evidence, recording=policy_recording
            )
            builder_4.window.click(at={"x": 100, "y": 100}, button="left")
            builder_4.window.type_text("Frames and evidence retention")
            builder_4.wait(50)
            interaction_4 = builder_4.run()
            print(f"[WORKFLOW 6] Interaction 4 captured: {interaction_4.interaction_id}")
            result_4 = client.execute(interaction_4)
            print(f"[WORKFLOW 6] SequenceResult 4: status={result_4.status}")
            if result_4.status != "completed":
                print(f"[WORKFLOW 6] Unexpected status: {result_4.status}")
                return 2
            storage = StorageManager(storage_path)
            writer = EvidenceWriter(storage)
            record_4 = RunRecord(interaction=interaction_4, result=result_4)
            evidence_dir = writer.write(record_4, interaction_4.evidence)
            print(f"[WORKFLOW 6] Evidence directory: {evidence_dir}")
            print(f"[WORKFLOW 6] Frames captured: {result_4.frames_captured}")
            print(
                f"[WORKFLOW 6] Video outcome: status={result_4.video.status} reason={result_4.video.reason}"
            )
            client.instrument.detach(session_id)
            print("[WORKFLOW 6] Detached MCP provider")
        finally:
            close_report = client.sessions.close(session_id)
            print(f"[WORKFLOW 6] Session closed: already_closed={close_report.already_closed}")
            client.shutdown()
            print("[WORKFLOW 6] Cleanup completed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
