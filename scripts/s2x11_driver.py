"""Throwaway R1 driver (host-served, container-fetched via seed_fetch.py).

Calls run_spike with platform="linux" and assert_mode=True directly because
the container runner rejects leading-dash CLI args (--platform/--assert).
"""

import sys

from spikes._common import GameProcess, write_evidence
from spikes.s2_blackbox_attach import (
    _real_screenshot_loader,
    _real_still_exporter,
    run_spike,
)
from taketurn import TakeTurn
from taketurn.window.adapters import select_adapter

print("ADAPTER_LINUX=" + select_adapter("linux").__name__, flush=True)
print("ADAPTER_HOST=" + select_adapter().__name__, flush=True)
code = run_spike(
    platform="linux",
    assert_mode=True,
    launch_timeout=15.0,
    turn_factory=TakeTurn,
    game_process_factory=GameProcess,
    screenshot_loader=_real_screenshot_loader,
    evidence_writer=write_evidence,
    still_exporter=_real_still_exporter,
)
print("EXIT=" + str(code), flush=True)
sys.exit(code)
