# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Headless TDD red-phase suite for the future spikes.s3_mcp_probe (stub facade + fake Popen)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

import spikes.s3_mcp_probe as probe
from spikes._common import GameProcess


class ProviderHandshakeStub:
    """Minimal ProviderHandshake double (provider_kind, protocol_version)."""

    def __init__(self, provider_kind: str = "mcp", protocol_version: str = "2026-07-28") -> None:
        self.provider_kind = provider_kind
        self.protocol_version = protocol_version


class ToolDescriptorStub:
    """Minimal ToolDescriptor double (name)."""

    def __init__(self, name: str) -> None:
        self.name = name


class ContentBlockStub:
    """Minimal ContentBlock double (text)."""

    def __init__(self, text: str | None) -> None:
        self.text = text


class ToolResultStub:
    """Minimal ToolResult double (content tuple, is_error)."""

    def __init__(self, text: str = "ok", is_error: bool = False) -> None:
        self.content = (ContentBlockStub(text),)
        self.is_error = is_error


class StubFacade:
    """Stubbed TakeTurn double; defaults are the pass path."""

    def __init__(
        self,
        *,
        protocol_version: str = "2026-07-28",
        tool_names: tuple[str, ...] = ("hello",),
        call_is_error: bool = False,
        call_text: str = "ok",
        detach_raises: bool = False,
    ) -> None:
        self.protocol_version = protocol_version
        self.tool_names = tool_names
        self.call_is_error = call_is_error
        self.call_text = call_text
        self.detach_raises = detach_raises
        self.attach_calls = 0
        self.tool_calls: list[dict] = []
        self.detach_calls = 0
        self.shutdown_calls: list[float] = []
        self.sessions = self._SessionsStub(self)
        self.instrument = self._InstrumentStub(self)

    def shutdown(self, timeout_s: float = 5) -> None:
        # Arrange/Act helper seam
        self.shutdown_calls.append(timeout_s)

    class _SessionsStub:
        def __init__(self, parent: StubFacade) -> None:
            self.parent = parent
            self.targets: list[object] = []

        def create(self, target: object) -> str:
            self.targets.append(target)
            return "session-1"

    class _InstrumentStub:
        def __init__(self, parent: StubFacade) -> None:
            self.parent = parent

        def attach_mcp(self, session_id: str, endpoint: object = None, provider: object = None,
                       timeout_ms: int = 5000, *, connection: object = None) -> ProviderHandshakeStub:
            self.parent.attach_calls += 1
            return ProviderHandshakeStub(protocol_version=self.parent.protocol_version)

        def list_tools(self, session_id: str, instrument: object = None,
                       timeout_ms: int = 5000) -> tuple[ToolDescriptorStub, ...]:
            return tuple(ToolDescriptorStub(name=n) for n in self.parent.tool_names)

        def call(self, session_id: str, name: str, arguments: object = None, instrument: object = None,
                 timeout_ms: int = 5000, timing: object = None,
                 raise_on_error: bool = False) -> ToolResultStub:
            self.parent.tool_calls.append({"name": name, "arguments": arguments})
            return ToolResultStub(text=self.parent.call_text, is_error=self.parent.call_is_error)

        def detach(self, session_id: str, instrument: object = None) -> None:
            self.parent.detach_calls += 1
            if self.parent.detach_raises:
                raise RuntimeError("detach failed")


class FakeStdout:
    """Fake child stdout serving one port line (or none)."""

    def __init__(self, port_line: str | None) -> None:
        self._line = port_line

    def readline(self) -> str:
        if self._line is None:
            return ""
        return self._line + "\n"


class FakePopen:
    """Fake subprocess.Popen double; records terminate/kill/wait for reap assertions."""

    def __init__(self, *, port_line: str | None = None, exit_immediately: bool = False) -> None:
        self.terminated = False
        self.killed = False
        self.waited = False
        self.stdout = FakeStdout(port_line)
        self.stderr = FakeStdout("")
        self.returncode: int | None = None

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = -15

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int | None:
        self.waited = True
        return self.returncode

    def poll(self) -> int | None:
        return self.returncode


