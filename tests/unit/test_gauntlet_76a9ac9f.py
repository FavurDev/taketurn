"""Red-phase gauntlet 76a9ac9f remediation suite (AC-1..AC-8).

Headless, deterministic, no GUI, no network, no nested pytest.
"""

from __future__ import annotations

import ast
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from taketurn.errors import (
    CapabilityUnavailableError,
    SchemaVersionError,
    SessionClosedError,
    SessionNotFoundError,
    SessionTargetError,
    TakeTurnError,
    TargetOperationError,
)
from taketurn.models import SessionId, SessionRecord, SessionStatus, SessionSummary
from taketurn.session import SessionRegistry

REPO_ROOT = Path(__file__).resolve().parents[2]

# --- Suite 1: AC-2 error contracts ---


def test_taketurn_error_instance_code_and_envelope():
    # Arrange
    err = TakeTurnError("Base failure message")
    # Act
    code = err.code
    env = err.envelope()
    # Assert
    assert code == "TT-001"
    assert env == {"code": "TT-001", "message": "Base failure message"}


def test_subclass_code_and_envelope_preservation():
    # Arrange
    cases = [
        (SessionNotFoundError("ses_123"), "TT-080", "ses_123"),
        (SessionClosedError("ses_123", "CLOSED"), "TT-081", "CLOSED"),
        (SessionTargetError("target_key missing"), "TT-082", "target_key"),
        (TargetOperationError("click", "target_1", "refused"), "TT-083", "TT-083"),
        (
            CapabilityUnavailableError("d3d", "win32", "gdi", "capture", "REFUSED", "no d3d"),
            "TT-090",
            "TT-090",
        ),
    ]
    # Act + Assert
    for inst, code, needle in cases:
        assert inst.code == code
        env = inst.envelope()
        assert env["code"] == code
        assert needle in env["message"]


def test_error_envelope_branching_without_text_parsing():
    # Arrange
    registry = SessionRegistry()
    # Act
    try:
        registry.get(SessionId("ses_missing_xyz"))
        branched = "no-raise"
    except TakeTurnError as err:
        env = err.envelope()
        if env["code"] == "TT-080":
            branched = "not-found"
        else:
            branched = "other"
    # Assert
    assert branched == "not-found"


# --- Suite 2: AC-1 versioning ---


def test_session_registry_api_version_constant_and_property():
    # Arrange
    registry = SessionRegistry()
    # Act
    const = SessionRegistry.API_VERSION
    prop = registry.api_version
    # Assert
    assert const == "1.0.0"
    assert prop == "1.0.0"


def test_session_record_and_summary_carry_api_version():
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    registry = SessionRegistry()
    # Act
    sid = registry.create(FakeTarget())
    record = registry.get(sid)
    summary = registry.list_active()[0]
    # Assert
    assert record.api_version == "1.0.0"
    assert summary.api_version == "1.0.0"


def test_session_create_rejects_incompatible_api_version():
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    registry = SessionRegistry()
    # Act + Assert
    sid = registry.create(FakeTarget(), api_version="1.2.0")
    assert isinstance(sid, str)
    with pytest.raises(SchemaVersionError):
        registry.create(FakeTarget(), api_version="2.0.0")


def test_session_record_serialization_round_trip_with_version():
    # Arrange
    record = SessionRecord(
        session_id=SessionId("ses_abc"),
        status=SessionStatus.ACTIVE,
        origin="created",
        target_key="k",
        created_at=datetime.now(UTC),
        api_version="1.0.0",
    )
    # Act
    data = record.to_dict()
    restored = SessionRecord.from_dict(data)
    raw = dict(data)
    del raw["api_version"]
    defaulted = SessionRecord.from_dict(raw)
    # Assert
    assert data["api_version"] == "1.0.0"
    assert restored.api_version == "1.0.0"
    assert defaulted.api_version == "1.0.0"


# --- Suite 3: AC-3 actions ---


def test_session_action_instantiation_and_validation():
    # Arrange
    from taketurn.models import SessionAction

    # Act
    action = SessionAction(verb="click", payload={"x": 10, "y": 20})
    data = action.to_dict()
    # Assert
    assert action.verb == "click"
    assert data["verb"] == "click"
    assert data["payload"] == {"x": 10, "y": 20}
    with pytest.raises(ValueError):
        SessionAction(verb="", payload={})
    with pytest.raises(ValueError):
        SessionAction(verb=123, payload={})


def test_session_registry_dispatch_executes_target():
    # Arrange
    from taketurn.models import SessionAction
    from tests.fixtures.fake_target import FakeTarget

    target = FakeTarget()
    registry = SessionRegistry()
    sid = registry.create(target)
    # Act
    res = registry.dispatch(sid, SessionAction("test_op", {"k": "v"}))
    # Assert
    assert res["status"] == "ok"
    assert ("test_op", {"k": "v"}) in target.call_log


