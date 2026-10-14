"""Throwaway .venv-spike creator for R4 (not a product utility)."""
import subprocess
import sys

rc = subprocess.run(
    [sys.executable, "-m", "venv", "demos/2048game/.venv-spike"]
).returncode
print("venv rc:", rc)
