"""Workflow 9: TTIC loopback reference integration example (Phase 9 Sprint 3 Task 4).

Drives the default-profile Python TTIC fixture (fixtures/ttic/python/app.py)
exclusively through the public TakeTurn facade: start a loopback listener,
create a session, issue endpoint credentials, spawn the fixture subprocess,
await the handshake, exercise echo/add plus the taketurn.readiness,
taketurn.state and taketurn.reset default-profile tools, record a run through
the public interact/execute surface, and verify catalog persistence via the
public runs list/load contract. Headless stdout reporting only.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from taketurn import TakeTurn, TakeTurnError
from taketurn.sequence.model import EvidencePolicy


class TticReferenceTarget:
    """Minimal in-script target double for workflow 9.

    Satisfies the SessionTarget protocol structurally (target_key,
    required_capabilities, async execute, async release) without importing
    test doubles or private internals.

    Attributes:
        _key: Stable target identity used by the session registry.
    """

    def __init__(self) -> None:
        self._key: str = "workflow_9_ttic_reference_target"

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


def reap_process(proc: subprocess.Popen[str] | None, timeout_seconds: float = 2.0) -> None:
    """Terminate and reap a fixture subprocess deterministically.

    Implements the terminate -> wait -> kill -> wait ladder so no orphan
    fixture process survives on any exit path.

    Args:
        proc: Fixture subprocess handle, or None when never spawned.
        timeout_seconds: Grace period after terminate before escalating.
    """
    if proc is None:
        return
    if proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=timeout_seconds)
        except Exception:  # noqa: BLE001 - reap ladder must never raise
            try:
                proc.kill()
            except Exception:  # noqa: BLE001, S110 - best-effort hard kill
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:  # noqa: BLE001, S110 - best-effort final wait
                pass


def main(argv: list[str] | None = None) -> int:
    """Run the workflow 9 TTIC reference integration end to end.

    Args:
        argv: CLI arguments (supports --timeout seconds, default 30.0).

    Returns:
        0 on success, 2 on TakeTurnError/timeout, 1 on missing fixture or
        unexpected failure.
    """
    parser = argparse.ArgumentParser(
        prog="workflow_9_ttic_reference",
        description="TakeTurn TTIC loopback reference integration (workflow 9).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Timeout in seconds for TTIC operations",
    )
    args = parser.parse_args(argv)
    timeout: float = float(args.timeout)
    timeout_ms: int = max(1, int(timeout * 1000))

    fixture: Path = (
        Path(__file__).resolve().parent.parent / "fixtures" / "ttic" / "python" / "app.py"
    )
    if not fixture.exists() or not fixture.is_file():
        print(f"error: TTIC fixture not found at {fixture}")
        return 1

    with tempfile.TemporaryDirectory(prefix="workflow_9_ttic_") as temp_dir:
        client: TakeTurn | None = None
        proc: subprocess.Popen[str] | None = None
        listener_handle = None
        exit_code = 0
        try:
            client = TakeTurn(storage_root=Path(temp_dir))
            print("[WORKFLOW 9] Starting TTIC loopback listener...")
            listener_handle = client.instrument.start_ttic_listener(host="127.0.0.1", port=0)
            print("[WORKFLOW 9] Creating session target and session...")
            target = TticReferenceTarget()
            session_id = client.sessions.create(target)
            print("[WORKFLOW 9] Issuing TTIC endpoint credentials...")
            endpoint = client.instrument.ttic_endpoint(session_id)
            env: dict[str, str] = dict(os.environ)
            env["TAKETURN_TTIC_URL"] = endpoint.url
            env["TAKETURN_TTIC_SESSION"] = str(session_id)
            env["TAKETURN_TTIC_TOKEN"] = endpoint.reveal_token()
            env["TAKETURN_FIXTURE_PROFILE"] = "baseline"
            print("[WORKFLOW 9] Launching Python TTIC fixture process...")
            proc = subprocess.Popen(
                [sys.executable, str(fixture)],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            print(f"[WORKFLOW 9] Awaiting TTIC handshake (timeout={timeout}s)...")
            handshake = client.instrument.await_ttic(session_id, timeout_ms=timeout_ms)
            print(f"[WORKFLOW 9] Handshake established: {handshake.provider_kind}")
            print("[WORKFLOW 9] Querying registered tools...")
            tools = client.instrument.list_tools(session_id, timeout_ms=timeout_ms)
            names: list[str] = [tool.name for tool in tools]
            print(f"[WORKFLOW 9] TTIC tools: {', '.join(names)}")
            print("[WORKFLOW 9] Invoking baseline tools: echo and add...")
            echo_result = client.instrument.call(
                session_id,
                "echo",
                arguments={"text": "workflow_9_online"},
                timeout_ms=timeout_ms,
            )
            echo_text: str = echo_result.content[0].text if echo_result.content else ""
            print(f"[WORKFLOW 9] echo result: {echo_text}")
            add_result = client.instrument.call(
                session_id,
                "add",
                arguments={"a": 20, "b": 22},
                timeout_ms=timeout_ms,
            )
            print(f"[WORKFLOW 9] add result: {add_result.structured}")
            print("[WORKFLOW 9] Invoking Task 1 default tools: readiness, state, reset...")
            ready_result = client.instrument.call(
                session_id,
                "taketurn.readiness",
                arguments={},
                timeout_ms=timeout_ms,
            )
            print(f"[WORKFLOW 9] taketurn.readiness result: {ready_result.structured}")
            state_result = client.instrument.call(
                session_id,
                "taketurn.state",
                arguments={},
                timeout_ms=timeout_ms,
            )
            print(f"[WORKFLOW 9] taketurn.state result: {state_result.structured}")
            reset_result = client.instrument.call(
                session_id,
                "taketurn.reset",
                arguments={"seed": 42},
                timeout_ms=timeout_ms,
            )
            print(f"[WORKFLOW 9] taketurn.reset result: {reset_result.structured}")
            print("[WORKFLOW 9] Recording interaction and executing sequence...")
            builder = client.interact(session_id, evidence=EvidencePolicy(retention="always"))
            builder.instrument.call("echo", arguments={"text": "recorded_run"})
            interaction = builder.run()
            seq_result = client.execute(interaction)
            run_id = seq_result.run_id
            print(f"run_id={run_id}")
            print("[WORKFLOW 9] Verifying catalog persistence for run...")
            summaries = client.runs.list()
            if not any(summary.run_id == run_id for summary in summaries):
                print(f"error: recorded run {run_id} missing from catalog")
                return 2
            loaded = client.runs.load(run_id)
            if loaded is None:
                print(f"error: recorded run {run_id} failed to load")
                return 2
            print("[WORKFLOW 9] Reference workflow completed successfully.")
            exit_code = 0
        except TakeTurnError as err:
            print(f"error: {err.code} {err.message}")
            exit_code = 2
        except TimeoutError as err:
            print(f"error: TT-133 Handshake timed out: {err}")
            exit_code = 2
        except Exception as err:  # noqa: BLE001 - last-resort error mapping
            print(f"error: unexpected {err}")
            exit_code = 1
        finally:
            print("[WORKFLOW 9] Cleaning up fixture process and TakeTurn client...")
            reap_process(proc)
            if listener_handle is not None:
                listener_handle.stop()
            if client is not None:
                client.shutdown()
        return exit_code


if __name__ == "__main__":
    sys.exit(main())
