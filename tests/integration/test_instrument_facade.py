"""Red-phase integration suite for tt.instrument facade (T5, VC-1.8).

All tests are expected to FAIL (red) until tt.instrument exists.
Headless, deterministic; FakeInstrumentProvider only — no network,
except the clean-import subprocess check.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from taketurn.instrument.models import ResourceContent, ResourceDescriptor, ToolDescriptor
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.loopback_provider import FakeInstrumentProvider


async def _legacy_test_tool_handler(args: object) -> object:
    from taketurn.instrument.models import ContentBlock as _CB
    from taketurn.instrument.models import ToolResult as _TR

    _ = args
    return _TR(content=(_CB(text="ok"),))


def _legacy_fake(protocol_version: str = "2026-07-28") -> FakeInstrumentProvider:
    """Build a FakeInstrumentProvider configured with legacy test_tool behavior."""
    return FakeInstrumentProvider(
        protocol_version=protocol_version,
        initial_tools=[ToolDescriptor(name="test_tool", input_schema={}, fingerprint="fp-1")],
        initial_resources=[
            ResourceDescriptor(uri="resource://test", name="test", fingerprint="fp-r"),
        ],
        initial_contents={
            "resource://test": ResourceContent(uri="resource://test", text="body"),
        },
        custom_handlers={"test_tool": _legacy_test_tool_handler},
    )


def _make_tt(tmp_path: Path) -> Any:
    # Arrange helper: real TakeTurn facade over an isolated storage root.
    from taketurn import TakeTurn

    return TakeTurn(storage_root=tmp_path)


def test_instrument_facade_refusal_sequence_tt132_then_tt130(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import InstrumentUnavailableError, ProtocolVersionUnsupportedError

    tt = _make_tt(tmp_path)
    sid = tt._sessions.create(FakeTarget())
    fake = _legacy_fake(protocol_version="2025-06-18")
    # Act
    with pytest.raises(ProtocolVersionUnsupportedError) as exc_info:
        tt.instrument.attach_mcp(sid, provider=fake)
    # Assert
    err = exc_info.value
    assert err.code == "TT-132"
    assert err.provider == "mcp"
    assert err.offered == "2025-06-18"
    assert err.required == "2026-07-28 or 2025-11-25"
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc2:
        tt.instrument.list_tools(sid)
    # Assert
    assert exc2.value.code == "TT-130"


def test_instrument_facade_default_path_refusal(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import ProtocolVersionUnsupportedError

    tt = _make_tt(tmp_path)
    sid = tt._sessions.create(FakeTarget())
    # Act & Assert
    with pytest.raises(ProtocolVersionUnsupportedError) as exc_info:
        tt.instrument.attach_mcp(sid)
    assert exc_info.value.code == "TT-132"
    assert exc_info.value.provider == "mcp"
    assert exc_info.value.required == "2026-07-28 or 2025-11-25"


def test_instrument_facade_routing_and_detach_idempotence(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import InstrumentUnavailableError

    tt = _make_tt(tmp_path)
    sid = tt._sessions.create(FakeTarget())
    fake = _legacy_fake()
    # Act
    tt.instrument.attach_mcp(sid, provider=fake)
    tools = tt.instrument.list_tools(sid)
    result = tt.instrument.call(sid, "test_tool", {"x": 1})
    resources = tt.instrument.list_resources(sid)
    content = tt.instrument.read(sid, "resource://test")
    tt.instrument.detach(sid)
    tt.instrument.detach(sid)
    # Assert
    assert len(tools) == 1
    assert result.content[0].text == "ok"
    assert len(resources) == 1
    assert content.text == "body"
    with pytest.raises(InstrumentUnavailableError):
        tt.instrument.list_tools(sid)


def test_clean_import_no_websockets_or_mcp() -> None:
    # Arrange
    cmd = [
        sys.executable,
        "-c",
        "import sys; import taketurn; "
        "assert 'websockets' not in sys.modules, 'websockets leaked'; "
        "assert 'mcp' not in sys.modules, 'mcp leaked'",
    ]
    # Act
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    # Assert
    assert proc.returncode == 0, proc.stderr
