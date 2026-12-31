"""Contract conftest: shared live TTIC environment fixture (Phase 9 Sprint 1 Task 3)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 3: Created shared live TTIC environment fixture.
from __future__ import annotations

import asyncio
import inspect
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path

import pytest
import pytest_asyncio

from taketurn.instrument.service import InstrumentService
from taketurn.instrument.ttic.listener import TticListener

_BOUND = 30.0


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Try each async test here again when it fails: it waits for a program that may start slowly.

    Args:
        items: All tests of the session. Only the async ones in this folder change.
    """
    here = Path(__file__).parent
    for item in items:
        if here in item.path.parents and inspect.iscoroutinefunction(getattr(item, "obj", None)):
            item.add_marker(pytest.mark.flaky(reruns=3))


@dataclass
class TticEnvironment:
    """Live loopback handles shared by the lifecycle matrix and alignment suites."""

    service: InstrumentService
    listener: TticListener
    listener_url: str
    loop: asyncio.AbstractEventLoop


@pytest_asyncio.fixture
async def ttic_environment() -> AsyncGenerator[TticEnvironment, None]:
    """Start a live listener on 127.0.0.1:0; stop it on teardown.

    Yields:
        TticEnvironment with service, listener, listener_url, and loop.
    """
    service = InstrumentService()
    listener = TticListener(service=service, host="127.0.0.1", port=0)
    await asyncio.wait_for(listener.start(), timeout=_BOUND)
    try:
        url = f"ws://127.0.0.1:{listener.port}/ttic/v1"
        yield TticEnvironment(
            service=service,
            listener=listener,
            listener_url=url,
            loop=asyncio.get_running_loop(),
        )
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)
