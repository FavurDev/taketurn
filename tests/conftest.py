"""Root tests conftest registering the ADR-007 skip-reason collection hook (ADR-FIX-001)."""

from tests.gate.skip_reasons import pytest_collection_modifyitems

__all__ = ["pytest_collection_modifyitems"]
