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
    fixture_dir = Path(__file__).resolve().parent
    compile_proc = subprocess.run(
        ["javac", "App.java"], cwd=fixture_dir, capture_output=True, text=True
    )
    if compile_proc.returncode != 0:
        sys.stderr.write(compile_proc.stderr)
        return compile_proc.returncode
    manifest = "Manifest-Version: 1.0\r\nMain-Class: App\r\n\r\n"
    jar_path = fixture_dir / "app.jar"
    class_files = sorted(fixture_dir.glob("*.class"))
    with zipfile.ZipFile(jar_path, "w", zipfile.ZIP_DEFLATED) as jar:
        jar.writestr("META-INF/MANIFEST.MF", manifest)
        for class_file in class_files:
            jar.write(class_file, class_file.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
