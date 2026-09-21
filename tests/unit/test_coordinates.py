"""Green-phase unit tests for CoordinateService (Phase 3 Sprint 3 Tasks 5/9).

Covers UT-3.1..UT-3.8 per the pseudocode blueprint plus edge cases.
Headless: pure integer-rational DPI arithmetic, no OS calls, no sleeps.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from taketurn.errors import InputRejectedError
from taketurn.models import SessionId
from taketurn.window.adapters.base import ScreenPoint
from taketurn.window.coordinates import ClientPoint, CoordinateService
from taketurn.window.models import (
    Bounds,
    Coordinate,
    CoordinateSpace,
    DecorationDelta,
    GridSpec,
    MonitorInfo,
    WindowBinding,
)


def _make_binding(
    client_bounds: Bounds,
    window_bounds: Bounds,
    dpi_scale: float = 1.0,
) -> WindowBinding:
    """Build a WindowBinding fixture with standard identity fields."""
    deco = DecorationDelta(dx=0, dy=0, border_x=0, titlebar_y=0, derived_at_ms=0)
    monitor = MonitorInfo(
        "m1",
        Bounds(0, 0, 1920, 1080, CoordinateSpace.SCREEN),
        1.0,
        True,
    )
    return WindowBinding(
        SessionId("ses_t"),
        "0x1",
        100,
        None,
        "App",
        client_bounds,
        window_bounds,
        deco,
        dpi_scale,
        monitor,
        datetime(2026, 9, 21, 12, 0, 0, tzinfo=timezone.utc),
    )


def _percent_unchecked(x: float, y: float) -> Coordinate:
    """Build a PERCENT Coordinate bypassing constructor range validation."""
    coord = object.__new__(Coordinate)
    object.__setattr__(coord, "space", CoordinateSpace.PERCENT)
    object.__setattr__(coord, "x", x)
    object.__setattr__(coord, "y", y)
    object.__setattr__(coord, "grid_cell", None)
    return coord


def test_roundtrip_anchor_points_dpi_scales() -> None:
    # Arrange
    client = Bounds(x=100, y=100, width=800, height=600, space=CoordinateSpace.CLIENT)
    window = Bounds(x=89, y=55, width=822, height=656, space=CoordinateSpace.SCREEN)
    points = [ClientPoint(x=0, y=0), ClientPoint(x=400, y=300), ClientPoint(x=800, y=600)]
    # Act & Assert
    for scale in (1.0, 1.25, 1.5, 2.0):
        binding = _make_binding(client, window, dpi_scale=scale)
        for point in points:
            screen_pt = CoordinateService.client_to_screen(binding, point)
            roundtrip = CoordinateService.screen_to_client(binding, screen_pt)
            assert roundtrip.x == point.x
            assert roundtrip.y == point.y
            assert roundtrip == point


def test_roundtrip_diverse_bounds_extents() -> None:
    # Arrange
    extents = [(640, 480), (1024, 768), (1920, 1080), (3840, 2160)]
    # Act & Assert
    for w, h in extents:
        for scale in (1.25, 1.5):
            client = Bounds(x=0, y=0, width=w, height=h, space=CoordinateSpace.CLIENT)
            window = Bounds(x=0, y=0, width=w, height=h, space=CoordinateSpace.SCREEN)
            binding = _make_binding(client, window, dpi_scale=scale)
            for point in (ClientPoint(0, 0), ClientPoint(w // 2, h // 2), ClientPoint(w, h)):
                screen_pt = CoordinateService.client_to_screen(binding, point)
                assert CoordinateService.screen_to_client(binding, screen_pt) == point


def test_roundtrip_secondary_monitor_nonzero_origin() -> None:
    # Arrange
    monitor = MonitorInfo(
        "MON-2",
        Bounds(x=1920, y=0, width=1920, height=1080, space=CoordinateSpace.SCREEN),
        1.25,
        False,
    )
    assert monitor.monitor_id == "MON-2"
    client = Bounds(x=2020, y=100, width=800, height=600, space=CoordinateSpace.CLIENT)
    window = Bounds(x=2009, y=55, width=822, height=656, space=CoordinateSpace.SCREEN)
    binding = _make_binding(client, window, dpi_scale=1.25)
    # Act & Assert
    for pt in (ClientPoint(0, 0), ClientPoint(400, 300), ClientPoint(800, 600)):
        screen_pt = CoordinateService.client_to_screen(binding, pt)
        assert screen_pt.x >= 2000
        result = CoordinateService.screen_to_client(binding, screen_pt)
        assert result.x == pt.x
        assert result.y == pt.y


def test_decoration_delta_runtime_derivation() -> None:
    # Arrange
    client = Bounds(x=100, y=100, width=800, height=600, space=CoordinateSpace.CLIENT)
    window = Bounds(x=89, y=55, width=822, height=656, space=CoordinateSpace.SCREEN)
    client2 = Bounds(x=120, y=130, width=1000, height=700, space=CoordinateSpace.CLIENT)
    window2 = Bounds(x=100, y=80, width=1040, height=770, space=CoordinateSpace.SCREEN)
    # Act
    delta1 = CoordinateService.decoration_delta(client, window)
    delta2 = CoordinateService.decoration_delta(client2, window2)
    # Assert
    assert (delta1.border_x, delta1.titlebar_y, delta1.dx, delta1.dy) == (11, 45, 22, 56)
    assert (delta2.border_x, delta2.titlebar_y, delta2.dx, delta2.dy) == (20, 50, 40, 70)
    assert delta1.derived_at_ms > 0
    assert delta2.derived_at_ms >= delta1.derived_at_ms


def test_resolve_percent_follows_resize() -> None:
    # Arrange
    coord = Coordinate(space=CoordinateSpace.PERCENT, x=0.5, y=0.5)
    small = _make_binding(
        Bounds(x=0, y=0, width=600, height=400, space=CoordinateSpace.CLIENT),
        Bounds(x=0, y=0, width=600, height=400, space=CoordinateSpace.SCREEN),
    )
    large = _make_binding(
        Bounds(x=0, y=0, width=1200, height=800, space=CoordinateSpace.CLIENT),
        Bounds(x=0, y=0, width=1200, height=800, space=CoordinateSpace.SCREEN),
    )
    # Act
    res_small = CoordinateService.resolve(small, coord)
    res_large = CoordinateService.resolve(large, coord)
    # Assert
    assert res_small == ClientPoint(x=300, y=200)
    assert res_large == ClientPoint(x=600, y=400)


def test_resolve_percent_out_of_range_raises() -> None:
    # Arrange
    binding = _make_binding(
        Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT),
        Bounds(x=0, y=0, width=822, height=656, space=CoordinateSpace.SCREEN),
    )
    # Act & Assert
    for x, y in ((1.1, 0.5), (-0.1, 0.5), (0.5, 1.5), (0.5, -0.01)):
        coord = _percent_unchecked(x, y)
        with pytest.raises(InputRejectedError) as exc_info:
            CoordinateService.resolve(binding, coord)
        assert "[0.0, 1.0]" in exc_info.value.reason
        assert str(coord) in exc_info.value.key_repr


def test_resolve_screen_refusal_and_invalid_grid_cell() -> None:
    # Arrange
    binding = _make_binding(
        Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT),
        Bounds(x=0, y=0, width=822, height=656, space=CoordinateSpace.SCREEN),
    )
    screen_coord = Coordinate(space=CoordinateSpace.SCREEN, x=500.0, y=500.0)
    spec = GridSpec(columns=5, rows=5)
    # Act & Assert: SCREEN refused
    with pytest.raises(InputRejectedError, match="allow_screen_coordinates"):
        CoordinateService.resolve(binding, screen_coord, allow_screen_coordinates=False)
    # Act: SCREEN allowed resolves
    allowed = CoordinateService.resolve(binding, screen_coord, allow_screen_coordinates=True)
    # Assert
    assert isinstance(allowed, ClientPoint)
    # Act & Assert: out-of-spec grid cell
    bad_grid = Coordinate(space=CoordinateSpace.GRID, grid_cell="Z99")
    with pytest.raises(InputRejectedError) as exc_info:
        CoordinateService.resolve(binding, bad_grid, grid_spec=spec)
    assert "5" in exc_info.value.reason
    # Act & Assert: malformed grid cell
    malformed = Coordinate(space=CoordinateSpace.GRID, grid_cell="1A")
    with pytest.raises(InputRejectedError, match="[Ii]nvalid grid cell"):
        CoordinateService.resolve(binding, malformed)


def test_grid_cells_tile_client_area_perfectly() -> None:
    # Arrange
    client = Bounds(x=0, y=0, width=1000, height=600, space=CoordinateSpace.CLIENT)
    spec = GridSpec(columns=7, rows=5)
    cells: dict[tuple[int, int], Bounds] = {}
    # Act
    for col in range(7):
        for row in range(1, 6):
            cell = CoordinateService.grid_cell_bounds(client, spec, f"{chr(65 + col)}{row}")
            cells[(col, row)] = cell
    # Assert: grid dimensions exact and total area exact
    assert (spec.columns, spec.rows) == (7, 5)
    assert len(cells) == 7 * 5
    total = sum(c.width * c.height for c in cells.values())
    assert total == 1000 * 600
    # Assert: adjacent cells share exact boundary
    for col in range(6):
        for row in range(1, 6):
            left = cells[(col, row)]
            right = cells[(col + 1, row)]
            assert left.x + left.width == right.x
    for col in range(7):
        for row in range(1, 5):
            top = cells[(col, row)]
            bottom = cells[(col, row + 1)]
            assert top.y + top.height == bottom.y


def test_client_point_validation_rejects_non_integers() -> None:
    # Arrange & Act & Assert
    with pytest.raises(ValueError, match="x must be an integer"):
        ClientPoint(x=1.5, y=0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="y must be an integer"):
        ClientPoint(x=0, y="3")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="must be an integer"):
        ClientPoint(x=True, y=0)  # type: ignore[arg-type]


def test_roundtrip_negative_client_coordinates() -> None:
    # Arrange
    binding = _make_binding(
        Bounds(x=100, y=100, width=800, height=600, space=CoordinateSpace.CLIENT),
        Bounds(x=89, y=55, width=822, height=656, space=CoordinateSpace.SCREEN),
        dpi_scale=1.25,
    )
    point = ClientPoint(x=-10, y=-20)
    # Act
    screen_pt = CoordinateService.client_to_screen(binding, point)
    result = CoordinateService.screen_to_client(binding, screen_pt)
    # Assert
    assert result == point


def test_decoration_delta_borderless_window_is_zero() -> None:
    # Arrange
    bounds = Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT)
    window = Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN)
    # Act
    delta = CoordinateService.decoration_delta(bounds, window)
    # Assert
    assert (delta.dx, delta.dy, delta.border_x, delta.titlebar_y) == (0, 0, 0, 0)


def test_parse_grid_cell_multi_letter_and_leading_zero() -> None:
    # Arrange & Act & Assert: multi-letter columns
    assert CoordinateService.parse_grid_cell("AA1") == (26, 0)
    assert CoordinateService.parse_grid_cell("AB5") == (27, 4)
    # Act & Assert: leading zero rejected
    with pytest.raises(InputRejectedError, match="[Ii]nvalid grid cell"):
        CoordinateService.parse_grid_cell("A01")
    with pytest.raises(InputRejectedError, match="[Ii]nvalid grid cell"):
        CoordinateService.parse_grid_cell("1A")
    with pytest.raises(InputRejectedError, match="[Ii]nvalid grid cell"):
        CoordinateService.parse_grid_cell("")


def test_translation_and_delta_type_validation() -> None:
    # Arrange
    binding = _make_binding(
        Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT),
        Bounds(x=0, y=0, width=822, height=656, space=CoordinateSpace.SCREEN),
    )
    # Act & Assert
    with pytest.raises(ValueError):
        CoordinateService.client_to_screen(binding, ScreenPoint(x=1, y=2))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CoordinateService.screen_to_client(binding, ClientPoint(x=1, y=2))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CoordinateService.decoration_delta(
            Bounds(x=0, y=0, width=10, height=10, space=CoordinateSpace.SCREEN),
            Bounds(x=0, y=0, width=10, height=10, space=CoordinateSpace.SCREEN),
        )


def test_resolve_client_grid_and_unsupported_space() -> None:
    # Arrange
    binding = _make_binding(
        Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT),
        Bounds(x=0, y=0, width=822, height=656, space=CoordinateSpace.SCREEN),
    )
    # Act & Assert: CLIENT passthrough
    assert CoordinateService.resolve(
        binding, Coordinate(space=CoordinateSpace.CLIENT, x=10.0, y=20.0)
    ) == ClientPoint(x=10, y=20)
    # Act & Assert: GRID center
    grid_pt = CoordinateService.resolve(
        binding,
        Coordinate(space=CoordinateSpace.GRID, grid_cell="A1"),
        grid_spec=GridSpec(columns=2, rows=2),
    )
    assert isinstance(grid_pt, ClientPoint)
    # Act & Assert: GRID without cell rejected
    missing = object.__new__(Coordinate)
    object.__setattr__(missing, "space", CoordinateSpace.GRID)
    object.__setattr__(missing, "x", 0.0)
    object.__setattr__(missing, "y", 0.0)
    object.__setattr__(missing, "grid_cell", None)
    with pytest.raises(InputRejectedError, match="grid_cell"):
        CoordinateService.resolve(binding, missing)
    # Act & Assert: unsupported WINDOW space rejected
    with pytest.raises(InputRejectedError, match="[Uu]nsupported"):
        CoordinateService.resolve(binding, Coordinate(space=CoordinateSpace.WINDOW, x=1.0, y=1.0))


def test_trunc_div_sign_branches() -> None:
    # Arrange / Act / Assert: sign combinations of truncation toward zero.
    assert CoordinateService._trunc_div(7, 2) == 3
    # Act / Assert: negative numerator truncates toward zero.
    assert CoordinateService._trunc_div(-7, 2) == -3
    # Act / Assert: negative denominator flips sign.
    assert CoordinateService._trunc_div(7, -2) == -3
    # Act / Assert: both negative cancel out.
    assert CoordinateService._trunc_div(-7, -2) == 3


def test_client_to_screen_exact_quarter_dpi_value() -> None:
    # Arrange: 1.25 DPI binding anchored at origin.
    binding = _make_binding(
        Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT),
        Bounds(x=0, y=0, width=1000, height=750, space=CoordinateSpace.SCREEN),
        dpi_scale=1.25,
    )
    # Act
    result = CoordinateService.client_to_screen(binding, ClientPoint(x=40, y=50))
    # Assert: 40 * 5 // 4 == 50 and 50 * 5 // 4 == 62 (truncation exact).
    assert (result.x, result.y) == (50, 62)
