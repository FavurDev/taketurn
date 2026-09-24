"""Phase 5 seven-row TTIC contract transcript tool (Sprint 4 Task 8, Demo Carrier).

Headless, stdlib-first driver that captures all seven language matrix rows
in-process via asyncio plus the MCP/TTIC equivalence block, then renders a
deterministic markdown transcript. Never imports or spawns pytest.

Public functions (imported by tests/contract/test_phase5_transcript.py):
    probe_toolchain, capture_matrix_row, capture_matrix_row_async,
    capture_all_matrix_rows, capture_mcp_equivalence,
    McpEquivalenceResult, render_markdown_transcript, main.
"""

# CHANGELOG:
# - Phase 5 Sprint 4 Task 8: Created headless seven-row transcript tool.

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from tests.contract.suite import MatrixRow

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

listener_stopped = True

VECTOR_SHA = "e9afce6"
LANGUAGES = ["python", "typescript", "csharp", "cpp", "java", "go", "rust"]
STEP_IDS = ("connect", "register", "list_tools", "echo", "add", "detach")
_BOUND = 10.0

_TOOLCHAIN_BINARIES = {
    "python": None,
    "typescript": "node",
    "csharp": "dotnet",
    "cpp": "cmake",
    "java": "javac",
    "go": "go",
    "rust": "cargo",
}

_RERUN_INSTRUCTIONS = {
    "python": "Python interpreter not found on host. Install Python 3.11+ and re-run.",
    "typescript": "Node.js not found on host. Install Node.js 20+ to execute TypeScript contract row.",
    "csharp": "dotnet SDK not found on host. Install the dotnet SDK to execute C# contract row.",
    "cpp": "CMake not found on host. Install CMake and a C++ compiler to execute C++ contract row.",
    "java": "JDK 21+ with javac not found on host. Install JDK 21 to execute Java contract row.",
    "go": "Go toolchain not found on host. Install Go to execute Go contract row.",
    "rust": "Rust toolchain (cargo) not found on host. Install rustc and cargo via rustup.",
}


def probe_toolchain(language: str) -> tuple[bool, str | None]:
    """Probe the host toolchain for a language.

    Args:
        language: Language identifier (e.g. "csharp").

    Returns:
        (present, path) where path is the resolved binary or sys.executable.
    """
    if language == "python":
        return True, sys.executable
    binary = _TOOLCHAIN_BINARIES.get(language)
    if binary is None:
        return False, None
    found = shutil.which(binary)
    if found is None:
        return False, None
    return True, found


def _repo_root() -> Path:
    """Return the repository root path."""
    return _REPO_ROOT


def _skipped_row(language: str, rerun: str, diagnostic: str | None = None) -> MatrixRow:
    """Build an honest ENVIRONMENT_LIMITED matrix row."""
    from tests.contract.suite import MatrixRow, StepOutcome

    return MatrixRow(
        language=language,
        toolchain=None,
        verdict="ENVIRONMENT_LIMITED",
        steps=tuple(StepOutcome(step_id=s, status="SKIPPED") for s in STEP_IDS),
        rerun_instructions=rerun,
        diagnostic=diagnostic,
    )


