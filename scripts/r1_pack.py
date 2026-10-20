"""Throwaway X11 sync packer for R1 (not a product utility)."""

import tarfile
from pathlib import Path

ROOT = Path(".")
OUT = Path("scripts/x11_sync.tar")
EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".taketurn",
    ".venv-spike",
}
EXCLUDE_NAMES = {"x11_sync.tar", "x11_sync.tar.gz"}
INCLUDE_TOPS = ["src", "demos", "pyproject.toml", "poetry.lock", "README.md", "LICENSE"]


def keep(path: Path) -> bool:
    if path.name in EXCLUDE_NAMES:
        return False
    for part in path.parts:
        if part in EXCLUDE_DIRS:
            return False
    if path.name == "out" and "spikes" in path.parts:
        return False
    return True


if OUT.exists():
    OUT.unlink()
count = 0
with tarfile.open(OUT, "w") as tar:
    for top in INCLUDE_TOPS:
        p = ROOT / top
        if not p.exists():
            print("skip missing:", top)
            continue
        if p.is_file():
            tar.add(str(p), arcname=top)
            count += 1
        else:
            for child in sorted(p.rglob("*")):
                rel = child.relative_to(ROOT)
                if not keep(rel):
                    continue
                if child.is_file():
                    tar.add(str(child), arcname=rel.as_posix())
                    count += 1
print("packed files:", count, "bytes:", OUT.stat().st_size)
