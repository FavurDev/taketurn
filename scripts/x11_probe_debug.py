"""Throwaway X11 find_windows traceback helper (Task 6 R1 debug, not a product utility)."""

import traceback
from taketurn import TakeTurn

tt = TakeTurn(storage_root="/tmp/ttdbg")
try:
    wins = tt.window.find_windows(title_contains="Favur 2048")
    print("COUNT:", len(wins))
    for w in wins:
        print("WIN:", w)
except Exception:
    traceback.print_exc()