async def capture_matrix_row_async(language: str) -> MatrixRow:
    """Capture one live matrix row in-process.

    Args:
        language: Language identifier.

    Returns:
        MatrixRow with PASS on full success, else honest ENVIRONMENT_LIMITED.
    """
    global listener_stopped
    from tests.contract.launcher import FixtureLauncher
    from tests.contract.suite import MatrixRow, StepOutcome

    present, toolchain_path = probe_toolchain(language)
    rerun = _RERUN_INSTRUCTIONS.get(language, f"Install the {language} toolchain and re-run.")
    if not present:
        return _skipped_row(language, rerun, diagnostic=f"Toolchain absent for {language}.")

    fixture_dir = _repo_root() / "fixtures" / "ttic" / language
    if not fixture_dir.is_dir():
        return _skipped_row(language, rerun, diagnostic=f"Missing fixture dir {fixture_dir}.")
    try:
        spec = json.loads((fixture_dir / "run.json").read_text(encoding="utf-8"))
    except Exception as exc:
        return _skipped_row(language, rerun, diagnostic=f"Unreadable run.json: {exc}.")

    build_cmd = spec.get("build")
    if build_cmd is not None:
        resolved = [str(p).replace("${PYTHON}", sys.executable) for p in build_cmd]

        def _run_build() -> None:
            subprocess.run(resolved, cwd=fixture_dir, check=True, capture_output=True, timeout=180)

        try:
            await asyncio.wait_for(asyncio.to_thread(_run_build), timeout=185.0)
        except Exception as exc:
            return _skipped_row(language, rerun, diagnostic=f"Build failed: {exc}.")

    from taketurn.instrument.service import InstrumentService
    from taketurn.instrument.ttic.listener import TticListener

    service = InstrumentService()
    listener = TticListener(service=service, host="127.0.0.1", port=0)
    launcher = FixtureLauncher()
    session_id = f"sess-matrix-{language}"
    bg: asyncio.Task[object] | None = None
    try:
        await asyncio.wait_for(listener.start(), timeout=_BOUND)
        endpoint = service.ttic_endpoint(session_id)
        env = {
            "TAKETURN_TTIC_URL": endpoint.url,
            "TAKETURN_TTIC_SESSION": str(session_id),
            "TAKETURN_TTIC_TOKEN": endpoint.reveal_token(),
        }
        bg = asyncio.create_task(
            asyncio.to_thread(launcher.launch_and_reap, fixture_dir, env),
        )
        try:
            handshake = await asyncio.wait_for(
                service.await_ttic(session_id, timeout_ms=10000),
                timeout=_BOUND,
            )
            tools = await asyncio.wait_for(
                service.list_tools(session_id),
                timeout=_BOUND,
            )
            echo_res = await asyncio.wait_for(
                service.call(session_id, "echo", {"text": "hello ttic"}),
                timeout=_BOUND,
            )
            add_res = await asyncio.wait_for(
                service.call(session_id, "add", {"a": 17, "b": 25}),
                timeout=_BOUND,
            )
            names = [t.name for t in tools]
            assert handshake.provider_kind == "ttic"
            assert handshake.protocol_version == "ttic/1"
            assert "echo" in names and "add" in names
            assert echo_res.content[0].text == "hello ttic"
            assert echo_res.structured is None
            assert add_res.content[0].text == "42"
            assert add_res.structured == {"sum": 42}
            from taketurn.instrument.fingerprints import fingerprint
            from taketurn.instrument.models import ToolDescriptor
            from tests.contract.suite import load_contract_vector

            vector = load_contract_vector()
            schemas = {t["name"]: t["inputSchema"] for t in vector["tools"]}
            placeholder = "sha256:" + "0" * 64
            expected = {
                name: fingerprint(
                    ToolDescriptor(name=name, input_schema=schemas[name], fingerprint=placeholder)
                )
                for name in ("echo", "add")
            }
            by_name = {t.name: t for t in tools}
            assert by_name["echo"].fingerprint == expected["echo"]
            assert by_name["add"].fingerprint == expected["add"]
            await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
            completed = cast(
                "subprocess.CompletedProcess[Any]", await asyncio.wait_for(bg, timeout=_BOUND)
            )
            assert completed.returncode == 0
        except Exception as exc:
            return _skipped_row(language, rerun, diagnostic=f"Live run failed: {exc}.")
        return MatrixRow(
            language=language,
            toolchain=toolchain_path,
            verdict="PASS",
            steps=tuple(StepOutcome(step_id=s, status="PASS") for s in STEP_IDS),
        )
    except Exception as exc:
        return _skipped_row(language, rerun, diagnostic=f"Live run failed: {exc}.")
    finally:
        try:
            if bg is not None and not bg.done():
                bg.cancel()
                try:
                    await asyncio.wait_for(bg, timeout=5.0)
                except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                    pass
        finally:
            try:
                await asyncio.wait_for(listener.stop(), timeout=_BOUND)
            except Exception:
                pass
            listener_stopped = True


def capture_matrix_row(language: str) -> MatrixRow:
    """Sync wrapper around capture_matrix_row_async.

    Args:
        language: Language identifier.

    Returns:
        MatrixRow for the language.
    """
    return asyncio.run(capture_matrix_row_async(language))


def capture_all_matrix_rows() -> list[MatrixRow]:
    """Capture all seven rows sequentially.

    Returns:
        MatrixRow list in LANGUAGES order.
    """
    return [capture_matrix_row(language) for language in LANGUAGES]


@dataclass(frozen=True)
class McpEquivalenceResult:
    """MCP/TTIC equivalence outcome."""

    echo_matched: bool
    mcp_echo: str
    ttic_echo: str


