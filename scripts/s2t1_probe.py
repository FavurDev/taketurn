"""Throwaway S2T1 probe: report interpreter + mcp/websockets/pygame versions + taketurn import check (not a product utility)."""

import importlib.metadata as md
import sys

print("interpreter=" + sys.executable)
print("python=" + sys.version.replace("\n", " "))
for name in ("mcp", "websockets", "pygame", "PyInstaller"):
    try:
        print(f"{name}==" + md.version(name))
    except Exception as exc:
        print(f"{name}=MISSING ({exc})")
try:
    import taketurn  # noqa

    print("taketurn_import=OK (SEPARATION BROKEN)")
except Exception as exc:
    print("taketurn_import=FAIL (separated): " + type(exc).__name__)
