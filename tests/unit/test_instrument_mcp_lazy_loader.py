"""Red-phase TDD suite for the lazy MCP loader seam (Phase 10 Sprint 3 Task 2).

TEST-LAZY-01..04 per the approved pseudocode TDD Test Structure. Headless,
in-process, subprocess-free: mcp absence is simulated via sys.modules masking
with strict try/finally restoration. These tests MUST FAIL against the current
eager import at src/taketurn/instrument/providers/mcp.py line 50.
"""

from __future__ import annotations

import importlib
import sys
from typing import Any
from unittest.mock import AsyncMock

import pytest

from taketurn.errors import InstrumentUnavailableError, ToolCallFailedError


def _mask_mcp_missing() -> dict[str, Any]:
    """Mask mcp modules as missing; return saved entries for restoration."""
    saved: dict[str, Any] = {}
    for name in ("mcp", "mcp.shared", "mcp.shared.exceptions", "mcp.client", "mcp.client.session"):
        saved[name] = sys.modules.get(name, "__absent__")
        sys.modules[name] = None  # type: ignore[assignment]
    return saved


def _restore_modules(saved: dict[str, Any]) -> None:
    """Restore sys.modules entries saved by _mask_mcp_missing."""
    for name, value in saved.items():
        if value == "__absent__":
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = value


def _purge_taketurn_modules() -> dict[str, Any]:
    """Purge cached taketurn modules; return saved entries for restoration."""
    saved: dict[str, Any] = {}
    for name in [n for n in sys.modules if n == "taketurn" or n.startswith("taketurn.")]:
        saved[name] = sys.modules.pop(name)
    return saved


def _restore_purged(purged: dict[str, Any]) -> None:
    """Restore purged taketurn modules."""
    sys.modules.update(purged)


def test_lazy_01_taketurn_base_import_cleanliness_without_mcp() -> None:
    # Arrange
    masked = _mask_mcp_missing()
    purged = _purge_taketurn_modules()
    try:
        # Act
        importlib.import_module("taketurn")
        importlib.import_module("taketurn.instrument")
        importlib.import_module("taketurn.instrument.providers.mcp")
        # Assert
    finally:
        _restore_modules(masked)
        _restore_purged(purged)


def test_lazy_02_mcp_provider_first_use_without_mcp_raises_tt130() -> None:
    # Arrange
    from taketurn.instrument.models import StdioEndpoint
    from taketurn.instrument.providers.mcp import McpProvider

    masked = _mask_mcp_missing()
    try:
        endpoint = StdioEndpoint(command=("python", "-m", "server"))
        provider = McpProvider(endpoint=endpoint)
        # Act
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            provider._verify_mcp_available()
        # Assert
        err = exc_info.value
        assert err.code == "TT-130"
        assert 'pip install "taketurn[mcp]"' in str(err)
        assert isinstance(err.__cause__, ImportError)
    finally:
        _restore_modules(masked)


@pytest.mark.asyncio
async def test_lazy_03_mcp_provider_read_resource_raises_tt130_when_uninstalled() -> None:
    # Arrange
    from taketurn.instrument.models import StdioEndpoint
    from taketurn.instrument.providers.mcp import McpProvider

    masked = _mask_mcp_missing()
    try:
        endpoint = StdioEndpoint(command=("python", "-m", "server"))
        provider = McpProvider(endpoint=endpoint)
        # Act
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            await provider.read_resource("mcp://test/res", 1000)
        # Assert
        err = exc_info.value
        assert err.code == "TT-130"
        assert 'pip install "taketurn[mcp]"' in str(err)
    finally:
        _restore_modules(masked)


@pytest.mark.asyncio
async def test_lazy_04_mcp_provider_read_resource_maps_mcp_error_lazily_when_present() -> None:
    # Arrange
    import importlib.util

    if importlib.util.find_spec("mcp") is None:
        pytest.skip("OPTIONAL_EXTRA:mcp - official mcp package not installed in environment")
    from mcp.shared.exceptions import MCPError

    from taketurn.instrument.models import StdioEndpoint
    from taketurn.instrument.providers.mcp import McpProvider

    endpoint = StdioEndpoint(command=("python", "-m", "server"))
    provider = McpProvider(endpoint=endpoint)
    assert hasattr(provider, "_verify_mcp_available")
    assert hasattr(provider, "_mcp_error_type")
    session = AsyncMock()
    session.read_resource = AsyncMock(side_effect=MCPError(code=-32602, message="Unknown resource"))
    provider._session = session  # type: ignore[assignment]
    provider._server_capabilities = frozenset({"resources"})
    # Act
    with pytest.raises(ToolCallFailedError):
        await provider.read_resource("mcp://test/res", 1000)
    # Assert
    assert provider._mcp_error_type is not None
