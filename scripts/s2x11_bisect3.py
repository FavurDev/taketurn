"""Throwaway R1 bisect driver 3: list all window titles."""

from taketurn import TakeTurn

t = TakeTurn(storage_root=".taketurn")
ms = t.window.find_windows(title_contains="")
print("COUNT", len(ms), flush=True)
for m in ms:
    print("WIN", repr(getattr(m, "title", None)), getattr(m, "window_id", None), flush=True)
t.shutdown(timeout_s=5)
print("DONE", flush=True)
