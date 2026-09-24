"""Workflow 3: TTIC loopback instrumentation example."""

# CHANGELOG:
# - Phase 5 Sprint 4 Task 7: Drove TTIC python fixture through tt.instrument.

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path


class TticExampleTarget:
    """Minimal in-script target double for workflow 3.

    Attributes:
        _key: Stable target identity used by the session registry.
    """

    def __init__(self) -> None:
        self._key: str = "ttic_example_target"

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


def main() -> int:
    """Run workflow 3 against an ephemeral storage root."""
    from taketurn import TakeTurn

    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        print("[WORKFLOW 3] TakeTurn facade initialized for TTIC workflow")
        session_id = client.sessions.create(TticExampleTarget())
        print("[WORKFLOW 3] Created session for TTIC target")
        listener_handle = client.instrument.start_ttic_listener(host="127.0.0.1", port=0)
        proc: subprocess.Popen[str] | None = None
        try:
            endpoint_info = client.instrument.ttic_endpoint(session_id)
            print(f"[WORKFLOW 3] Issued TTIC endpoint at: {endpoint_info.url}")
            env: dict[str, str] = dict(os.environ)
            env["TAKETURN_TTIC_URL"] = endpoint_info.url
            env["TAKETURN_TTIC_SESSION"] = str(session_id)
            env["TAKETURN_TTIC_TOKEN"] = endpoint_info.reveal_token()
            fixture: Path = Path("fixtures/ttic/python/app.py").resolve()
            proc = subprocess.Popen(
                [sys.executable, str(fixture)],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            handshake = client.instrument.await_ttic(session_id, timeout_ms=10000)
            print(f"[WORKFLOW 3] TTIC handshake established: {handshake.provider_kind}")
            tools = client.instrument.list_tools(session_id, timeout_ms=10000)
            names: list[str] = [tool.name for tool in tools]
            print(f"[WORKFLOW 3] TTIC tools: {', '.join(names)}")
            echo_result = client.instrument.call(
                session_id,
                "echo",
                arguments={"text": "hello from workflow 3 ttic"},
                timeout_ms=10000,
            )
            echo_text: str = echo_result.content[0].text if echo_result.content else ""
            print(f"[WORKFLOW 3] TTIC echo result text: {echo_text}")
            add_result = client.instrument.call(
                session_id,
                "add",
                arguments={"a": 15, "b": 27},
                timeout_ms=10000,
            )
            structured: Mapping[str, object] | None = add_result.structured
            print(f"[WORKFLOW 3] TTIC add structured: {structured}")
            client.instrument.detach(session_id)
            print("[WORKFLOW 3] Detached TTIC provider")
        finally:
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                print("[WORKFLOW 3] Fixture subprocess reaped")
            listener_handle.stop()
            client.sessions.close(session_id)
            print("[WORKFLOW 3] Closed TTIC session")
            client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
