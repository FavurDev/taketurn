"""Red-phase integration test IT-10.2.4 for ProviderFactory composition-root wiring.

Must FAIL against the current composition root, which wires no factories.
"""

from __future__ import annotations

from pathlib import Path


def test_it_10_2_4_composition_root_wires_concrete_factories(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn

    tt = TakeTurn(storage_root=tmp_path)
    # Act
    providers = tt._instrument._service._providers
    # Assert
    assert "mcp" in providers
    assert "ttic" in providers
    assert callable(providers["mcp"])
    assert callable(providers["ttic"])
    info = tt.instrument.ttic_endpoint("sess-001")
    assert info.session_id is not None