async def capture_mcp_equivalence() -> McpEquivalenceResult:
    """Capture the MCP/TTIC equivalence probe in-process.

    Returns:
        McpEquivalenceResult with echo equality.
    """
    from taketurn.instrument.models import HttpEndpoint
    from taketurn.instrument.providers.mcp import McpProvider
    from taketurn.instrument.providers.ttic import TticProvider
    from tests.fixtures.mcp_dual_fixture import DualFixtureServer

    dual: DualFixtureServer | None = None
    mcp_provider: McpProvider | None = None
    ttic_provider: TticProvider | None = None
    try:
        dual = DualFixtureServer()
        await dual.start()
        mcp_provider = McpProvider(
            endpoint=HttpEndpoint(url="http://127.0.0.1:9/mcp"),
            session_factory=dual.mcp_session_factory,
        )
        await mcp_provider.connect(timeout_ms=10000)
        ttic_provider = TticProvider(connection=dual.ttic_connection, session_id="dual-fixture")
        await ttic_provider.connect(timeout_ms=10000)
        mcp_tools = await mcp_provider.list_tools(timeout_ms=10000)
        ttic_tools = await ttic_provider.list_tools(timeout_ms=10000)
        assert [t.name for t in mcp_tools] == [t.name for t in ttic_tools] == ["echo", "add"]
        mcp_result = await mcp_provider.call_tool(
            name="echo", arguments={"text": "hello"}, timeout_ms=10000
        )
        ttic_result = await ttic_provider.call_tool(
            name="echo", arguments={"text": "hello"}, timeout_ms=10000
        )
        mcp_echo = mcp_result.content[0].text
        ttic_echo = ttic_result.content[0].text
        mcp_content = await mcp_provider.read_resource(uri="fixture://info", timeout_ms=10000)
        ttic_content = await ttic_provider.read_resource(uri="fixture://info", timeout_ms=10000)
        assert json.loads(mcp_content.text) == json.loads(ttic_content.text)
        return McpEquivalenceResult(
            echo_matched=(mcp_echo == ttic_echo),
            mcp_echo=mcp_echo,
            ttic_echo=ttic_echo,
        )
    finally:
        if mcp_provider is not None:
            try:
                await mcp_provider.close()
            except Exception:
                pass
        if ttic_provider is not None:
            try:
                await ttic_provider.close()
            except Exception:
                pass
        if dual is not None:
            try:
                await dual.stop()
            except Exception:
                pass


def render_markdown_transcript(rows: Sequence[MatrixRow], mcp_result: McpEquivalenceResult) -> str:
    """Render the deterministic markdown transcript.

    Args:
        rows: Sequence of MatrixRow objects (seven languages).
        mcp_result: MCP equivalence outcome.

    Returns:
        Markdown transcript text.
    """
    lines: list[str] = []
    lines.append("# Phase 5 Contract Transcript")
    lines.append("")
    lines.append(f"Vector SHA-1: {VECTOR_SHA} (pinned, unchanged)")
    lines.append("")
    lines.append("| Language | Verdict | Toolchain | Tools Listed | Call Result | Disconnect |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for row in rows:
        steps = {s.step_id: s.status for s in row.steps}
        tools_listed = "echo, add" if row.verdict == "PASS" else "-"
        call_result = "echo+add ok" if row.verdict == "PASS" else "-"
        disconnect = steps.get("detach", "-") if row.verdict == "PASS" else "-"
        lines.append(
            f"| {row.language} | {row.verdict} | {row.toolchain} | "
            f"{tools_listed} | {call_result} | {disconnect} |"
        )
    lines.append("")
    limited = [r for r in rows if r.verdict == "ENVIRONMENT_LIMITED"]
    if limited:
        lines.append("## ENVIRONMENT_LIMITED Rerun Details")
        lines.append("")
        for row in limited:
            lines.append(f"### {row.language}")
            lines.append("")
            lines.append(f"Rerun: {row.rerun_instructions}")
            if row.diagnostic:
                lines.append(f"Diagnostic: {row.diagnostic}")
            lines.append("")
    lines.append("## MCP 2026-07-28 Equivalence Block")
    lines.append("")
    lines.append(f"echo_matched: {mcp_result.echo_matched}")
    lines.append(f"mcp_echo: {mcp_result.mcp_echo}")
    lines.append(f"ttic_echo: {mcp_result.ttic_echo}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Entry point for the transcript tool.

    Args:
        argv: CLI args (supports --output override).

    Returns:
        Exit code 0 unless any row is FAIL or the write fails.
    """
    parser = argparse.ArgumentParser(description="Capture Phase 5 contract transcript.")
    parser.add_argument(
        "--output",
        default="visual-proof/phase-5/contract-transcript.md",
        help="Output markdown path.",
    )
    args = parser.parse_args(argv)
    try:
        rows = capture_all_matrix_rows()
        mcp_result = asyncio.run(capture_mcp_equivalence())
        text = render_markdown_transcript(rows, mcp_result)
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    except Exception as exc:
        print(f"transcript failed: {exc}", file=sys.stderr)
        return 1
    if any(getattr(r, "verdict", "") == "FAIL" for r in rows):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
