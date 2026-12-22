"""Red-phase TDD suite for the deterministic regression source emitter (Phase 8 Sprint 1 Task 3).

Expected red state: ``taketurn.regression.emitter`` does not exist yet, so
collection fails with ImportError.
"""

from __future__ import annotations

import ast
from typing import Any

import pytest

from taketurn.errors import UnsupportedOperationError
from taketurn.regression.emitter import (
    GENERATOR_VERSION,
    EmittableStep,
    FactoryTarget,
    GenerationSpec,
    InstrumentTarget,
    ProvenanceEntry,
    WindowTarget,
    _lit,
    emit_module,
)


class _StepStatusExpectation:
    """Duck-typed step status expectation (ADR-802 structural contract)."""

    def __init__(self, step: int, status: str) -> None:
        self.step = step
        self.status = status

    def describe(self) -> str:
        return f"Step {self.step} status is {self.status}"


class _StructuredFieldExpectation:
    """Duck-typed structured field expectation (ADR-802 structural contract)."""

    def __init__(self, step: int, pointer: str, equals: Any = None, contains: Any = None) -> None:
        self.step = step
        self.pointer = pointer
        self.equals = equals
        self.contains = contains

    def describe(self) -> str:
        return f"Step {self.step} field {self.pointer}"


class _ObservationExpectation:
    """Duck-typed observation expectation (ADR-802 structural contract)."""

    def __init__(
        self, step: int, present: bool, width: int | None = None, height: int | None = None
    ) -> None:
        self.step = step
        self.present = present
        self.width = width
        self.height = height

    def describe(self) -> str:
        return f"Step {self.step} observation"


def sample_spec(session_mode: str = "create") -> GenerationSpec:
    """Build a representative GenerationSpec covering window/observe/instrument/wait."""
    steps = (
        EmittableStep(
            position=1,
            family="window",
            verb="click",
            binding_ref="app_window",
            args=(("at", {"x": 100, "y": 200}), ("button", "left")),
            before_ms=50,
            after_ms=100,
            timeout_ms=None,
            origin="direct",
        ),
        EmittableStep(
            position=2,
            family="window",
            verb="type_text",
            binding_ref="app_window",
            args=(("text", "hello world"),),
            before_ms=0,
            after_ms=30,
            timeout_ms=None,
            origin="direct",
        ),
        EmittableStep(
            position=3,
            family="instrument",
            verb="call",
            binding_ref="mcp_server",
            args=(("arguments", {"city": "Seattle"}), ("name", "get_weather")),
            before_ms=10,
            after_ms=40,
            timeout_ms=3000,
            origin="direct",
        ),
        EmittableStep(
            position=4,
            family="timing",
            verb="wait",
            binding_ref=None,
            args=(("duration_ms", 500),),
            before_ms=0,
            after_ms=0,
            timeout_ms=None,
            origin="direct",
        ),
        EmittableStep(
            position=5,
            family="observe",
            verb="screenshot",
            binding_ref="app_window",
            args=(("label", "main"),),
            before_ms=5,
            after_ms=15,
            timeout_ms=None,
            origin="direct",
        ),
    )
    provenance = (
        ProvenanceEntry(
            binding_ref="mcp_server",
            kind="instrument",
            tool_fingerprint="fp_tools_123",
            resource_fingerprint=None,
            window_client_size=None,
        ),
        ProvenanceEntry(
            binding_ref="app_window",
            kind="window",
            tool_fingerprint=None,
            resource_fingerprint=None,
            window_client_size=(800, 600),
        ),
    )
    targets: tuple[Any, ...] = (
        WindowTarget(binding_ref="app_window", title="Demo"),
        InstrumentTarget(binding_ref="mcp_server", connection_name="loopback"),
    )
    expectations: tuple[Any, ...] = (
        _StepStatusExpectation(step=1, status="succeeded"),
        _StructuredFieldExpectation(step=3, pointer="/data/id", equals=42),
        _ObservationExpectation(step=5, present=True, width=800, height=600),
    )
    mode: Any = session_mode
    return GenerationSpec(
        run_id="run_abcdef123456",
        interaction_id="ix_9876543210",
        package_schema_version="1",
        provenance=provenance,
        steps=steps,
        expectations=expectations,
        targets=targets,
        session_mode=mode,
        test_name="test_regression_run_abcdef123456",
    )


