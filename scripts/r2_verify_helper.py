from pathlib import Path
import glob

base = Path("demos/2048game/taketurn-demo/spikes")
for p in sorted(base.rglob("*.py")):
    line = (
        p.read_text(encoding="utf-8").splitlines()[0]
        if p.read_text(encoding="utf-8")
        else "<empty>"
    )
    print(f"{p.as_posix()} :: {line!r}")
print("---STRAYS---")
for pat in [
    "demos/2048game/taketurn-demo/tmp_probe.py",
    "demos/2048game/taketurn-demo/tmp_run_s2.py",
]:
    print(pat, Path(pat).exists())
ttx = sorted(glob.glob("scripts/ttx_*.py"))
print("ttx_count", len(ttx))
for f in ttx:
    print(f)
print("---EVIDENCE---")
print("lock", Path("demos/2048game/taketurn-demo/poetry.lock").exists())
print("img", Path("demos/2048game/taketurn-demo/docs/img/s2-windows.png").exists())