def run_with(stub: StubFacade, fake_popen: FakePopen, tmp_path: Path,
             assert_mode: bool = True, port_timeout_s: float = 0.1) -> tuple[int, dict]:
    # Arrange helper: inject stub facade + real GameProcess wrapping the fake popen
    record: dict = {}

    def writer(path: object, rec: dict) -> Path:
        record.update(rec)
        Path(str(path)).write_text(json.dumps(rec), encoding="utf-8")
        return Path(str(path))

    holder: dict[str, object] = {"popen": fake_popen}

    def game_process_factory(**kw: object) -> GameProcess:
        kw["popen"] = lambda *a, **k: holder["popen"]
        gp = GameProcess(**kw)  # type: ignore[arg-type]
        holder["gp"] = gp
        return gp

    code = probe.run_spike(
        demo_root=tmp_path,
        assert_mode=assert_mode,
        turn_factory=lambda **kw: stub,
        game_process_factory=game_process_factory,
        evidence_writer=writer,
        env_record={"interpreter": "py", "mcp_version": "2.2.0"},
        port_timeout_s=port_timeout_s,
    )
    return int(code), record


def test_pass_path_exits_zero(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    code, _record = run_with(stub, fake, tmp_path, assert_mode=True)
    # Assert
    assert code == 0


def test_pass_path_transcript_fields(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    _code, record = run_with(stub, fake, tmp_path, assert_mode=True)
    # Assert
    assert record["negotiated_revision"] == "2026-07-28"
    assert record["tool_names"] == ["hello"]
    assert record["port"] == 54321
    assert record["tools_call_response"]["is_error"] is False
    assert record["tools_call_response"]["text"] == "ok"
    assert record["detach_outcome"] == "ok"
    assert record["mcp_sdk_version"] == "2.2.0"
    assert isinstance(record["taketurn_version"], str) and record["taketurn_version"] != ""


def test_pass_path_attach_called_once(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    _code, _record = run_with(stub, fake, tmp_path, assert_mode=True)
    # Assert
    assert stub.attach_calls == 1
    assert stub.detach_calls == 1


def test_revision_mismatch_raises_sp_e08(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade(protocol_version="2025-06-18")
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act / Assert
    with pytest.raises(probe.RevisionMismatchError) as exc_info:
        run_with(stub, fake, tmp_path, assert_mode=False)
    assert exc_info.value.spike_code == "SP-E08"


def test_revision_mismatch_no_tool_call(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade(protocol_version="2025-06-18")
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    with pytest.raises(probe.RevisionMismatchError):
        run_with(stub, fake, tmp_path, assert_mode=False)
    # Assert
    assert stub.tool_calls == []
    assert stub.attach_calls == 1


def test_revision_mismatch_assert_mode_exits_nonzero(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade(protocol_version="2025-06-18")
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    code, _record = run_with(stub, fake, tmp_path, assert_mode=True)
    # Assert
    assert code == 1
    assert stub.tool_calls == []


def test_missing_port_raises_sp_e07(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line=None)
    # Act / Assert
    with pytest.raises(probe.PortLineTimeoutError) as exc_info:
        run_with(stub, fake, tmp_path, port_timeout_s=0.1)
    assert exc_info.value.spike_code == "SP-E07"


def test_missing_port_reaps_child(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line=None)
    # Act
    with pytest.raises(probe.PortLineTimeoutError) as exc_info:
        run_with(stub, fake, tmp_path, port_timeout_s=0.1)
    # Assert
    assert exc_info.value.spike_code == "SP-E07"
    assert fake.terminated is True
    assert fake.waited is True
    assert fake.killed is False


def test_port_line_none_is_structured_error(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line=None)
    # Act
    with pytest.raises(probe.PortLineTimeoutError) as exc_info:
        run_with(stub, fake, tmp_path, port_timeout_s=0.1)
    # Assert
    assert exc_info.value.spike_code == "SP-E07"
    assert exc_info.type is probe.PortLineTimeoutError
    assert not isinstance(exc_info.value, TypeError)
    assert fake.terminated is True
    assert fake.waited is True


@pytest.mark.parametrize("value", [None, "", "   ", "\n", "	\n"])
def test_parse_port_line_rejects_none_and_empty(value: object) -> None:
    # Arrange
    # Act
    with pytest.raises(probe.PortLineTimeoutError) as exc_info:
        probe._parse_port_line(value)  # type: ignore[arg-type]
    # Assert
    assert exc_info.value.spike_code == "SP-E07"


def test_parse_port_line_positive_control() -> None:
    # Arrange
    # Act
    result = probe._parse_port_line("MCP_PORT=54321\n")
    # Assert
    assert result == 54321


def test_fake_stdout_returns_empty_string_at_eof() -> None:
    # Arrange
    fake_stdout = FakeStdout(None)
    # Act
    first = fake_stdout.readline()
    second = fake_stdout.readline()
    # Assert
    assert first == ""
    assert second == ""
    assert first is not None
    # Arrange
    fake_stdout2 = FakeStdout("MCP_PORT=54321")
    # Act
    line = fake_stdout2.readline()
    # Assert
    assert line == "MCP_PORT=54321\n"


def test_reader_thread_not_alive_after_reap(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line=None)
    holder: dict[str, object] = {}
    record: dict = {}

    def writer(path: object, rec: dict) -> Path:
        record.update(rec)
        Path(str(path)).write_text(json.dumps(rec), encoding="utf-8")
        return Path(str(path))

    def game_process_factory(**kw: object) -> GameProcess:
        kw["popen"] = lambda *a, **k: fake
        gp = GameProcess(**kw)  # type: ignore[arg-type]
        holder["gp"] = gp
        return gp
    # Act
    with pytest.raises(probe.PortLineTimeoutError):
        probe.run_spike(
            demo_root=tmp_path,
            assert_mode=True,
            turn_factory=lambda **kw: stub,
            game_process_factory=game_process_factory,
            evidence_writer=writer,
            env_record={"interpreter": "py", "mcp_version": "2.2.0"},
            port_timeout_s=0.1,
        )
    # Assert
    gp = holder["gp"]
    reader = getattr(gp, "_stdout_reader", None)
    if reader is not None:
        reader.join(timeout=1.0)
    assert reader is None or reader.is_alive() is False
    assert getattr(gp, "_proc", None) is None


def test_malformed_port_line_raises_sp_e07(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line="MCP_PORT=abc")
    # Act / Assert
    with pytest.raises(probe.PortLineTimeoutError):
        run_with(stub, fake, tmp_path, port_timeout_s=0.1)


def test_call_error_assert_mode_exits_nonzero(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade(call_is_error=True)
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    code, record = run_with(stub, fake, tmp_path, assert_mode=True)
    # Assert
    assert code == 1
    assert record["tools_call_response"]["is_error"] is True


def test_detach_failure_assert_mode_exits_nonzero(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade(detach_raises=True)
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    code, record = run_with(stub, fake, tmp_path, assert_mode=True)
    # Assert
    assert code == 1
    assert str(record["detach_outcome"]).startswith("RuntimeError")


def test_detach_failure_without_assert_exits_zero(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade(detach_raises=True)
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    code, record = run_with(stub, fake, tmp_path, assert_mode=False)
    # Assert
    assert code == 0
    assert str(record["detach_outcome"]).startswith("RuntimeError")


def test_probe_does_not_import_game_side() -> None:
    # Arrange
    path = Path(probe.__file__).parent / "s3_mcp_probe.py"
    # Act
    tree = ast.parse(path.read_text(encoding="utf-8"))
    # Assert
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")
    assert not any("game_side" in i or "src.game" in i for i in imports)


def test_transcript_has_no_env_or_auth_values(tmp_path: Path) -> None:
    # Arrange
    stub = StubFacade()
    fake = FakePopen(port_line="MCP_PORT=54321")
    # Act
    _code, record = run_with(stub, fake, tmp_path, assert_mode=True)
    # Assert
    blob = json.dumps(record)
    assert "Authorization" not in blob
    assert "MCP_PORT=" not in blob or record.get("port") == 54321
    for value in record.values():
        if isinstance(value, str):
            assert "=" not in value or " " in value or "/" in value or "." in value
