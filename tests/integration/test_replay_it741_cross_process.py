"""IT-7.4.1: headless cross-process run inspection and replay equivalence.

Records a mixed window+MCP sequence in-process, inspects it from a
distinct child Python process via tests/helpers/list_load_run.py
(sys.executable, never pytest), replays into a fresh session, and
asserts structural equivalence via tt.runs.compare.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from taketurn import TakeTurn
from taketurn.sequence.model import EvidencePolicy
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider


def _launch_helper(
    helper_path: Path,
    storage_root: Path,
    run_id: str,
    *,
    timeout: float = 60.0,
) -> subprocess.CompletedProcess[str]:
    """Execute tests/helpers/list_load_run.py in a child process via sys.executable.

    Args:
        helper_path: Path to the list_load_run.py helper script.
        storage_root: Storage root containing the run to inspect.
        run_id: Run identifier to list and load in the child process.
        timeout: Bounded seconds for the child process run.

    Returns:
        Completed child process with captured stdout and stderr text.
    """
    command = [sys.executable, str(helper_path), str(storage_root), run_id]
    env = dict(os.environ)
    repo_root = str(Path.cwd())
    src_dir = str(Path.cwd() / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        src_dir + os.pathsep + repo_root + (os.pathsep + existing if existing else "")
    )
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=env)


def test_it741_cross_process_inspect_and_replay_equivalence(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path / "it741_store"
    tt = TakeTurn(storage_root=storage_root)
    fake_target = FakeTarget(target_key="fake_target_it741")
    spy_provider = SpyInstrumentationProvider(provider_type="mcp", provider_name="fixture")
    handle_1 = tt.open(fake_target)
    tt.instrument.attach_mcp(handle_1.session_id, provider=spy_provider)
    try:
        # Act 1: record and persist.
        builder = handle_1.interact(evidence=EvidencePolicy(retention="always"))
        builder.window.click(at={"x": 25, "y": 75})
        builder.window.type_text("it741 cross process payload")
        builder.instrument.call("echo", {"text": "hello cross process"})
        original_result = handle_1.execute(builder.run())
        assert original_result.status == "completed"
        original_run_id = original_result.run_id
        handle_1.close()

        # Act 2: cross-process inspection via helper script.
        helper_path = Path("tests/helpers/list_load_run.py")
        proc = _launch_helper(helper_path, storage_root, original_run_id, timeout=60.0)
        assert proc.returncode == 0, f"helper failed: rc={proc.returncode} stderr={proc.stderr}"
        payload = json.loads(proc.stdout)
        assert payload["status"] == "ok"
        assert payload["run_id"] == original_run_id
        assert payload["terminal_status"] == "completed"
        assert payload["step_count"] == len(original_result.steps)
        assert any(s["run_id"] == original_run_id for s in payload["summaries"])

        # Act 3: load, replay in fresh session, and compare.
        loaded_pkg = tt.runs.load(original_run_id)
        assert loaded_pkg.run_id == original_run_id
        assert loaded_pkg.package_schema_version == 1
        replay_target = FakeTarget(target_key="fake_target_it741")
        handle_2 = tt.open(replay_target)
        tt.instrument.attach_mcp(handle_2.session_id, provider=spy_provider)
        try:
            replay_result = tt.runs.replay(original_run_id, session_id=handle_2.session_id)
            assert replay_result.status == "completed"
            assert replay_result.source_run_id == original_run_id
            comparison = tt.runs.compare(original_run_id, replay_result.run_id)
            assert comparison.equivalent is True
            assert len(comparison.differences) == 0
        finally:
            handle_2.close()
    finally:
        tt.shutdown(timeout_s=5.0)
