"""Throwaway game-env setup + separation check for R4 (not a product utility)."""
import subprocess
import sys

venv_py = "demos/2048game/.venv-spike/Scripts/python.exe"
r1 = subprocess.run(
    [venv_py, "-m", "pip", "install", "-r", "demos/2048game/requirements.txt"]
).returncode
print("pip install rc:", r1)
r2 = subprocess.run(
    [venv_py, "-c", "import taketurn"], capture_output=True, text=True
)
print("import taketurn rc:", r2.returncode)
print("stderr tail:", (r2.stderr or "")[-200:])
sys.exit(0 if r1 == 0 else 1)
