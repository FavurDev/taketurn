# Throwaway AC-3 verification helper (not a product utility). Public turn.runs facade only.
import json
from pathlib import Path

from taketurn import TakeTurn

TARGET = "run_ea00fbbf020916fd"
exp = json.loads(Path("demos/2048game/taketurn-demo/spikes/out/s2_x11.json").read_text())
print("EXPECTED run_id=" + exp["run_id"] + " bounds=700x800 delta_ratio=1.0 fallback_frames=True")
turn = TakeTurn(storage_root="demos/2048game/taketurn-demo/.taketurn")
runs = turn.runs.list()
print("LIST count=" + str(len(runs)))
ids = [r.run_id for r in runs]
print("IDS=" + str(ids))
print("HAS_TARGET=" + str(TARGET in ids))
try:
    pkg = turn.runs.load(TARGET)
    print("LOAD ok run_id=" + str(pkg.run_id))
    print("PKG=" + str(pkg)[:2000])
except Exception as exc:
    print("LOAD_FAILED " + type(exc).__name__ + ": " + str(exc)[:300])
if ids:
    pkg0 = turn.runs.load(ids[0])
    print("LOAD_FIRST ok run_id=" + str(pkg0.run_id))
    print("FIRST_PKG=" + str(pkg0)[:1500])
