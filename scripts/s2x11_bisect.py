"""Throwaway R1 bisect driver: phase-by-phase prints to isolate the hang."""

import sys

from taketurn import TakeTurn

print("PHASE0_TAKE_TURN", flush=True)
t = TakeTurn(storage_root=".taketurn")
print("PHASE1_TURN_OK", flush=True)
ms = t.window.find_windows(title_contains="Favur 2048")
print("PHASE2_FOUND", len(ms), flush=True)
for m in ms:
    print("MATCH", getattr(m, "title", None), getattr(m, "window_id", None), flush=True)
sid = t.window.attach_window(title_contains="Favur 2048", assume_ownership=True)
print("PHASE3_ATTACHED", sid, flush=True)
b = t.window.bounds(sid)
print("PHASE4_BOUNDS", getattr(b, "width", None), getattr(b, "height", None), flush=True)
t.shutdown(timeout_s=5)
print("PHASE5_DONE", flush=True)
sys.exit(0)
