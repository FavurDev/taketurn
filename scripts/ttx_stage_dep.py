"""Throwaway: stage an installed pure-python package under tmp/seed/ for container fetch."""

import importlib.util
import shutil
import sys
from pathlib import Path

name = sys.argv[1]
dest = Path("tmp/seed") / name
spec = importlib.util.find_spec(name)
locs = list(spec.submodule_search_locations or [])
src = Path(locs[0])
if dest.exists():
    shutil.rmtree(dest)
shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__"))
files = sorted(p.relative_to("tmp/seed").as_posix() for p in dest.rglob("*") if p.is_file())
print("STAGED", len(files))
for f in files:
    print("FILE", f)
