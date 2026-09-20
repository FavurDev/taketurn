"""TakeTurn public facade and composition root (Milestone M1)."""

# CHANGELOG:
# - Phase 2 Sprint 1: Assembled TakeTurn facade shell wiring RuntimeConfig and StorageManager.
# - Phase 2 Sprint 2 Task 1: Extended re-exports for session value types and SessionTarget.

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from pathlib import Path

from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.config import RuntimeConfig
from taketurn.connections import ConnectionRegistry
from taketurn.errors import (
    ConnectionExistsError,
    ConnectionNotFoundError,
    SchemaVersionError,
    StorageContainmentError,
    StorageEntryNotFoundError,
    StorageRootError,
    TakeTurnError,
)
from taketurn.models import (
    CleanupWarning,
    CloseReport,
    ConnectionDefinition,
    ConnectionId,
    OperationTiming,
    ResourceKind,
    SecretToken,
    SessionId,
    SessionRecord,
    SessionStatus,
    SessionSummary,
)
from taketurn.runtime import AsyncRuntime
from taketurn.session import SessionRegistry, SessionTarget
from taketurn.timing import Clock, SystemClock

try:
    __version__ = _pkg_version("taketurn")
except (PackageNotFoundError, ValueError):
    __version__ = "0.1.0"


class TakeTurn:
    """Public facade and composition root for Milestone M1."""

    def __init__(
        self,
        storage_root: Path | str,
        config: RuntimeConfig | None = None,
        runtime: AsyncRuntime | None = None,
        coordinator: ConcurrencyCoordinator | None = None,
        capabilities: CapabilityGate | None = None,
        clock: Clock | None = None,
    ) -> None:
        """Initialize the TakeTurn facade, validating storage root and creating layout.

        Args:
            storage_root: Candidate storage root as Path or str.
            config: Optional pre-built RuntimeConfig used directly when provided.
            runtime: Optional shared AsyncRuntime; constructs its own when None.
            coordinator: Optional ConcurrencyCoordinator; fresh instance when None.
            capabilities: Optional CapabilityGate; fresh instance when None.
            clock: Optional Clock; SystemClock when None.

        Raises:
            ValueError: If config is not a RuntimeConfig or storage_root is not Path/str.
            StorageRootError: If the storage root is invalid.
        """
        if config is not None:
            if not isinstance(config, RuntimeConfig):
                raise ValueError("config must be a RuntimeConfig instance")
            self._config = config
        else:
            if not isinstance(storage_root, (str, Path)):
                raise ValueError("storage_root must be a Path or str")
            root = (
                storage_root if isinstance(storage_root, Path) else Path(storage_root)
            )
            self._config = RuntimeConfig(storage_root=root)
        self._storage = StorageManager(self._config)
        self._runtime = runtime if runtime is not None else AsyncRuntime()
        self._coordinator = (
            coordinator if coordinator is not None else ConcurrencyCoordinator()
        )
        self._capabilities = (
            capabilities if capabilities is not None else CapabilityGate()
        )
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._sessions = SessionRegistry(
            storage_manager=self._storage,
            runtime=self._runtime,
            coordinator=self._coordinator,
            capability_gate=self._capabilities,
            clock=self._clock,
        )
        self._connections = ConnectionRegistry(storage_manager=self._storage)

    @property
    def config(self) -> RuntimeConfig:
        """Return the immutable RuntimeConfig associated with this facade.

        Returns:
            The frozen RuntimeConfig held by this facade.
        """
        return self._config

    @property
    def connections(self) -> ConnectionRegistry:
        """Return the ConnectionRegistry held by this facade.

        Returns:
            The persistent ConnectionRegistry for MCP connections.
        """
        return self._connections

    @property
    def capabilities(self) -> CapabilityGate:
        """Return the CapabilityGate held by this facade.

        Returns:
            The CapabilityGate injected into the session registry.
        """
        return self._capabilities

    def shutdown(self) -> None:
        """Idempotently stop the runtime loop thread without closing sessions."""
        if hasattr(self, "_runtime") and self._runtime is not None:
            self._runtime.shutdown()


__all__: list[str] = [
    "TakeTurn",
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
]
