"""Adapter packages (Phase 3). Imported lazily by the composition root in M4."""

from src.instrumentation.adapters.supervisor import AdapterSet, start_adapters

__all__ = ["AdapterSet", "start_adapters"]
