"""ObserveFacade implementation (extracted from taketurn/__init__.py)."""

# CHANGELOG:
# - Phase 9 Sprint 3: ruff format + I001 import sorting
#   (commit 7b8d2b0, formatting-only, zero behavior change).

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from taketurn.facades.bounds import bounds_to_dict, parse_bounds
from taketurn.models import OperationTiming, SessionId

if TYPE_CHECKING:
    pass


class ObserveFacade:
    """Observation namespace routing through SessionRegistry.execute."""

    def __init__(self, taketurn: Any) -> None:
        """Bind the facade to its owning TakeTurn composition root.

        Args:
            taketurn: Owning facade providing sessions and storage.
        """
        self._tt = taketurn

    def capture(
        self,
        session_id: SessionId,
        label: str | None = None,
        inline_bytes: bool = True,
        timing: OperationTiming | None = None,
    ) -> Any:
        """Capture an observation of the session's bound window.

        Args:
            session_id: Session whose window to observe.
            label: Optional observation label.
            inline_bytes: When True, include raw image bytes.
            timing: Optional operation timing contract.

        Returns:
            Typed Observation for the capture.
        """
        from taketurn.window.models import Observation

        payload: dict[str, object] = {"inline_bytes": inline_bytes}
        if label is not None:
            payload["label"] = label
        result = self._tt._sessions.execute(session_id, "observe", payload, timing)
        return Observation.from_dict(dict(result))

    def crop(
        self,
        session_id: SessionId,
        observation: Any,
        region: Any,
        timing: OperationTiming | None = None,
    ) -> Any:
        """Crop a region from an observation.

        Args:
            session_id: Session owning the observation.
            observation: Observation instance or plain mapping.
            region: Bounds instance or plain mapping.
            timing: Optional operation timing contract.

        Returns:
            Cropped Observation preserving the source observation id.
        """
        from taketurn.window.models import Observation

        obs_payload: object = (
            observation.to_dict() if hasattr(observation, "client_bounds") else observation
        )
        region_payload: object = bounds_to_dict(region) if hasattr(region, "x") else region
        result = self._tt._sessions.execute(
            session_id,
            "crop_observation",
            {"observation": obs_payload, "region": region_payload},
            timing,
        )
        cropped = Observation.from_dict(dict(result))
        return replace(cropped, client_bounds=region)

    def grid(
        self,
        session_id: SessionId,
        cell: str,
        grid: Any,
        timing: OperationTiming | None = None,
    ) -> Any:
        """Resolve grid cell bounds within the bound window's client area.

        Args:
            session_id: Session whose window owns the grid.
            cell: Cell reference such as B2.
            grid: GridSpec instance or plain mapping.
            timing: Optional operation timing contract.

        Returns:
            Bounds for the requested cell.
        """

        grid_payload: object = (
            {"columns": grid.columns, "rows": grid.rows} if hasattr(grid, "columns") else grid
        )
        result = self._tt._sessions.execute(
            session_id, "grid_cell_bounds", {"cell": cell, "grid": grid_payload}, timing
        )
        return parse_bounds(result)