def ast_scan_imports(tree: ast.AST) -> set[str]:
    """Return top-level module names imported in the AST."""
    # Arrange
    names: set[str] = set()
    # Act
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                names.add(node.module.split(".")[0])
    # Assert via return
    return names


def ast_scan_calls(tree: ast.AST) -> list[ast.Call]:
    """Return all Call nodes in the AST."""
    # Arrange
    calls: list[ast.Call] = []
    # Act
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            calls.append(node)
    # Assert via return
    return calls


def ast_scan_attributes(tree: ast.AST) -> list[str]:
    """Return all attribute access names in the AST."""
    # Arrange
    attrs: list[str] = []
    # Act
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            attrs.append(node.attr)
    # Assert via return
    return attrs


def test_byte_identical_determinism() -> None:
    """TEST 1 (AC-1): two emissions of one spec are byte-identical, LF-only."""
    # Arrange
    spec_1 = sample_spec(session_mode="create")
    spec_2 = sample_spec(session_mode="create")
    # Act
    source_1 = emit_module(spec_1)
    source_2 = emit_module(spec_2)
    # Assert
    assert source_1 == source_2
    assert source_1.encode("utf-8") == source_2.encode("utf-8")
    assert "\r\n" not in source_1
    assert source_1.endswith("\n")


def test_emitted_module_compiles_and_ast_invariants() -> None:
    """TEST 2 (AC-2): emitted module compiles; AST invariants hold."""
    # Arrange
    spec = sample_spec()
    source = emit_module(spec)
    # Act
    compiled_code = compile(source, "<regression_test>", "exec")
    tree = ast.parse(source)
    # Assert
    assert compiled_code is not None
    allowed = {"__future__", "os", "tempfile", "taketurn", "pytest", "sys", "pathlib", "typing"}
    imported = ast_scan_imports(tree)
    assert imported <= allowed, f"Unexpected imports: {imported - allowed}"
    for attr in ast_scan_attributes(tree):
        if attr.startswith("_"):
            assert attr.startswith("__") and attr.endswith(
                "__"
            ), f"Private attribute access: {attr}"
    text = ast.dump(tree)
    assert "sleep" not in text or "time" not in imported
    assert "subprocess" not in imported
    assert "terminate" not in source
    assert "os.kill" not in source


def test_step_recorder_calls_with_verbatim_timing() -> None:
    """TEST 3 (AC-3): recorder calls carry recorded timing verbatim."""
    # Arrange
    spec = sample_spec(session_mode="create")
    # Act
    source = emit_module(spec)
    # Assert
    assert (
        "ix.window.click(at={'x': 100, 'y': 200}, button='left', before_ms=50, after_ms=100)"
        in source
    )
    assert "ix.window.type_text('hello world', before_ms=0, after_ms=30)" in source
    assert "ix.instrument.call(name='get_weather'" in source
    assert "timeout_ms=3000" in source
    assert "before_ms=10" in source
    assert "after_ms=40" in source
    assert "ix.wait(duration_ms=500, before_ms=0, after_ms=0)" in source
    assert "ix.observe.screenshot(label='main', before_ms=5, after_ms=15)" in source


def test_hold_origin_triples_expansion() -> None:
    """TEST 4 (AC-3): hold-origin triples emitted as explicit down/wait/up calls."""
    # Arrange
    steps = (
        EmittableStep(
            position=1,
            family="window",
            verb="key_down",
            binding_ref="app_window",
            args=(("key", "Shift"),),
            before_ms=0,
            after_ms=0,
            timeout_ms=None,
            origin="hold",
        ),
        EmittableStep(
            position=2,
            family="timing",
            verb="wait",
            binding_ref=None,
            args=(("duration_ms", 250),),
            before_ms=0,
            after_ms=0,
            timeout_ms=None,
            origin="hold",
        ),
        EmittableStep(
            position=3,
            family="window",
            verb="key_up",
            binding_ref="app_window",
            args=(("key", "Shift"),),
            before_ms=0,
            after_ms=0,
            timeout_ms=None,
            origin="hold",
        ),
        EmittableStep(
            position=4,
            family="window",
            verb="pointer_down",
            binding_ref="app_window",
            args=(("at", {"x": 10, "y": 20}), ("button", "left")),
            before_ms=0,
            after_ms=0,
            timeout_ms=None,
            origin="hold",
        ),
        EmittableStep(
            position=5,
            family="timing",
            verb="wait",
            binding_ref=None,
            args=(("duration_ms", 100),),
            before_ms=0,
            after_ms=0,
            timeout_ms=None,
            origin="hold",
        ),
        EmittableStep(
            position=6,
            family="window",
            verb="pointer_up",
            binding_ref="app_window",
            args=(("at", {"x": 10, "y": 20}), ("button", "left")),
            before_ms=0,
            after_ms=0,
            timeout_ms=None,
            origin="hold",
        ),
    )
    base = sample_spec()
    spec = GenerationSpec(
        run_id=base.run_id,
        interaction_id=base.interaction_id,
        package_schema_version=base.package_schema_version,
        provenance=base.provenance,
        steps=steps,
        expectations=(),
        targets=base.targets,
        session_mode="create",
        test_name=base.test_name,
    )
    # Act
    source = emit_module(spec)
    # Assert
    assert "hold_key" not in source
    assert "hold_button" not in source
    assert "ix.window.key_down('Shift'" in source
    assert "ix.wait(duration_ms=250" in source
    assert "ix.window.key_up('Shift'" in source
    assert "ix.window.pointer_down(" in source
    assert "ix.wait(duration_ms=100" in source
    assert "ix.window.pointer_up(" in source


