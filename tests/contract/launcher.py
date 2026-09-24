"""Fixture subprocess launcher with guaranteed process reaping (Phase 5 Sprint 3 Task 5)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


class FixtureLauncher:
    """Probe toolchains and launch fixture subprocesses with guaranteed reaping.

    Args:
        timeout_seconds: Default bound for fixture execution in seconds.
    """

    def __init__(self, timeout_seconds: float = 30.0) -> None:
        self.timeout_seconds = timeout_seconds

    def probe_toolchain(self, language: str) -> tuple[bool, str | None]:
        """Probe whether a fixture toolchain is available.

        Args:
            language: Language identifier ("python", "typescript", "node").

        Returns:
            Tuple of (available, toolchain description or None).
        """
        if language == "python":
            return (True, sys.executable + " (" + sys.version.split()[0] + ")")
        if language == "typescript" or language == "node":
            node_path = shutil.which("node")
            if node_path is None:
                return (False, None)
            return (True, node_path)
        return (False, None)

    def read_run_spec(self, fixture_dir: Path) -> dict:
        """Read the fixture run.json execution spec.

        Args:
            fixture_dir: Directory containing run.json.

        Returns:
            Parsed run spec dictionary.

        Raises:
            FileNotFoundError: If run.json is missing in fixture_dir.
        """
        run_json_path = fixture_dir / "run.json"
        if not run_json_path.exists():
            raise FileNotFoundError("Missing run.json in " + str(fixture_dir))
        return json.loads(run_json_path.read_text(encoding="utf-8"))

    def launch_and_reap(
        self,
        fixture_dir: Path,
        env_vars: dict,
        timeout_override: float | None = None,
    ) -> subprocess.CompletedProcess:
        """Launch the fixture subprocess and always reap it.

        Args:
            fixture_dir: Fixture directory holding run.json.
            env_vars: Environment variables merged over os.environ.
            timeout_override: Optional timeout replacing the default.

        Returns:
            CompletedProcess with args, returncode, stdout, stderr.

        Raises:
            ValueError: If run.json lacks a 'run' command.
            subprocess.TimeoutExpired: If the fixture exceeds the timeout.
        """
        spec = self.read_run_spec(fixture_dir)
        run_cmd = spec.get("run")
        if run_cmd is None:
            raise ValueError("run.json must define 'run' command")

        merged_env = dict(os.environ)
        merged_env.update(env_vars)

        effective_timeout = (
            timeout_override if timeout_override is not None else self.timeout_seconds
        )

        if isinstance(run_cmd, list):
            resolved_cmd = [str(part).replace("${PYTHON}", sys.executable) for part in run_cmd]
        else:
            resolved_cmd = str(run_cmd).replace("${PYTHON}", sys.executable)

        proc: subprocess.Popen[str] | None = None
        try:
            proc = subprocess.Popen(
                resolved_cmd,
                cwd=fixture_dir,
                env=merged_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            stdout, stderr = proc.communicate(timeout=effective_timeout)
            return subprocess.CompletedProcess(
                args=resolved_cmd,
                returncode=proc.returncode,
                stdout=stdout,
                stderr=stderr,
            )
        except subprocess.TimeoutExpired as exc:
            if proc is not None:
                proc.kill()
                proc.wait(timeout=5.0)
            raise exc
        except Exception as exc:
            if proc is not None:
                proc.kill()
                proc.wait(timeout=5.0)
            raise exc
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5.0)
