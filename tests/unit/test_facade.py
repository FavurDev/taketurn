"""Red-phase TDD suite for the TakeTurn facade shell (Sprint 1 Task 7).

The facade does not exist yet (src/taketurn/__init__.py is empty), so all
tests are expected to FAIL until the facade is implemented.
"""

# CHANGELOG:
# - Phase 7 Sprint 3: Synced export-consistency expectation to include
#   ReplayComparison and StepDifference (commit 990612d).

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest


def test_facade_constructs_and_creates_directory_contract(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn

    tmp_root = tmp_path
    # Act
    facade = TakeTurn(storage_root=tmp_root)
    # Assert
    assert (tmp_root / "connections").is_dir() is True
    assert (tmp_root / "sessions").is_dir() is True
    assert (tmp_root / "runs").is_dir() is True
    assert (tmp_root / "layout.json").is_file() is True
    layout_data = json.loads((tmp_root / "layout.json").read_text(encoding="utf-8"))
    assert layout_data == {"layout_version": 1}
    assert facade is not None


def test_facade_invalid_storage_root_file_raises_storage_root_error(
    tmp_path: Path,
) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.errors import StorageRootError

    file_path = tmp_path / "collision_file.txt"
    file_path.write_text("not a directory", encoding="utf-8")
    # Act & Assert
    with pytest.raises(StorageRootError) as exc_info:
        TakeTurn(storage_root=file_path)
    assert exc_info.value.code == "TT-070"
    assert exc_info.value.resolved_path == file_path.resolve()
    assert "path exists and is not a directory" in str(exc_info.value)


def test_facade_absent_namespaces_raise_attribute_error(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn

    facade = TakeTurn(storage_root=tmp_path)
    # Note: 'capabilities' is deliberately excluded from absent_namespaces because
    # the facade's design allows .sessions, .connections,
    # .capabilities, and .config, and Task 5 wired the capabilities property.
    # Note: 'window' and 'observe' are excluded because Phase 3 Sprint 4 Task 3
    # landed them as sanctioned namespaces (WindowFacade/ObserveFacade).
    # Phase 5 Sprint 1 Task 5: 'instrument' is now a real namespace
    # (InstrumentFacade), so it is excluded from the absent list (additive only).
    # Phase 6 Sprint 1 Task 3: 'sessions' is now a real namespace (SessionsFacade,
    # ADR-610), so it is excluded from the absent list (additive only).
    # Gauntlet 2431d1eb R7: 'regression' is now a real namespace
    # (RegressionFacade), so it is excluded from the absent list (additive only).
    absent_namespaces: list[str] = []
    # Act & Assert
    for attr_name in absent_namespaces:
        with pytest.raises(AttributeError):
            getattr(facade, attr_name)
    from taketurn.capabilities import CapabilityGate

    assert isinstance(getattr(facade, "capabilities"), CapabilityGate) is True
    from taketurn import RunsFacade  # noqa: E402

    assert isinstance(facade.runs, RunsFacade) is True


def test_facade_all_export_consistency() -> None:
    # Arrange
    import taketurn

    # Phase 5 Sprint 1 Task 5: 'InstrumentFacade' added to the facade __all__
    # (additive only — all pre-existing expected names retained).
    # Phase 6 Sprint 1 Task 3: 'SessionsFacade' and 'TticListenerHandle' added
    # to the facade __all__ (ADR-610, additive only).
    # Phase 7 Sprint 1 Task 1: 'ShutdownReport' added (ADR-707, additive only).
    # Gauntlet 76a9ac9f: 'SessionAction' and 'SessionHandle' added (additive only).
    # Phase 7 Sprint 3 Task 3: 'ReplayComparison' and 'StepDifference' added to facade __all__
    # Gauntlet 2431d1eb R7: 'RunsFacade' and 'RegressionFacade' added to facade __all__
    # (additive only — all pre-existing expected names retained).
    # Phase 9 Sprint 1 Task 6 (TD-GP8-11): 15 public regression symbols re-exported
    # at top level (additive only — all pre-existing expected names retained).
    expected_exports = {
        "Expectation",
        "ExpectationSet",
        "FactoryTarget",
        "GenerationResult",
        "InstrumentTarget",
        "ObservationExpectation",
        "RegressionGenerator",
        "StepStatusExpectation",
        "StructuredFieldExpectation",
        "TargetSpec",
        "WindowTarget",
        "failure_evidence",
        "generate_regression",
        "resolve_pointer",
        "run_regression",
        "SessionAction",
        "SessionHandle",
        "ShutdownReport",
        "TakeTurn",
        "WindowFacade",
        "ObserveFacade",
        "InstrumentFacade",
        "SessionsFacade",
        "RunsFacade",
        "RegressionFacade",
        "TticListenerHandle",
        "__version__",
        "RuntimeConfig",
        "StorageManager",
        "TakeTurnError",
        "StorageRootError",
        "StorageContainmentError",
        "StorageEntryNotFoundError",
        "SchemaVersionError",
        "SessionId",
        "ConnectionId",
        "SecretToken",
        "SessionStatus",
        "OperationTiming",
        "ConnectionDefinition",
        "SessionRecord",
        "SessionSummary",
        "CloseReport",
        "CleanupWarning",
        "ResourceKind",
        "SessionTarget",
        "ConnectionRegistry",
        "ConnectionNotFoundError",
        "ConnectionExistsError",
        "RunsFacade",
        "RunSummary",
        "RunPackage",
        "ReplayComparison",
        "StepDifference",
        # 1.1.0: programs that TakeTurn starts itself, and video backends (additive only).
        "LaunchedApp",
        "VideoBackend",
        "a11y_env",
    }
    # Act
    actual_exports = set(taketurn.__all__)
    # Assert
    assert actual_exports == expected_exports
    for name in taketurn.__all__:
        assert hasattr(taketurn, name) is True
        assert getattr(taketurn, name) is not None


def test_facade_config_property_is_frozen_and_resolved(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.config import RuntimeConfig

    facade = TakeTurn(storage_root=tmp_path)
    # Act
    cfg = facade.config
    # Assert
    assert isinstance(cfg, RuntimeConfig) is True
    assert cfg.storage_root == tmp_path.resolve()
    assert cfg.evidence_retention == "on_failure"
    assert cfg.close_timeout_ms == 5000
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.close_timeout_ms = 1000  # type: ignore[misc]


def test_facade_version_exposed() -> None:
    # Arrange
    import importlib.metadata

    import taketurn

    from unittest import mock

    # Act
    ver = taketurn.__version__
    # Assert
    assert isinstance(ver, str) is True
    assert len(ver) > 0
    with mock.patch.object(
        importlib.metadata,
        "version",
        side_effect=importlib.metadata.PackageNotFoundError("taketurn"),
    ):
        import importlib

        importlib.reload(taketurn)
        version = tomllib.loads(
            (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8")
        )["project"]["version"]
        assert taketurn.__version__ == version


def test_facade_explicit_config_injection(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.config import RuntimeConfig

    custom_cfg = RuntimeConfig(
        storage_root=tmp_path,
        close_timeout_ms=12345,
        evidence_retention="always",
    )
    # Act
    facade = TakeTurn(storage_root=tmp_path, config=custom_cfg)
    # Assert
    assert facade.config is custom_cfg
    assert facade.config.close_timeout_ms == 12345
    assert facade.config.evidence_retention == "always"
    assert (tmp_path / "layout.json").is_file() is True


def test_facade_import_surface_cleanliness() -> None:
    # Arrange
    cmd = [
        sys.executable,
        "-c",
        "import sys, taketurn; print([m for m in ('websockets', 'jsonschema') if m in sys.modules])",
    ]
    # Act
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    # Assert
    assert proc.stdout.strip() == "[]"
    assert proc.returncode == 0


# --- Phase 5 Sprint 1 Task 6 red-phase tests (append-only, TEST 1..8) ---

from taketurn.window.adapters.fake import FakeWindowAdapter as _Task6FakeWindowAdapter  # noqa: E402


def _task6_info(handle: str, title: str, pid: int) -> object:
    # Arrange helper
    from taketurn.window.models import Size, WindowInfo

    # Act
    return WindowInfo(
        handle=handle,
        process_id=pid,
        process_name="proc",
        title=title,
        client_size=Size(width=100, height=100),
        is_visible=True,
        is_minimized=False,
    )


class _Task6SpyAdapter(_Task6FakeWindowAdapter):
    """Construction-counting spy subclassing FakeWindowAdapter (VC-1.9)."""

    construction_count = 0

    def __init__(self, *args: object, **kwargs: object) -> None:
        type(self).construction_count += 1
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        # Script default topology so default-path construction can discover it.
        self._windows["win-1"] = _task6_info("win-1", "Target", os.getpid())  # type: ignore[attr-defined]
        from taketurn.window.models import Bounds, CoordinateSpace

        from taketurn.window.adapters.base import BoundsPair

        client = Bounds(x=0, y=0, width=100, height=100, space=CoordinateSpace.CLIENT)
        window = Bounds(x=0, y=0, width=120, height=130, space=CoordinateSpace.SCREEN)
        self._bounds["win-1"] = BoundsPair(client=client, window=window)  # type: ignore[attr-defined]
        self._dpi_scales["win-1"] = 1.0  # type: ignore[attr-defined]
        from taketurn.window.adapters.fake import _default_monitor

        self._monitors["win-1"] = _default_monitor()  # type: ignore[attr-defined]


def test_facade_attach_window_constructs_adapter_exactly_once(tmp_path) -> None:
    # Arrange
    from unittest import mock

    from taketurn import TakeTurn

    facade = TakeTurn(storage_root=tmp_path)
    _Task6SpyAdapter.construction_count = 0
    # Act
    with mock.patch("taketurn.window.adapters.select_adapter", return_value=_Task6SpyAdapter):
        session_id = facade.window.attach_window(title_contains="Target")
    # Assert
    assert _Task6SpyAdapter.construction_count == 1
    assert str(session_id).startswith("ses_")


def test_facade_find_windows_default_path_on_non_real_host_raises_loud_refusal(tmp_path) -> None:
    # Arrange
    from unittest import mock

    import pytest

    from taketurn import TakeTurn
    from taketurn.errors import CapabilityUnavailableError
    from taketurn.window.adapters.fake import FakeWindowAdapter

    facade = TakeTurn(storage_root=tmp_path)
    # Act
    with mock.patch("taketurn.window.adapters.select_adapter", return_value=FakeWindowAdapter):
        with pytest.raises(CapabilityUnavailableError) as exc_info:
            facade.window.find_windows(title_contains="Any")
    # Assert
    assert exc_info.value.code == "TT-090"
    assert exc_info.value.operation == "find_windows"
    assert exc_info.value.capability == "window_enumeration"
    assert exc_info.value.verdict == "UNAVAILABLE"
    assert ("FakeWindowAdapter" in exc_info.value.evidence) or (
        "no real native" in exc_info.value.evidence
    )


def test_facade_attach_window_default_path_on_non_real_host_raises_loud_refusal(tmp_path) -> None:
    # Arrange
    from unittest import mock

    import pytest

    from taketurn import TakeTurn
    from taketurn.errors import CapabilityUnavailableError
    from taketurn.window.adapters.fake import FakeWindowAdapter

    facade = TakeTurn(storage_root=tmp_path)
    # Act
    with mock.patch("taketurn.window.adapters.select_adapter", return_value=FakeWindowAdapter):
        with pytest.raises(CapabilityUnavailableError) as exc_info:
            facade.window.attach_window(title_contains="Any")
    # Assert
    assert exc_info.value.code == "TT-090"
    assert exc_info.value.operation == "attach_window"
    assert exc_info.value.capability == "window_enumeration"
    assert exc_info.value.verdict == "UNAVAILABLE"


def test_facade_find_windows_with_explicit_adapter_preserves_behavior(tmp_path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.window.adapters.fake import FakeWindowAdapter

    facade = TakeTurn(storage_root=tmp_path)
    explicit_adapter = FakeWindowAdapter(
        initial_windows=[_task6_info("h1", "Test One", 101), _task6_info("h2", "Test Two", 102)]  # type: ignore[arg-type]
    )
    # Act
    candidates = facade.window.find_windows(title_contains="Test", adapter=explicit_adapter)
    # Assert
    assert len(candidates) == 2
    assert [w.handle for w in candidates] == ["h1", "h2"]


def test_facade_attach_window_with_explicit_adapter_preserves_behavior(tmp_path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.window.adapters.fake import FakeWindowAdapter

    facade = TakeTurn(storage_root=tmp_path)
    explicit_adapter = FakeWindowAdapter(
        initial_windows=[_task6_info("win-unique", "Unique", os.getpid())]
    )  # type: ignore[arg-type]
    # Act
    session_id = facade.window.attach_window(title_contains="Unique", adapter=explicit_adapter)
    # Assert
    assert str(session_id).startswith("ses_")
    assert facade.window._attached_handles[session_id] == "win-unique"


def test_facade_attach_window_no_matching_windows_raises_window_not_found(tmp_path) -> None:
    # Arrange
    import pytest

    from taketurn import TakeTurn
    from taketurn.window.adapters.fake import FakeWindowAdapter

    facade = TakeTurn(storage_root=tmp_path)
    explicit_adapter = FakeWindowAdapter(initial_windows=[])
    # Act & Assert
    with pytest.raises(Exception) as exc_info:
        facade.window.attach_window(title_contains="Missing", adapter=explicit_adapter)
    # Assert
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.candidate_count == 0


def test_facade_attach_window_multiple_matching_windows_raises_window_not_found(tmp_path) -> None:
    # Arrange
    import pytest

    from taketurn import TakeTurn
    from taketurn.window.adapters.fake import FakeWindowAdapter

    facade = TakeTurn(storage_root=tmp_path)
    explicit_adapter = FakeWindowAdapter(
        initial_windows=[
            _task6_info("h1", "Ambiguous One", 301),
            _task6_info("h2", "Ambiguous Two", 302),
        ]  # type: ignore[arg-type]
    )
    # Act & Assert
    with pytest.raises(Exception) as exc_info:
        facade.window.attach_window(title_contains="Ambiguous", adapter=explicit_adapter)
    # Assert
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.candidate_count == 2


def test_facade_attach_window_explicit_adapter_single_instantiation(tmp_path) -> None:
    # Arrange
    from taketurn import TakeTurn

    facade = TakeTurn(storage_root=tmp_path)
    _Task6SpyAdapter.construction_count = 0
    explicit_spy = _Task6SpyAdapter()
    assert _Task6SpyAdapter.construction_count == 1
    # Act
    session_id = facade.window.attach_window(title_contains="Target", adapter=explicit_spy)  # type: ignore[arg-type]
    # Assert
    assert _Task6SpyAdapter.construction_count == 1
    assert str(session_id).startswith("ses_")


# --- Gauntlet 5b56a736 red-phase tests (append-only, TEST G-01..G-12) ---


def test_fluent_session_handle_lifecycle(tmp_path) -> None:
    # Arrange
    from taketurn import SessionHandle, TakeTurn
    from tests.fixtures.fake_target import FakeTarget

    client = TakeTurn(storage_root=tmp_path)
    target = FakeTarget(target_key="tgt-1")
    # Act
    handle = client.open(target)
    builder = handle.interact()
    builder.window.click(at={"x": 10, "y": 20})
    interaction = builder.run()
    result = handle.execute(interaction)
    close_report = handle.close()
    # Assert
    assert isinstance(handle, SessionHandle) is True
    assert handle.session_id is not None
    assert result.status == "completed"
    assert close_report.status in ("closed", "completed")


def test_fluent_session_handle_context_manager(tmp_path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from tests.fixtures.fake_target import FakeTarget

    client = TakeTurn(storage_root=tmp_path)
    target = FakeTarget(target_key="tgt-2")
    # Act
    with client.open(target) as session:
        # Assert
        session_id = session.session_id
        assert session_id in [s.session_id for s in client.sessions.list()]
    # Assert
    assert session_id not in [s.session_id for s in client.sessions.list()]


def test_fluent_session_handle_double_close(tmp_path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from tests.fixtures.fake_target import FakeTarget

    session = TakeTurn(storage_root=tmp_path).open(FakeTarget(target_key="tgt-3"))
    # Act
    r1 = session.close()
    r2 = session.close()
    # Assert
    assert r1 is not None
    assert r2.already_closed is True


def test_fluent_session_handle_closed_refusal(tmp_path) -> None:
    # Arrange
    import pytest

    from taketurn import TakeTurn
    from taketurn.errors import SessionClosedError
    from tests.fixtures.fake_target import FakeTarget

    client = TakeTurn(storage_root=tmp_path)
    handle = client.open(FakeTarget(target_key="tgt-closed"))
    # Act
    handle.close()
    # Assert
    with pytest.raises(SessionClosedError) as exc_info:
        handle.interact()
    assert exc_info.value.code == "TT-081"


def test_attach_mcp_by_connection_name_and_id(tmp_path) -> None:
    # Arrange
    from unittest import mock

    from taketurn import TakeTurn
    from taketurn.models import ConnectionDefinition, ConnectionId
    from tests.fixtures.fake_target import FakeTarget
    from datetime import datetime, timezone

    client = TakeTurn(storage_root=tmp_path)
    conn_def = ConnectionDefinition(
        connection_id=ConnectionId("con_echo01"),
        name="echo_stdio",
        provider_kind="mcp",
        transport="stdio",
        endpoint="echo hi",
        created_at=datetime.now(timezone.utc),
        allow_remote=False,
        secret_ref=None,
        protocol_version="2026-07-28",
        extra={},
    )
    client.connections.register(conn_def)
    session_id = client.sessions.create(FakeTarget(target_key="mcp-tgt"))
    # Act
    with mock.patch.object(
        client.instrument._service, "attach_mcp", return_value={"ok": True}
    ) as spy:
        client.instrument.attach_mcp(session_id, connection="echo_stdio")
    # Assert
    assert spy.called is True
    _, kwargs = spy.call_args
    assert kwargs["endpoint"].command == ("echo", "hi")


def test_attach_mcp_unknown_connection_name(tmp_path) -> None:
    # Arrange
    import pytest

    from taketurn import TakeTurn
    from taketurn.errors import ConnectionNotFoundError
    from tests.fixtures.fake_target import FakeTarget

    client = TakeTurn(storage_root=tmp_path)
    session_id = client.sessions.create(FakeTarget(target_key="mcp-tgt2"))
    # Act & Assert
    with pytest.raises(ConnectionNotFoundError) as exc_info:
        client.instrument.attach_mcp(session_id, connection="non_existent_conn")
    assert exc_info.value.code == "TT-100"


def test_attach_window_process_owned_default_caps(tmp_path) -> None:
    # Arrange
    import os

    from taketurn import TakeTurn
    from taketurn.window.adapters.fake import FakeWindowAdapter
    from taketurn.window.models import Size, WindowInfo

    client = TakeTurn(storage_root=tmp_path)
    info = WindowInfo(
        handle="1001",
        process_id=os.getpid(),
        process_name="proc",
        title="App",
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )
    adapter = FakeWindowAdapter(initial_windows=[info])
    # Act
    session_id = client.window.attach_window(title_contains="App", adapter=adapter)
    # Assert
    assert str(session_id).startswith("ses_")


def test_attach_window_foreign_process_preserves_gating(tmp_path) -> None:
    # Arrange
    import os

    import pytest

    from taketurn import TakeTurn
    from taketurn.errors import CapabilityUnavailableError
    from taketurn.window.adapters.fake import FakeWindowAdapter
    from taketurn.window.models import Size, WindowInfo

    client = TakeTurn(storage_root=tmp_path)
    info = WindowInfo(
        handle="2002",
        process_id=os.getpid() + 9999,
        process_name="proc",
        title="Foreign App",
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )
    adapter = FakeWindowAdapter(initial_windows=[info])
    # Act & Assert: default required_caps derives focus_window for foreign pid,
    # and the Fake default profile (records={}) has no focus_window record,
    # so the adapter-profile gate must raise TT-090 naming focus_window.
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        client.window.attach_window(title_contains="Foreign App", adapter=adapter)
    assert exc_info.value.code == "TT-090"
    assert str(exc_info.value.capability) == "focus_window"
    assert exc_info.value.operation == "session_attached"
    # Positive control: a process-owned window on the same client/adapter
    # attaches cleanly under default required_caps (empty derived set).
    owned_info = WindowInfo(
        handle="2003",
        process_id=os.getpid(),
        process_name="proc",
        title="Owned App",
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )
    owned_adapter = FakeWindowAdapter(initial_windows=[owned_info])
    owned_session = client.window.attach_window(title_contains="Owned App", adapter=owned_adapter)
    assert str(owned_session).startswith("ses_")


def test_window_click_named_anchor_and_observation(tmp_path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.window.adapters.fake import FakeWindowAdapter
    from taketurn.window.models import Bounds, CoordinateSpace, Size, WindowInfo

    client = TakeTurn(storage_root=tmp_path)
    info = WindowInfo(
        handle="h-click",
        process_id=os.getpid(),
        process_name="proc",
        title="Click App",
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )
    adapter = FakeWindowAdapter(initial_windows=[info])
    session_id = client.window.attach_window(title_contains="Click App", adapter=adapter)
    # Act
    r_center = client.window.click(session_id, at="center")
    r_tl = client.window.click(session_id, at="top_left")
    bounds = Bounds(x=100, y=100, width=200, height=100, space=CoordinateSpace.CLIENT)
    r_bounds = client.window.click(session_id, at=bounds)
    # Assert
    assert r_center is not None
    assert r_tl is not None
    assert r_bounds is not None


def test_window_click_zero_bounds(tmp_path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.window.adapters.fake import FakeWindowAdapter
    from taketurn.window.models import Size, WindowInfo

    client = TakeTurn(storage_root=tmp_path)
    info = WindowInfo(
        handle="h-zero",
        process_id=os.getpid(),
        process_name="proc",
        title="Zero App",
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )
    adapter = FakeWindowAdapter(initial_windows=[info])
    session_id = client.window.attach_window(title_contains="Zero App", adapter=adapter)
    # Act
    result = client.window.click(session_id, at="center")
    # Assert
    assert result is not None


def test_window_click_invalid_target_type(tmp_path) -> None:
    # Arrange
    import pytest

    from taketurn import TakeTurn
    from taketurn.window.adapters.fake import FakeWindowAdapter
    from taketurn.window.models import Size, WindowInfo

    client = TakeTurn(storage_root=tmp_path)
    info = WindowInfo(
        handle="h-bad",
        process_id=os.getpid(),
        process_name="proc",
        title="Bad App",
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )
    adapter = FakeWindowAdapter(initial_windows=[info])
    session_id = client.window.attach_window(title_contains="Bad App", adapter=adapter)
    # Act & Assert
    with pytest.raises(ValueError, match="Unsupported click target"):
        client.window.click(session_id, at=123)


# --- Phase 7 Sprint 2 Task 6 red-phase runs tests (append-only, TEST 7..8) ---


def test_runs_facade_list_delegates_to_catalog(tmp_path) -> None:
    # Arrange
    from unittest import mock

    from taketurn import TakeTurn

    facade = TakeTurn(storage_root=tmp_path)
    sentinel = (mock.sentinel.summary_a, mock.sentinel.summary_b)
    # Act
    with mock.patch.object(facade._runs_facade._catalog, "list", return_value=sentinel) as spy:
        result = facade.runs.list()
    # Assert
    assert spy.call_count == 1
    assert result is sentinel


def test_runs_facade_load_delegates_to_catalog(tmp_path) -> None:
    # Arrange
    from unittest import mock

    from taketurn import TakeTurn

    facade = TakeTurn(storage_root=tmp_path)
    sentinel = mock.sentinel.package
    # Act
    with mock.patch.object(facade._runs_facade._catalog, "load", return_value=sentinel) as spy:
        result = facade.runs.load("run_test_01")
    # Assert
    assert spy.call_count == 1
    assert spy.call_args[0] == ("run_test_01",)
    assert result is sentinel
