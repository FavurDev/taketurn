"""Window coordinate translation service (Phase 3 Sprint 3 Task 5).

Pure integer-rational DPI arithmetic per ADR-305 with zero OS calls.

Public interface:

    ClientPoint: Frozen integer point in CLIENT space.
    CoordinateService: client_to_screen, screen_to_client,
        decoration_delta, resolve, parse_grid_cell, grid_cell_bounds.
    ScreenPoint: Re-exported from taketurn.window.adapters.base.
"""

# CHANGELOG:
# - Phase 3 Sprint 3 Task 5: Created CoordinateService with rational DPI arithmetic.

from __future__ import annotations

import re
import string
import time
from dataclasses import dataclass

from taketurn.errors import InputRejectedError
from taketurn.window.adapters.base import ScreenPoint
from taketurn.window.models import (
    Bounds,
    Coordinate,
    CoordinateSpace,
    DecorationDelta,
    GridSpec,
    WindowBinding,
)

__all__ = ["ClientPoint", "CoordinateService", "ScreenPoint"]

_GRID_CELL_RE = re.compile(r"^([A-Za-z]+)([1-9][0-9]*)$")


@dataclass(frozen=True)
class ClientPoint:
    """Integer point in CLIENT coordinate space.

    Args:
        x: Horizontal offset, must be an int (bools rejected).
        y: Vertical offset, must be an int (bools rejected).
    """

    x: int
    y: int

    def __post_init__(self) -> None:
        if isinstance(self.x, bool) or not isinstance(self.x, int):
            raise ValueError(f"x must be an integer, got {self.x!r}")
        if isinstance(self.y, bool) or not isinstance(self.y, int):
            raise ValueError(f"y must be an integer, got {self.y!r}")


