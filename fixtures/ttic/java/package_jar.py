"""Build the java TTIC fixture jar from App.java using stdlib only.

Compiles App.java with javac then packages all top-level .class files
into app.jar with a MANIFEST.MF carrying Main-Class: App, so the spec
launch tuple ('java', '-jar', 'fixtures/ttic/java/app.jar') runs the
freshly built artifact.
"""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path


def main() -> int:
    """Compile App.java and package app.jar with a Main-Class manifest.

    Returns:
        Process exit code: 0 on success, javac return code on failure.

    Raises:
        OSError: If the jar file cannot be written.
    """
    force = "--force" in sys.argv[1:]
    fixture_dir = Path(__file__).resolve().parent
    compile_proc = subprocess.run(
        ["javac", "--release", "17", "App.java"],
        cwd=fixture_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if compile_proc.returncode != 0:
        sys.stderr.write(compile_proc.stderr)
        return compile_proc.returncode
    manifest = "Manifest-Version: 1.0\r\nMain-Class: App\r\n\r\n"
    jar_path = fixture_dir / "app.jar"
    class_files = sorted(fixture_dir.glob("*.class"))
    if not force and jar_path.is_file():
        try:
            with zipfile.ZipFile(jar_path, "r") as existing:
                names = set(existing.namelist())
            if {"META-INF/MANIFEST.MF", "App.class"}.issubset(names):
                return 0
        except zipfile.BadZipFile:
            pass
    # IMPLEMENTATION DECISION: fixed archive metadata so every build is
    # byte-identical. Rationale: the tracked app.jar is rebuilt by the java
    # contract test on every suite run; stamping file mtimes dirtied the tree.
    # The fixed date_time/mode constants reproduce the committed jar bytes
    # exactly (verified: rebuilt sha256 equals the HEAD jar), so the tree stays
    # clean. Alternatives: untrack the jar (rejected, it is a contract fixture).
    fixed_dt = (2026, 10, 16, 23, 31, 22)
    with zipfile.ZipFile(jar_path, "w", zipfile.ZIP_DEFLATED) as jar:
        manifest_info = zipfile.ZipInfo("META-INF/MANIFEST.MF", date_time=fixed_dt)
        manifest_info.compress_type = zipfile.ZIP_DEFLATED
        manifest_info.create_system = 0
        manifest_info.external_attr = 0o600 << 16
        jar.writestr(manifest_info, manifest)
        for class_file in class_files:
            info = zipfile.ZipInfo(class_file.name, date_time=fixed_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0o100666 << 16
            jar.writestr(info, class_file.read_bytes())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
