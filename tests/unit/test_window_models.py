"""Red-phase unit tests for window domain value types.

Covers the eleven frozen value types plus enums/aux types per the
Sprint 1 Task 1 pseudocode blueprint. Expected to FAIL (red) until
src/taketurn/window/models.py exists.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest


def test_bounds_positive_dimensions_validation() -> None:
    # Arrange
    from taketurn.window.models import Bounds, CoordinateSpace

    # Act & Assert
    with pytest.raises(ValueError, match="width"):
        Bounds(x=10, y=20, width=0, height=100, space=CoordinateSpace.CLIENT)
    with pytest.raises(ValueError, match="height"):
        Bounds(x=10, y=20, width=100, height=-5, space=CoordinateSpace.CLIENT)


def test_bounds_valid_instantiation_and_immutability() -> None:
    # Arrange
    import dataclasses

    from taketurn.window.models import Bounds, CoordinateSpace

    b = Bounds(x=10, y=20, width=800, height=600, space=CoordinateSpace.CLIENT)
    # Act & Assert
    with pytest.raises(dataclasses.FrozenInstanceError):
        b.width = 1024  # type: ignore[misc]
    assert b.x == 10
    assert b.width == 800
    assert b.space == CoordinateSpace.CLIENT


def test_coordinate_percent_bounds_validation() -> None:
    # Arrange
    from taketurn.window.models import Coordinate, CoordinateSpace

    # Act & Assert
    with pytest.raises(ValueError, match=r"\[0\.0, 1\.0\]"):
        Coordinate(space=CoordinateSpace.PERCENT, x=-0.1, y=0.5)
    with pytest.raises(ValueError, match=r"\[0\.0, 1\.0\]"):
        Coordinate(space=CoordinateSpace.PERCENT, x=0.5, y=1.05)


def test_coordinate_grid_cell_space_validation() -> None:
    # Arrange
    import dataclasses

    from taketurn.window.models import Coordinate, CoordinateSpace

    # Act & Assert
    with pytest.raises(ValueError, match="grid_cell"):
        Coordinate(space=CoordinateSpace.GRID, grid_cell=None)
    with pytest.raises(ValueError, match="grid_cell must be None when space is not GRID"):
        Coordinate(space=CoordinateSpace.CLIENT, grid_cell="B3")
    # Act
    good = Coordinate(space=CoordinateSpace.GRID, grid_cell="B3")
    # Assert
    assert good.grid_cell == "B3"
    with pytest.raises(dataclasses.FrozenInstanceError):
        good.grid_cell = "C1"  # type: ignore[misc]


def test_window_selector_at_least_one_criterion_validation() -> None:
    # Arrange
    from taketurn.window.models import WindowSelector

    # Act & Assert
    with pytest.raises(ValueError, match="at least one non-None criterion"):
        WindowSelector(process_id=None, handle=None, title_contains=None, process_name=None)


def test_window_selector_equality_and_hashing() -> None:
    # Arrange
    from taketurn.window.models import WindowSelector

    s1 = WindowSelector(process_id=1234, handle="0x1A")
    s2 = WindowSelector(process_id=1234, handle="0x1A")
    s3 = WindowSelector(process_id=5678)
    # Act & Assert
    assert s1 == s2
    assert s1 != s3
    assert hash(s1) == hash(s2)
    assert s2 in {s1}


def test_grid_spec_dimensions_validation() -> None:
    # Arrange
    import dataclasses

    from taketurn.window.models import GridSpec

    # Act & Assert
    with pytest.raises(ValueError, match="columns"):
        GridSpec(columns=0, rows=2)
    with pytest.raises(ValueError, match="rows"):
        GridSpec(columns=3, rows=-1)
    # Act
    good = GridSpec(columns=3, rows=3, origin="client")
    # Assert
    assert (good.columns, good.rows, good.origin) == (3, 3, "client")
    with pytest.raises(dataclasses.FrozenInstanceError):
        good.columns = 5  # type: ignore[misc]


def test_window_info_handle_and_pid_validation() -> None:
    # Arrange
    import dataclasses

    from taketurn.window.models import Size, WindowInfo

    size = Size(width=800, height=600)
    # Act & Assert
    with pytest.raises(ValueError, match="handle"):
        WindowInfo(
            handle="",
            process_id=100,
            process_name=None,
            title="App",
            client_size=size,
            is_visible=True,
            is_minimized=False,
        )
    with pytest.raises(ValueError, match="process_id"):
        WindowInfo(
            handle="123",
            process_id=0,
            process_name=None,
            title="App",
            client_size=size,
            is_visible=True,
            is_minimized=False,
        )
    # Act
    good = WindowInfo(
        handle="123",
        process_id=100,
        process_name=None,
        title="App",
        client_size=size,
        is_visible=True,
        is_minimized=False,
    )
    # Assert
    assert good.handle == "123"
    with pytest.raises(dataclasses.FrozenInstanceError):
        good.title = "Other"  # type: ignore[misc]


def test_window_binding_mandatory_space_tags_validation() -> None:
    # Arrange
    import dataclasses
    from datetime import datetime, timezone

    from taketurn.models import SessionId
    from taketurn.window.models import (
        Bounds,
        CoordinateSpace,
        DecorationDelta,
        MonitorInfo,
        WindowBinding,
    )

    deco = DecorationDelta(dx=22, dy=56, border_x=11, titlebar_y=45, derived_at_ms=100)
    monitor = MonitorInfo("m1", Bounds(0, 0, 1920, 1080, CoordinateSpace.SCREEN), 1.0, True)
    bound_at = datetime(2026, 9, 20, 12, 0, 0, tzinfo=timezone.utc)
    client_ok = Bounds(0, 0, 800, 600, CoordinateSpace.CLIENT)
    window_ok = Bounds(0, 0, 822, 656, CoordinateSpace.SCREEN)
    # Act & Assert
    with pytest.raises(ValueError, match="client_bounds must have space=CoordinateSpace.CLIENT"):
        WindowBinding(
            session_id=SessionId("ses_test"),
            handle="0x1",
            process_id=100,
            process_name=None,
            title_at_bind="App",
            client_bounds=Bounds(0, 0, 800, 600, CoordinateSpace.SCREEN),
            window_bounds=window_ok,
            decoration=deco,
            dpi_scale=1.0,
            monitor=monitor,
            bound_at=bound_at,
        )
    with pytest.raises(ValueError, match="window_bounds must have space=CoordinateSpace.SCREEN"):
        WindowBinding(
            session_id=SessionId("ses_test"),
            handle="0x1",
            process_id=100,
            process_name=None,
            title_at_bind="App",
            client_bounds=client_ok,
            window_bounds=Bounds(0, 0, 822, 656, CoordinateSpace.CLIENT),
            decoration=deco,
            dpi_scale=1.0,
            monitor=monitor,
            bound_at=bound_at,
        )
    # Act
    good = WindowBinding(
        session_id=SessionId("ses_test"),
        handle="0x1",
        process_id=100,
        process_name=None,
        title_at_bind="App",
        client_bounds=client_ok,
        window_bounds=window_ok,
        decoration=deco,
        dpi_scale=1.0,
        monitor=monitor,
        bound_at=bound_at,
    )
    # Assert
    assert good.handle == "0x1"
    with pytest.raises(dataclasses.FrozenInstanceError):
        good.handle = "0x2"  # type: ignore[misc]


def test_captured_image_pixel_buffer_integrity_validation() -> None:
    # Arrange
    import dataclasses

    from taketurn.window.models import CapturedImage

    # Act & Assert
    with pytest.raises(ValueError, match="pixels length does not match stride \\* height"):
        CapturedImage(
            width=10,
            height=10,
            stride=40,
            pixel_format="BGRA32",
            pixels=b"x" * 300,
            backend="fake",
            captured_at_ms=1,
            cost_ms=0.5,
        )
    with pytest.raises(ValueError, match="width"):
        CapturedImage(
            width=0,
            height=10,
            stride=40,
            pixel_format="BGRA32",
            pixels=b"x" * 400,
            backend="fake",
            captured_at_ms=1,
            cost_ms=0.5,
        )
    with pytest.raises(ValueError, match="height"):
        CapturedImage(
            width=10,
            height=-1,
            stride=40,
            pixel_format="BGRA32",
            pixels=b"x" * 400,
            backend="fake",
            captured_at_ms=1,
            cost_ms=0.5,
        )
    # Act
    good = CapturedImage(
        width=10,
        height=10,
        stride=40,
        pixel_format="BGRA32",
        pixels=b"x" * 400,
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.5,
    )
    # Assert
    assert len(good.pixels) == 400
    with pytest.raises(dataclasses.FrozenInstanceError):
        good.backend = "other"  # type: ignore[misc]


def test_hold_record_non_empty_fields_validation() -> None:
    # Arrange
    import dataclasses

    from taketurn.window.models import HoldKind, HoldRecord

    # Act & Assert
    with pytest.raises(ValueError, match="code"):
        HoldRecord(
            kind=HoldKind.KEY,
            code="",
            handle="0x1",
            ledger_handle="lh-1",
            acquired_at_ms=10,
        )
    with pytest.raises(ValueError, match="handle"):
        HoldRecord(
            kind=HoldKind.KEY,
            code="ctrl",
            handle="",
            ledger_handle="lh-1",
            acquired_at_ms=10,
        )
    with pytest.raises(ValueError, match="ledger_handle"):
        HoldRecord(
            kind=HoldKind.KEY,
            code="ctrl",
            handle="0x1",
            ledger_handle="",
            acquired_at_ms=10,
        )
    # Act
    good = HoldRecord(
        kind=HoldKind.KEY,
        code="ctrl",
        handle="0x1",
        ledger_handle="lh-1",
        acquired_at_ms=10,
    )
    # Assert
    assert good.code == "ctrl"
    with pytest.raises(dataclasses.FrozenInstanceError):
        good.code = "alt"  # type: ignore[misc]


def test_observation_image_payload_validation() -> None:
    # Arrange
    from taketurn.models import SessionId
    from taketurn.window.models import (
        Bounds,
        CoordinateSpace,
        DecorationDelta,
        MonitorInfo,
        Observation,
    )

    client = Bounds(0, 0, 800, 600, CoordinateSpace.CLIENT)
    window = Bounds(0, 0, 822, 656, CoordinateSpace.SCREEN)
    deco = DecorationDelta(dx=22, dy=56, border_x=11, titlebar_y=45, derived_at_ms=100)
    monitor = MonitorInfo("m1", Bounds(0, 0, 1920, 1080, CoordinateSpace.SCREEN), 1.0, True)
    # Act & Assert
    with pytest.raises(ValueError, match="at least one of image_ref or image_bytes"):
        Observation(
            session_id=SessionId("ses_test"),
            client_bounds=client,
            window_bounds=window,
            decoration=deco,
            dpi_scale=1.0,
            monitor=monitor,
            backend="fake",
            captured_at_ms=5,
        )
    with pytest.raises(ValueError, match="observation_id"):
        Observation(
            session_id=SessionId("ses_test"),
            client_bounds=client,
            window_bounds=window,
            decoration=deco,
            dpi_scale=1.0,
            monitor=monitor,
            backend="fake",
            captured_at_ms=5,
            observation_id="invalid_id",
            image_ref="sessions/s1/obs.png",
        )
    # Act
    obs = Observation(
        session_id=SessionId("ses_test"),
        client_bounds=client,
        window_bounds=window,
        decoration=deco,
        dpi_scale=1.0,
        monitor=monitor,
        backend="fake",
        captured_at_ms=5,
        image_ref="sessions/s1/obs.png",
    )
    # Assert
    assert obs.observation_id.startswith("obs_")
    assert obs.schema_version == 1


def test_observation_serialization_round_trip() -> None:
    # Arrange
    from taketurn.errors import SchemaVersionError
    from taketurn.models import SessionId
    from taketurn.window.models import (
        Bounds,
        CoordinateSpace,
        DecorationDelta,
        MonitorInfo,
        Observation,
    )

    obs = Observation(
        session_id=SessionId("ses_test"),
        client_bounds=Bounds(0, 0, 800, 600, CoordinateSpace.CLIENT),
        window_bounds=Bounds(0, 0, 822, 656, CoordinateSpace.SCREEN),
        decoration=DecorationDelta(dx=22, dy=56, border_x=11, titlebar_y=45, derived_at_ms=100),
        dpi_scale=1.0,
        monitor=MonitorInfo("m1", Bounds(0, 0, 1920, 1080, CoordinateSpace.SCREEN), 1.0, True),
        backend="fake",
        captured_at_ms=5,
        image_ref="sessions/123/obs.png",
    )
    # Act
    payload = obs.to_dict()
    restored = Observation.from_dict(payload)
    # Assert
    assert restored == obs
    assert payload["schema_version"] == 1
    assert str(payload["observation_id"]).startswith("obs_")
    # Act & Assert
    bad = dict(payload)
    bad["schema_version"] = 2
    with pytest.raises(SchemaVersionError):
        Observation.from_dict(bad)


def test_models_import_boundary() -> None:
    # Arrange
    source_path = Path("src/taketurn/window/models.py")
    # Act & Assert
    if not source_path.is_file():
        pytest.skip("src/taketurn/window/models.py absent (red phase)")
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and node.module.startswith("taketurn")
        ):
            assert node.module in (
                "taketurn.errors",
                "taketurn.models",
            ), f"models.py imports from {node.module}"
            if node.module == "taketurn.models":
                assert [a.name for a in node.names] == [
                    "SessionId"
                ], "models.py may only import SessionId"
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("taketurn"), f"models.py imports {alias.name}"
    text = source_path.read_text(encoding="utf-8")
    assert "taketurn.window.adapters" not in text
    assert "taketurn.session" not in text
    assert "taketurn.concurrency" not in text
    assert "ctypes" not in text


def test_window_package_marker_exports_nothing() -> None:
    # Arrange
    init_path = Path("src/taketurn/window/__init__.py")
    # Act & Assert
    if not init_path.is_file():
        pytest.skip("src/taketurn/window/__init__.py absent (red phase)")
    try:
        import taketurn.window as window_pkg
    except ImportError as exc:
        pytest.skip(f"taketurn.window not importable (red phase): {exc}")
    # Phase 9 Sprint 3 Task 3 (ADR-907 / TD-GP8-11): the window package is a
    # public re-export hub for the window-target helpers; private aliases are
    # retained for one phase. WindowInfo stays unexported here.
    assert getattr(window_pkg, "__all__", []) == [
        "OpDescriptor",
        "WindowSessionTarget",
        "dict_to_observation",
        "format_window_target_key",
        "parse_bounds_value",
        "parse_window_target_key",
    ]
    assert not hasattr(window_pkg, "WindowInfo")


def test_all_eleven_entities_instantiation_happy_path() -> None:
    # Arrange
    import dataclasses
    from datetime import datetime, timezone

    from taketurn.models import SessionId
    from taketurn.window.models import (
        Bounds,
        CapturedImage,
        Coordinate,
        CoordinateSpace,
        DecorationDelta,
        GridSpec,
        HoldKind,
        HoldRecord,
        MonitorInfo,
        Observation,
        Size,
        WindowBinding,
        WindowInfo,
        WindowSelector,
    )

    bound_at = datetime(2026, 9, 20, 12, 0, 0, tzinfo=timezone.utc)
    client = Bounds(0, 0, 800, 600, CoordinateSpace.CLIENT)
    window = Bounds(0, 0, 822, 656, CoordinateSpace.SCREEN)
    deco = DecorationDelta(dx=22, dy=56, border_x=11, titlebar_y=45, derived_at_ms=100)
    monitor = MonitorInfo("m1", Bounds(0, 0, 1920, 1080, CoordinateSpace.SCREEN), 1.0, True)
    # Act
    instances = (
        WindowInfo("0x1", 100, None, "App", Size(800, 600), True, False),
        WindowBinding(
            SessionId("ses_t"),
            "0x1",
            100,
            None,
            "App",
            client,
            window,
            deco,
            1.0,
            monitor,
            bound_at,
        ),
        client,
        Coordinate(space=CoordinateSpace.CLIENT, x=10.0, y=20.0),
        deco,
        monitor,
        HoldRecord(HoldKind.KEY, "ctrl", "0x1", "lh-1", 10),
        CapturedImage(10, 10, 40, "BGRA32", b"x" * 400, "fake", 1, 0.5),
        Observation(
            SessionId("ses_t"),
            client,
            window,
            deco,
            1.0,
            monitor,
            "fake",
            5,
            image_ref="sessions/s1/obs.png",
        ),
        GridSpec(3, 3),
        WindowSelector(process_id=100),
    )
    # Assert
    assert len(instances) == 11
    for inst in instances:
        assert inst == inst
        first_field = dataclasses.fields(inst)[0].name
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(inst, first_field, getattr(inst, first_field))


def test_observation_region_grid_label_round_trip() -> None:
    # Arrange
    from taketurn.models import SessionId
    from taketurn.window.models import (
        Bounds,
        CoordinateSpace,
        DecorationDelta,
        GridSpec,
        MonitorInfo,
        Observation,
    )

    obs = Observation(
        session_id=SessionId("ses_test"),
        client_bounds=Bounds(0, 0, 800, 600, CoordinateSpace.CLIENT),
        window_bounds=Bounds(0, 0, 822, 656, CoordinateSpace.SCREEN),
        decoration=DecorationDelta(dx=22, dy=56, border_x=11, titlebar_y=45, derived_at_ms=100),
        dpi_scale=1.0,
        monitor=MonitorInfo("m1", Bounds(0, 0, 1920, 1080, CoordinateSpace.SCREEN), 1.0, True),
        backend="fake",
        captured_at_ms=5,
        image_ref="sessions/s1/obs.png",
        region=Bounds(10, 10, 100, 100, CoordinateSpace.CLIENT),
        grid=GridSpec(3, 3),
        label="cell-B3",
    )
    # Act
    restored = Observation.from_dict(obs.to_dict())
    # Assert
    assert restored == obs
    assert restored.region == Bounds(10, 10, 100, 100, CoordinateSpace.CLIENT)
    assert restored.grid == GridSpec(3, 3)
    assert restored.label == "cell-B3"


def test_hold_kind_pointer_button_member() -> None:
    # Arrange
    from taketurn.window.models import HoldKind, HoldRecord

    # Act
    rec = HoldRecord(
        kind=HoldKind.POINTER_BUTTON,
        code="left",
        handle="0x1",
        ledger_handle="lh-1",
        acquired_at_ms=1,
    )
    # Assert
    assert rec.kind is HoldKind.POINTER_BUTTON
    assert HoldKind.POINTER_BUTTON.value == "pointer_button"
    assert not hasattr(HoldKind, "BUTTON")


def test_bounds_space_restricted_to_screen_window_client() -> None:
    # Arrange
    from taketurn.window.models import Bounds, CoordinateSpace

    # Act & Assert
    with pytest.raises(ValueError, match="SCREEN/WINDOW/CLIENT"):
        Bounds(x=0, y=0, width=10, height=10, space=CoordinateSpace.PERCENT)
    with pytest.raises(ValueError, match="SCREEN/WINDOW/CLIENT"):
        Bounds(x=0, y=0, width=10, height=10, space=CoordinateSpace.GRID)


def test_observation_from_dict_rejects_non_dict_monitor_decoration() -> None:
    # Arrange
    from taketurn.models import SessionId
    from taketurn.window.models import (
        Bounds,
        CoordinateSpace,
        DecorationDelta,
        MonitorInfo,
        Observation,
    )

    obs = Observation(
        session_id=SessionId("ses_test"),
        client_bounds=Bounds(0, 0, 800, 600, CoordinateSpace.CLIENT),
        window_bounds=Bounds(0, 0, 822, 656, CoordinateSpace.SCREEN),
        decoration=DecorationDelta(dx=22, dy=56, border_x=11, titlebar_y=45, derived_at_ms=100),
        dpi_scale=1.0,
        monitor=MonitorInfo("m1", Bounds(0, 0, 1920, 1080, CoordinateSpace.SCREEN), 1.0, True),
        backend="fake",
        captured_at_ms=5,
        image_ref="sessions/s1/obs.png",
    )
    payload = obs.to_dict()
    # Act & Assert
    bad_monitor = dict(payload)
    bad_monitor["monitor"] = "m1"
    with pytest.raises(ValueError, match="monitor must be a dict"):
        Observation.from_dict(bad_monitor)
    bad_deco = dict(payload)
    bad_deco["decoration"] = "dx22"
    with pytest.raises(ValueError, match="decoration must be a dict"):
        Observation.from_dict(bad_deco)


def test_window_info_title_nullable_and_literal_validations() -> None:
    # Arrange
    from taketurn.models import SessionId
    from taketurn.window.models import (
        Bounds,
        CapturedImage,
        CoordinateSpace,
        DecorationDelta,
        GridSpec,
        MonitorInfo,
        Observation,
        Size,
        WindowInfo,
    )

    # Act
    none_title = WindowInfo("h1", 10, None, None, Size(100, 100), True, False)
    # Assert
    assert none_title.title is None
    with pytest.raises(ValueError, match="pixel_format"):
        CapturedImage(10, 10, 40, "RGB24", b"x" * 400, "fake", 1, 0.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="origin"):
        GridSpec(3, 3, origin="screen")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="observation_id"):
        Observation(
            session_id=SessionId("ses_test"),
            client_bounds=Bounds(0, 0, 800, 600, CoordinateSpace.CLIENT),
            window_bounds=Bounds(0, 0, 822, 656, CoordinateSpace.SCREEN),
            decoration=DecorationDelta(dx=1, dy=1, border_x=1, titlebar_y=1, derived_at_ms=1),
            dpi_scale=1.0,
            monitor=MonitorInfo("m1", Bounds(0, 0, 1920, 1080, CoordinateSpace.SCREEN), 1.0, True),
            backend="fake",
            captured_at_ms=5,
            image_ref="r",
            observation_id="obs_abc",
        )