class CoordinateService:
    """Pure coordinate translation with rational DPI scaling."""

    @staticmethod
    def _dpi_ratio(binding: WindowBinding) -> tuple[int, int]:
        ratio = float(binding.dpi_scale).as_integer_ratio()
        return (ratio[0], ratio[1])

    @staticmethod
    def _trunc_div(numerator: int, denominator: int) -> int:
        # IMPLEMENTATION DECISION: truncation-toward-zero on the forward path.
        # Rationale: floor division drifts for negative offsets
        # (e.g. (-10 * 5) // 4 == -13, whose floor inverse is -11, not -10),
        # while truncation gives -12 whose floor inverse is exactly -10.
        # Alternatives: floor/floor per a literal pseudocode reading (fails
        # test_roundtrip_negative_client_coordinates); round-half-even
        # (breaks exactness at .5 anchors). Non-negative values unaffected.
        quotient = abs(numerator) // abs(denominator)
        if (numerator < 0) != (denominator < 0):
            return -quotient
        return quotient

    @staticmethod
    def client_to_screen(binding: WindowBinding, point: ClientPoint) -> ScreenPoint:
        """Convert a client point to absolute screen coordinates.

        Args:
            binding: Bound window record carrying origin and DPI scale.
            point: Client-relative integer point.

        Returns:
            Absolute virtual screen point.

        Raises:
            ValueError: If point or binding has an unexpected type.
        """
        if not isinstance(point, ClientPoint):
            raise ValueError(f"point must be a ClientPoint, got {type(point).__name__}")
        if not isinstance(binding, WindowBinding):
            raise ValueError(f"binding must be a WindowBinding, got {type(binding).__name__}")
        numerator, denominator = CoordinateService._dpi_ratio(binding)
        scaled_x = CoordinateService._trunc_div(point.x * numerator, denominator)
        scaled_y = CoordinateService._trunc_div(point.y * numerator, denominator)
        return ScreenPoint(
            x=binding.client_bounds.x + scaled_x,
            y=binding.client_bounds.y + scaled_y,
        )

    @staticmethod
    def screen_to_client(binding: WindowBinding, point: ScreenPoint) -> ClientPoint:
        """Convert an absolute screen point back to client coordinates.

        Args:
            binding: Bound window record carrying origin and DPI scale.
            point: Absolute virtual screen point.

        Returns:
            Client-relative integer point.

        Raises:
            ValueError: If point or binding has an unexpected type.
        """
        if not isinstance(point, ScreenPoint):
            raise ValueError(f"point must be a ScreenPoint, got {type(point).__name__}")
        if not isinstance(binding, WindowBinding):
            raise ValueError(f"binding must be a WindowBinding, got {type(binding).__name__}")
        numerator, denominator = CoordinateService._dpi_ratio(binding)
        delta_x = point.x - binding.client_bounds.x
        delta_y = point.y - binding.client_bounds.y
        return ClientPoint(
            x=(delta_x * denominator) // numerator,
            y=(delta_y * denominator) // numerator,
        )

    @staticmethod
    def decoration_delta(client_bounds: Bounds, window_bounds: Bounds) -> DecorationDelta:
        """Derive decoration offsets dynamically at call time.

        Args:
            client_bounds: Client-area bounds, must carry CLIENT space.
            window_bounds: Window bounds, must carry SCREEN space.

        Returns:
            DecorationDelta with call-time derived_at_ms.

        Raises:
            ValueError: If either bounds carries the wrong space tag.
        """
        if client_bounds.space is not CoordinateSpace.CLIENT:
            raise ValueError(f"client_bounds must use CLIENT space, got {client_bounds.space}")
        if window_bounds.space is not CoordinateSpace.SCREEN:
            raise ValueError(f"window_bounds must use SCREEN space, got {window_bounds.space}")
        border_x = client_bounds.x - window_bounds.x
        titlebar_y = client_bounds.y - window_bounds.y
        dx = window_bounds.width - client_bounds.width
        dy = window_bounds.height - client_bounds.height
        now_ms = int(time.monotonic() * 1000)
        return DecorationDelta(
            dx=dx, dy=dy, border_x=border_x, titlebar_y=titlebar_y, derived_at_ms=now_ms
        )

    @staticmethod
    def parse_grid_cell(cell_str: str) -> tuple[int, int]:
        """Parse spreadsheet grid notation into zero-based indices.

        Args:
            cell_str: Cell reference such as "A1" or "AA1".

        Returns:
            Tuple of (col_index, row_index), both zero-based.

        Raises:
            InputRejectedError: If the cell syntax is malformed.
        """
        match = _GRID_CELL_RE.match(cell_str)
        if match is None:
            raise InputRejectedError(
                key_repr=cell_str, reason=f"Invalid grid cell format: {cell_str!r}"
            )
        col_letters = match.group(1)
        row_digits = match.group(2)
        radix = len(string.ascii_uppercase)
        base = ord("A")
        col_value = 0
        for char in col_letters.upper():
            digit = ord(char) - base + 1
            col_value = col_value * radix + digit
        col_index = col_value - 1
        row_index = int(row_digits) - 1
        return (col_index, row_index)

    @staticmethod
    def grid_cell_bounds(client_bounds: Bounds, grid_spec: GridSpec, cell_str: str) -> Bounds:
        """Compute the exact client sub-bounds for one grid cell.

        Args:
            client_bounds: Client-area bounds to tile.
            grid_spec: Grid dimensions.
            cell_str: Cell reference such as "A1".

        Returns:
            Bounds of the cell in CLIENT space.

        Raises:
            InputRejectedError: If the cell is malformed or outside the spec.
        """
        col_idx, row_idx = CoordinateService.parse_grid_cell(cell_str)
        if col_idx >= grid_spec.columns or row_idx >= grid_spec.rows:
            raise InputRejectedError(
                key_repr=cell_str,
                reason=(
                    "Grid cell outside grid spec bounds of cols="
                    + str(grid_spec.columns)
                    + ", rows="
                    + str(grid_spec.rows)
                ),
            )
        base_w = client_bounds.width // grid_spec.columns
        rem_w = client_bounds.width % grid_spec.columns
        base_h = client_bounds.height // grid_spec.rows
        rem_h = client_bounds.height % grid_spec.rows
        extra_w = 1 if col_idx < rem_w else 0
        extra_h = 1 if row_idx < rem_h else 0
        cell_x = col_idx * base_w + min(col_idx, rem_w)
        cell_w = base_w + extra_w
        cell_y = row_idx * base_h + min(row_idx, rem_h)
        cell_h = base_h + extra_h
        return Bounds(x=cell_x, y=cell_y, width=cell_w, height=cell_h, space=CoordinateSpace.CLIENT)

    @staticmethod
    def resolve(
        binding: WindowBinding,
        coordinate: Coordinate,
        grid_spec: GridSpec | None = None,
        allow_screen_coordinates: bool = False,
    ) -> ClientPoint:
        """Resolve a coordinate in any space to a ClientPoint.

        Args:
            binding: Bound window record.
            coordinate: Coordinate to resolve.
            grid_spec: Grid dimensions for GRID space; defaults to 10x10.
            allow_screen_coordinates: Whether SCREEN space is accepted.

        Returns:
            Resolved client point.

        Raises:
            InputRejectedError: On SCREEN refusal, PERCENT range violation,
                GRID errors, or unsupported spaces.
        """
        if coordinate.space is CoordinateSpace.SCREEN:
            if not allow_screen_coordinates:
                raise InputRejectedError(
                    key_repr=str(coordinate),
                    reason="SCREEN coordinates refused while allow_screen_coordinates is False",
                )
            screen_pt = ScreenPoint(x=int(coordinate.x), y=int(coordinate.y))
            return CoordinateService.screen_to_client(binding, screen_pt)
        if coordinate.space is CoordinateSpace.CLIENT:
            return ClientPoint(x=int(coordinate.x), y=int(coordinate.y))
        if coordinate.space is CoordinateSpace.PERCENT:
            if coordinate.x < 0.0 or coordinate.x > 1.0 or coordinate.y < 0.0 or coordinate.y > 1.0:
                raise InputRejectedError(
                    key_repr=str(coordinate),
                    reason=f"PERCENT coordinate out of valid range [0.0, 1.0]: ({coordinate.x}, {coordinate.y})",
                )
            resolved_x = int(round(coordinate.x * binding.client_bounds.width))
            resolved_y = int(round(coordinate.y * binding.client_bounds.height))
            return ClientPoint(x=resolved_x, y=resolved_y)
        if coordinate.space is CoordinateSpace.GRID:
            if coordinate.grid_cell is None:
                raise InputRejectedError(
                    key_repr=str(coordinate),
                    reason="grid_cell identifier is required for GRID space",
                )
            default_dim = 8 + 2
            active_grid = (
                grid_spec
                if grid_spec is not None
                else GridSpec(columns=default_dim, rows=default_dim)
            )
            cell_bounds = CoordinateService.grid_cell_bounds(
                binding.client_bounds, active_grid, coordinate.grid_cell
            )
            center_x = cell_bounds.x + cell_bounds.width // 2
            center_y = cell_bounds.y + cell_bounds.height // 2
            return ClientPoint(x=center_x, y=center_y)
        raise InputRejectedError(
            key_repr=str(coordinate),
            reason=f"Unsupported coordinate space: {coordinate.space}",
        )