def test_session_handle_dispatch_and_methods(tmp_path):
    # Arrange
    from taketurn import TakeTurn
    from taketurn.models import SessionAction
    from tests.fixtures.fake_target import FakeTarget

    tt = TakeTurn(storage_root=tmp_path)
    try:
        handle = tt.open(FakeTarget())
        # Act
        res = handle.dispatch(SessionAction("sample", {"count": 1}))
        handle.record_instrumentation({"step": "init"})
        rec = handle.get_record()
        summ = handle.get_summary()
        # Assert
        assert res["op"] == "sample"
        assert rec.extra["instrumentation"]["step"] == "init"
        assert summ.session_id == handle.session_id
    finally:
        tt.shutdown()


def test_session_registry_execute_backward_compatibility():
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    registry = SessionRegistry()
    sid = registry.create(FakeTarget())
    # Act
    res = registry.execute(sid, "legacy_op", {"data": 42})
    # Assert
    assert res["status"] == "ok"
    assert res["op"] == "legacy_op"


# --- Suite 4: AC-4 consistency ---


def test_record_instrumentation_mapping_and_legacy_dual_arg():
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    registry = SessionRegistry()
    sid = registry.create(FakeTarget())
    # Act
    registry.record_instrumentation(sid, {"env": "prod", "run": 1})
    registry.record_instrumentation(sid, "trace_id", "abc-123")
    # Assert
    inst = registry.get(sid).extra["instrumentation"]
    assert inst == {"env": "prod", "run": 1, "trace_id": "abc-123"}


def test_session_registry_symmetrical_read_envelopes():
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    registry = SessionRegistry()
    sid_a = registry.create(FakeTarget("t1"))
    sid_b = registry.create(FakeTarget("t2"))
    # Act
    summaries = registry.list_active()
    records = registry.list_records()
    summary = registry.get_summary(sid_a)
    record = registry.get(sid_a)
    # Assert
    assert len(summaries) == 2
    assert all(isinstance(s, SessionSummary) for s in summaries)
    assert len(records) == 2
    assert all(isinstance(r, SessionRecord) for r in records)
    assert summary.session_id == record.session_id
    assert sid_b is not None


# --- Suite 5: AC-5 workflow 6 ---


def test_workflow_6_uses_only_public_imports():
    # Arrange
    path = REPO_ROOT / "examples" / "workflow_6_sequence.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    # Act
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
        elif isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name)
    text = path.read_text(encoding="utf-8")
    # Assert
    assert not any(m == "taketurn.artifacts" or m.startswith("taketurn.sequence") for m in mods)
    assert "SequenceExampleTarget" not in text
    assert "Expected output" in text


# --- Suite 6: docs + packaging AC-6/7/8 ---


def test_instrumentation_doc_has_no_private_attributes():
    # Arrange
    text = (REPO_ROOT / "docs" / "instrumentation.md").read_text(encoding="utf-8")
    # Act
    privates = re.findall(r"\._[a-zA-Z_]+", text)
    tickets = re.findall(r"(ADR-|TD-)", text)
    # Assert
    # start_ttic_listener is the public tt.instrument facade API documented on
    # purpose; strip it before asserting no private _ttic_listener reference.
    assert "_ttic_listener" not in text.replace("start_ttic_listener", "")
    assert not tickets, f"internal tickets referenced: {tickets[:3]}"
    assert "ttic_endpoint" in text
    assert "await_ttic" in text
    assert not [p for p in privates if "ttic_listener" in p]


def test_core_namespace_docs_exist_and_linked():
    # Arrange
    index = (REPO_ROOT / "docs" / "index.md").read_text(encoding="utf-8")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    pages = [
        "docs/window.md",
        "docs/observe.md",
        "docs/instrument.md",
        "docs/sequence.md",
        "docs/sessions.md",
    ]
    # Act + Assert
    for page in pages:
        p = REPO_ROOT / page
        assert p.is_file(), f"missing {page}"
        assert len(p.read_text(encoding="utf-8").strip()) > 200, f"stub {page}"
        assert page in index or page.split("/")[-1] in index, f"{page} not linked in index"
    # Updated for 1.0.0 PyPI-page README rewrite (commit ea37cb3): README links docs/index.md by absolute https URL.
    assert "https://github.com/FavurDev/taketurn/blob/main/docs/index.md" in readme, (
        "docs/index.md absolute URL not linked in README"
    )


def test_pyproject_documentation_url():
    # Arrange
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_bytes().decode("utf-8"))
    # Act
    urls = data.get("project", {}).get("urls", {})
    # Assert
    assert "Documentation" in urls
    assert "docs/index.md" in urls["Documentation"]