def test_unknown_operation_verb_or_family_raises_tt153() -> None:
    """TEST 5 (AC-4): unknown verb or family raises TT-153 naming position and verb."""
    # Arrange
    base = sample_spec()
    bad_verb = EmittableStep(
        position=4,
        family="window",
        verb="hypothetical_teleport",
        binding_ref=None,
        args=(),
        before_ms=0,
        after_ms=0,
        timeout_ms=None,
        origin="direct",
    )
    bad_family = EmittableStep(
        position=5,
        family="unknown_family",
        verb="click",
        binding_ref=None,
        args=(),
        before_ms=0,
        after_ms=0,
        timeout_ms=None,
        origin="direct",
    )
    # Act & Assert
    with pytest.raises(UnsupportedOperationError) as exc_info:
        emit_module(
            GenerationSpec(
                run_id=base.run_id,
                interaction_id=base.interaction_id,
                package_schema_version=base.package_schema_version,
                provenance=base.provenance,
                steps=(bad_verb,),
                expectations=(),
                targets=base.targets,
                session_mode="create",
                test_name=base.test_name,
            )
        )
    assert exc_info.value.code == "TT-153"
    assert "hypothetical_teleport" in str(exc_info.value)
    assert "4" in str(exc_info.value)
    with pytest.raises(UnsupportedOperationError) as exc_info2:
        emit_module(
            GenerationSpec(
                run_id=base.run_id,
                interaction_id=base.interaction_id,
                package_schema_version=base.package_schema_version,
                provenance=base.provenance,
                steps=(bad_family,),
                expectations=(),
                targets=base.targets,
                session_mode="create",
                test_name=base.test_name,
            )
        )
    assert exc_info2.value.code == "TT-153"


def test_unrepresentable_literal_raises_tt153() -> None:
    """TEST 6 (AC-5): non-representable literal raises TT-153."""
    # Arrange
    set_val = {"a", "b", "c"}
    custom_obj = object()
    # Act & Assert
    with pytest.raises(UnsupportedOperationError) as exc_info:
        _lit(set_val)
    assert exc_info.value.code == "TT-153"
    with pytest.raises(UnsupportedOperationError) as exc_info2:
        _lit(custom_obj)
    assert exc_info2.value.code == "TT-153"


def test_provenance_header_and_comment_ordering() -> None:
    """TEST 7 (AC-6): provenance header lines carry ids and sorted fingerprints."""
    # Arrange
    spec = sample_spec()
    # Act
    source = emit_module(spec)
    lines = source.split("\n")
    # Assert
    assert lines[0] == "# taketurn-regression: version=1"
    assert lines[1] == "# taketurn-regression: source_run_id=run_abcdef123456"
    assert lines[2] == "# taketurn-regression: interaction_id=ix_9876543210"
    assert lines[3] == "# taketurn-regression: package_schema_version=1"
    assert GENERATOR_VERSION == 1
    app_idx = next(i for i, line in enumerate(lines) if "binding=app_window" in line)
    mcp_idx = next(i for i, line in enumerate(lines) if "binding=mcp_server" in line)
    assert app_idx < mcp_idx
    assert "client_size=800x600" in lines[app_idx]
    assert "tool_fp=fp_tools_123" in lines[mcp_idx]
    assert any("DO NOT EDIT BY HAND" in line for line in lines)
    assert "SOURCE_RUN_ID: str = 'run_abcdef123456'" in source


