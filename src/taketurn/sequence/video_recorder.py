"""SequenceVideoRecorder: video capture lifecycle collaborator (Gauntlet 8c1aaf8e D1)."""

# CHANGELOG:
# - Phase 10 Sprint 2: Structural debt remediation; no public behavior change.

from __future__ import annotations

from typing import Any

from taketurn._logging import get_logger
from taketurn.sequence.results import VideoOutcome


class _NullVideoOutcome(VideoOutcome):
    """VideoOutcome carrying frame_count 0 for null backends."""

    __slots__ = ("_frame_count",)

    def __init__(self) -> None:
        """Initialise a not_requested outcome with zero frames."""
        super().__init__(status="not_requested", backend=None, reason="", path=None)
        object.__setattr__(self, "_frame_count", 0)

    @property
    def frame_count(self) -> int:
        """Return zero frames recorded."""
        return 0


class SequenceVideoRecorder:
    """Manage video backend lifecycle for interaction sequences."""

    def __init__(self, video_backend: Any = None, frame_rate: int = 10) -> None:
        """Store the video backend and frame rate.

        Args:
            video_backend: Video backend or None for no-op recording.
            frame_rate: Frames per second for capture.
        """
        self._video_backend = video_backend
        self._frame_rate = frame_rate

    def start_recording(self, session_id: str, interaction_id: str, bounds: Any) -> Any:
        """Begin a recording session.

        Args:
            session_id: Session identifier.
            interaction_id: Interaction identifier.
            bounds: Capture bounds.

        Returns:
            Opaque recording session handle.
        """
        _ = (session_id, interaction_id, bounds)
        if self._video_backend is None:
            return None
        start = getattr(self._video_backend, "start", None)
        if callable(start):
            try:
                start("runs/" + interaction_id)
            except Exception as exc:
                get_logger(session_id).warning(f"Video recording start failed: {exc}")
        return {"session_id": session_id, "interaction_id": interaction_id}

    def stop_recording(self, session: Any) -> VideoOutcome:
        """Finalize a recording session.

        Args:
            session: Handle from start_recording.

        Returns:
            VideoOutcome with frame_count 0 for null backends.
        """
        _ = session
        if self._video_backend is None:
            return _NullVideoOutcome()
        stop = getattr(self._video_backend, "stop", None)
        if callable(stop):
            try:
                outcome = stop()
                if isinstance(outcome, VideoOutcome):
                    return outcome
            except Exception as exc:
                get_logger().warning(f"Video recording stop failed: {exc}")
        return _NullVideoOutcome()
