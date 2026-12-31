"""Build-if-stale runner for the C++ TTIC fixture (stdlib only)."""

# CHANGELOG:
# - Phase 5 Sprint 4 Task 2: Created build-if-stale runner for C++ fixture.

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _candidates(build_dir: Path) -> list[Path]:
    """List candidate fixture binary paths for the build directory.

    Args:
        build_dir: CMake build directory to search.

    Returns:
        Candidate executable paths in search order.
    """
    if os.name == "nt":
        return [
            build_dir / "Release" / "ttic_cpp_fixture.exe",
            build_dir / "Debug" / "ttic_cpp_fixture.exe",
            build_dir / "ttic_cpp_fixture.exe",
        ]
    return [build_dir / "ttic_cpp_fixture"]


def main() -> int:
    """Build the fixture if stale, then exec it forwarding argv and env.

    Returns:
        Process exit code of the configure, build, or fixture run.
    """
    fixture_dir = Path(__file__).resolve().parent
    # Use a platform-scoped build dir on non-Windows so a shared workspace
    # containing a Windows CMakeCache.txt does not break Linux CMake builds.
    build_dir = fixture_dir / ("build" if os.name == "nt" else f"build-{sys.platform}")
    source = fixture_dir / "main.cpp"
    exe: Path | None = next((p for p in _candidates(build_dir) if p.is_file()), None)
    if exe is None or source.stat().st_mtime > exe.stat().st_mtime:
        cfg = subprocess.run(["cmake", "-B", str(build_dir), "-S", str(fixture_dir)])
        if cfg.returncode != 0:
            print("cmake configure failed", file=sys.stderr)
            return cfg.returncode
        bld = subprocess.run(["cmake", "--build", str(build_dir), "--config", "Release"])
        if bld.returncode != 0:
            print("cmake build failed", file=sys.stderr)
            return bld.returncode
        exe = next((p for p in _candidates(build_dir) if p.is_file()), None)
        if exe is None:
            print("executable not found after build", file=sys.stderr)
            return 1
    if "--build-only" in sys.argv[1:]:
        return 0
    proc = subprocess.run([str(exe), *sys.argv[1:]], env=dict(os.environ))
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
