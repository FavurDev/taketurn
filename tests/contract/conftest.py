"""Contract conftest: shared live TTIC environment fixture (Phase 9 Sprint 1 Task 3)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 3: Created shared live TTIC environment fixture.
from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import dataclass

import pytest_asyncio

from taketurn.instrument.service import InstrumentService
from taketurn.instrument.ttic.listener import TticListener

_BOUND = 10.0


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