def test_session_lifecycle_create_vs_attach() -> None:
    """TEST 8 (AC-7): create vs attach lifecycle per ADR-807."""
    # Arrange
    create_spec = sample_spec(session_mode="create")
    attach_spec = sample_spec(session_mode="attach")
    # Act
    create_src = emit_module(create_spec)
    attach_src = emit_module(attach_spec)
    # Assert
    assert "session_id = None" in create_src
    assert "result = tt.runs.load(SOURCE_RUN_ID)" in create_src
    assert "tt.sessions.close(session_id)" in create_src
    assert "tt.shutdown()" in create_src
    assert 'os.environ.get("TAKETURN_SESSION_ID")' in attach_src
    assert "tt.sessions.attach(session_id)" in attach_src
    assert "tt.sessions.detach(session_id)" in attach_src
    assert "tt.shutdown()" in attach_src
    assert "tt.sessions.close(session_id)" not in attach_src
    assert "os.kill" not in create_src
    assert "terminate" not in create_src


def test_structural_assertion_lines() -> None:
    """TEST 9 (AC-2/ADR-802): structural assertion lines for all expectation kinds."""
    # Arrange
    expectations: tuple[Any, ...] = (
        _StepStatusExpectation(step=1, status="succeeded"),
        _StructuredFieldExpectation(step=2, pointer="/data/id", equals=42),
        _StructuredFieldExpectation(step=2, pointer="/data/name", contains="Alice"),
        _ObservationExpectation(step=3, present=True, width=1920, height=1080),
    )
    base = sample_spec()
    spec = GenerationSpec(
        run_id=base.run_id,
        interaction_id=base.interaction_id,
        package_schema_version=base.package_schema_version,
        provenance=base.provenance,
        steps=base.steps,
        expectations=expectations,
        targets=base.targets,
        session_mode="create",
        test_name=base.test_name,
    )
    # Act
    source = emit_module(spec)
    # Assert
    assert "assert result.steps[0].status == 'succeeded'" in source
    assert "assert resolve_pointer(result.steps[1].value, '/data/id') == 42" in source
    assert "assert 'Alice' in str(resolve_pointer(result.steps[1].value, '/data/name'))" in source
    assert "assert result.steps[2].observation is not None" in source
    assert "assert result.steps[2].observation.width == 1920" in source
    assert "assert result.steps[2].observation.height == 1080" in source
    _ = FactoryTarget


def test_emitter_emits_attach_mcp_with_connection_kwarg() -> None:
    """TEST 1 (AC-1/AC-3): emitter renders attach_mcp with connection= kwarg."""
    # Arrange
    spec = sample_spec(session_mode="create")
    # Act
    source = emit_module(spec)
    # Assert
    assert "tt.instrument.attach_mcp(session_id, connection='loopback')" in source


def test_emitter_rejects_connection_name_in_emitted_source() -> None:
    """TEST 2 (AC-3): emitted source contains no connection_name= kwarg."""
    # Arrange
    spec = sample_spec(session_mode="create")
    # Act
    source = emit_module(spec)
    # Assert
    assert "connection_name=" not in source


def test_emitted_check_expectations_executes_against_real_step_result() -> None:
    """Regression (F-P5-02): emitted check_expectations reads StepResult.value."""
    # Arrange
    from types import SimpleNamespace

    from taketurn.sequence.results import StepResult

    expectations: tuple[Any, ...] = (
        _StructuredFieldExpectation(step=1, pointer="/data/id", equals=42),
        _StructuredFieldExpectation(step=1, pointer="/data/name", contains="Alice"),
    )
    base = sample_spec()
    spec = GenerationSpec(
        run_id=base.run_id,
        interaction_id=base.interaction_id,
        package_schema_version=base.package_schema_version,
        provenance=base.provenance,
        steps=base.steps,
        expectations=expectations,
        targets=base.targets,
        session_mode="create",
        test_name=base.test_name,
    )
    source = emit_module(spec)
    namespace: dict[str, Any] = {}
    exec(compile(source, "<emitted>", "exec"), namespace)
    step = StepResult(
        operation_id="op_1",
        index=0,
        family="instrument",
        verb="call_tool",
        status="ok",
        value={"data": {"id": 42, "name": "Alice"}},
    )
    fake_result = SimpleNamespace(steps=(step,))

    # Act & Assert (must not raise AttributeError for .result)
    namespace["check_expectations"](fake_result)
