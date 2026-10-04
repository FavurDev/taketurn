"""Red-phase unit tests for LiveSessionView builder and CompatibilityChecker (Phase 7 Sprint 3 Task 1)."""

from __future__ import annotations

import ast
import dataclasses
import inspect
from pathlib import Path
from typing import Any

import pytest

from taketurn.sequence.compat import (
    CompatibilityChecker,
    LiveSessionView,
    build_live_session_view,
    render_drift,
)


def _pkg_base(**overrides: Any) -> Any:
    """Arrange helper: minimal valid RunPackage via PackageBuilder."""
    from taketurn.models import SessionId
    from taketurn.sequence.model import Interaction, Operation
    from taketurn.sequence.package import BindingSnapshot, PackageBuilder, SubjectFingerprint
    from taketurn.sequence.results import SequenceResult, StepResult, VideoOutcome
    from taketurn.timing import OperationTiming

    op = Operation(
        operation_id="op_0001",
        position=1,
        family="instrument",
        verb="call",
        args={"provider": "mcp:fs", "tool": "calc"},
        timing=OperationTiming(),
    )
    interaction = Interaction(
        interaction_id="int_0123456789ab",
        session_id=SessionId("ses_test123"),
        operations=(op,),
    )
    result = SequenceResult(
        interaction_id="int_0123456789ab",
        run_id="run_0123456789ab",
        session_id=SessionId("ses_test123"),
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001", index=0, family="instrument", verb="call", status="ok"
            ),
        ),
        video=VideoOutcome(status="not_requested"),
    )
    binding = BindingSnapshot(
        label="mcp:fs",
        provider_type="mcp",
        provider_name="fs",
        tools=(SubjectFingerprint(kind="tool", name="calc", fingerprint="sha256:aaaa"),),
        resources=(),
    )
    pkg = PackageBuilder.build(
        interaction, result, "2026-10-03T12:00:00+00:00", bindings=(binding,)
    )
    if overrides:
        pkg = dataclasses.replace(pkg, **overrides)
    return pkg


def _live(**overrides: Any) -> LiveSessionView:
    """Arrange helper: minimal LiveSessionView mirroring the package binding."""
    from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

    binding = BindingSnapshot(
        label="mcp:fs",
        provider_type="mcp",
        provider_name="fs",
        tools=(SubjectFingerprint(kind="tool", name="calc", fingerprint="sha256:aaaa"),),
        resources=(),
    )
    base = LiveSessionView(
        session_id="ses_test", state="active", window_target=None, bindings=(binding,)
    )
    if overrides:
        base = dataclasses.replace(base, **overrides)
    return base


class SpyProvider:
    """Spy provider recording discovery vs effect calls."""

    def __init__(self) -> None:
        self.provider_type = "mcp"
        self.provider_name = "fs"
        self.list_tools_count = 0
        self.list_resources_count = 0
        self.call_tool_count = 0
        self.read_resource_count = 0

    async def list_tools(self, timeout_ms: int = 5000) -> list[Any]:
        self.list_tools_count += 1
        return []

    async def list_resources(self, timeout_ms: int = 5000) -> list[Any]:
        self.list_resources_count += 1
        return []

    async def call_tool(self, *args: Any, **kwargs: Any) -> Any:
        self.call_tool_count += 1
        return None

    async def read_resource(self, *args: Any, **kwargs: Any) -> Any:
        self.read_resource_count += 1
        return None


class TestCheckOrder:
    def test_check_stage1_unsupported_version_refusal(self) -> None:
        # Arrange
        from taketurn.errors import SequenceVersionError

        pkg = _pkg_base(package_schema_version=2)
        live = _live()
        # Act / Assert
        with pytest.raises(SequenceVersionError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert ei.value.found == 2
        assert ei.value.supported == (1,)
        assert "unsupported run package version 2; supported: 1" in str(ei.value)

    def test_check_stage1_version_n_minus_1_refusal(self) -> None:
        # Arrange
        from taketurn.errors import SequenceVersionError

        pkg = _pkg_base(package_schema_version=0)
        live = _live()
        # Act / Assert
        with pytest.raises(SequenceVersionError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert ei.value.found == 0
        assert ei.value.supported == (1,)
        assert "unsupported run package version 0; supported: 1" in str(ei.value)

    def test_check_empty_operations_package_refusal_when_binding_missing(self) -> None:
        # Arrange
        import dataclasses as _dc

        from taketurn.errors import ReplayBindingError

        pkg = _pkg_base(operations=(), bindings=())
        pkg = _dc.replace(
            pkg, replay_config=_dc.replace(pkg.replay_config, required_bindings=("mcp:fs",))
        )
        live = _live(bindings=())
        # Act / Assert
        with pytest.raises(ReplayBindingError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert ei.value.kind == "instrument_binding"
        assert ei.value.name == "mcp:fs"

    def test_check_stage4_schema_drift_multi_position_bindings(self) -> None:
        # Arrange
        from taketurn.errors import InstrumentationSchemaDriftError
        from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

        def _binding(label: str, tool: str, fingerprint: str) -> BindingSnapshot:
            return BindingSnapshot(
                label=label,
                provider_type="mcp",
                provider_name=label.split(":")[1],
                tools=(SubjectFingerprint(kind="tool", name=tool, fingerprint=fingerprint),),
                resources=(),
            )

        b1 = _binding("mcp:auth", "login", "sha256:1111")
        b2 = _binding("mcp:db", "query", "sha256:2222")
        b3 = _binding("mcp:storage", "save", "sha256:3333")
        pkg = _pkg_base(bindings=(b1, b2, b3))
        import dataclasses as _dc

        pkg = _dc.replace(
            pkg,
            replay_config=_dc.replace(
                pkg.replay_config, required_bindings=("mcp:auth", "mcp:db", "mcp:storage")
            ),
        )
        # Act / Assert: drift at first position
        live_first = _live(bindings=(_binding("mcp:auth", "login", "sha256:drift1"), b2, b3))
        with pytest.raises(InstrumentationSchemaDriftError) as e1:
            CompatibilityChecker.check(pkg, live_first)
        assert len(e1.value.drift_items) == 1
        assert e1.value.drift_items[0].subject_name == "login"
        assert e1.value.drift_items[0].actual == "sha256:drift1"
        assert "mcp tool 'login' expected sha256:1111 actual sha256:drift1" in render_drift(
            e1.value.drift_items
        )
        # Act / Assert: drift at middle position
        live_middle = _live(bindings=(b1, _binding("mcp:db", "query", "sha256:drift2"), b3))
        with pytest.raises(InstrumentationSchemaDriftError) as e2:
            CompatibilityChecker.check(pkg, live_middle)
        assert len(e2.value.drift_items) == 1
        assert e2.value.drift_items[0].subject_name == "query"
        assert e2.value.drift_items[0].actual == "sha256:drift2"
        assert "mcp tool 'query' expected sha256:2222 actual sha256:drift2" in render_drift(
            e2.value.drift_items
        )
        # Act / Assert: drift at last position
        live_last = _live(bindings=(b1, b2, _binding("mcp:storage", "save", "sha256:drift3")))
        with pytest.raises(InstrumentationSchemaDriftError) as e3:
            CompatibilityChecker.check(pkg, live_last)
        assert len(e3.value.drift_items) == 1
        assert e3.value.drift_items[0].subject_name == "save"
        assert e3.value.drift_items[0].actual == "sha256:drift3"
        assert "mcp tool 'save' expected sha256:3333 actual sha256:drift3" in render_drift(
            e3.value.drift_items
        )

    def test_check_stage2_missing_window_target_refusal(self) -> None:
        # Arrange
        import dataclasses as _dc

        from taketurn.errors import ReplayBindingError

        pkg = _pkg_base()
        pkg = _dc.replace(
            pkg, replay_config=_dc.replace(pkg.replay_config, requires_window_target=True)
        )
        live = _live(window_target=None)
        # Act / Assert
        with pytest.raises(ReplayBindingError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert ei.value.kind == "window_target"

    def test_check_stage3_missing_provider_binding_refusal(self) -> None:
        # Arrange
        from taketurn.errors import ReplayBindingError

        pkg = _pkg_base()
        live = _live(bindings=())
        # Act / Assert
        with pytest.raises(ReplayBindingError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert ei.value.kind == "instrument_binding"
        assert ei.value.name == "mcp:fs"

    def test_check_stage3_ambiguous_duplicate_bindings_refusal(self) -> None:
        # Arrange
        from taketurn.errors import ReplayBindingError
        from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

        dup = BindingSnapshot(
            label="mcp:fs",
            provider_type="mcp",
            provider_name="fs",
            tools=(SubjectFingerprint(kind="tool", name="calc", fingerprint="sha256:aaaa"),),
        )
        pkg = _pkg_base()
        live = _live(bindings=(dup, dup))
        # Act / Assert
        with pytest.raises(ReplayBindingError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert ei.value.kind == "instrument_binding"
        assert ei.value.name == "mcp:fs (ambiguous)"

    def test_check_stage4_schema_drift_refusal(self) -> None:
        # Arrange
        from taketurn.errors import InstrumentationSchemaDriftError
        from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

        pkg = _pkg_base()
        live_binding = BindingSnapshot(
            label="mcp:fs",
            provider_type="mcp",
            provider_name="fs",
            tools=(SubjectFingerprint(kind="tool", name="calc", fingerprint="sha256:bbbb"),),
        )
        live = _live(bindings=(live_binding,))
        # Act / Assert
        with pytest.raises(InstrumentationSchemaDriftError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert len(ei.value.drift_items) == 1
        item = ei.value.drift_items[0]
        assert item.expected == "sha256:aaaa"
        assert item.actual == "sha256:bbbb"
        text = render_drift(ei.value.drift_items)
        assert text == (
            "TT-142 instrumentation schema drift: mcp tool 'calc' expected sha256:aaaa actual sha256:bbbb\n"
            "hint: the bound instrument's tool/resource schema changed since recording"
            " \u2014 re-bind the expected provider version or re-record the run"
        )

    def test_check_stage4_absent_tool_schema_drift(self) -> None:
        # Arrange
        from taketurn.errors import InstrumentationSchemaDriftError
        from taketurn.sequence.package import BindingSnapshot

        pkg = _pkg_base()
        live = _live(
            bindings=(BindingSnapshot(label="mcp:fs", provider_type="mcp", provider_name="fs"),)
        )
        # Act / Assert
        with pytest.raises(InstrumentationSchemaDriftError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert ei.value.drift_items[0].actual == "<absent>"

    def test_check_order_precedence_short_circuiting(self) -> None:
        # Arrange: all four stages invalid
        import dataclasses as _dc

        from taketurn.errors import ReplayBindingError, SequenceVersionError

        pkg = _pkg_base(package_schema_version=99)
        pkg = _dc.replace(
            pkg, replay_config=_dc.replace(pkg.replay_config, requires_window_target=True)
        )
        live = _live(bindings=())
        # Act / Assert: stage 1 wins
        with pytest.raises(SequenceVersionError):
            CompatibilityChecker.check(pkg, live)
        # Arrange: fix version, stages 2-4 still invalid
        pkg = _dc.replace(pkg, package_schema_version=1)
        # Act / Assert: stage 2 wins
        with pytest.raises(ReplayBindingError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert ei.value.kind == "window_target"


class TestMultiPositionDriftRefusals:
    """TD-GP7-3 AC-3/AC-4/AC-5: drift refusal at first, middle, and last binding positions."""

    def _three_binding_pkg(self) -> Any:
        import dataclasses as _dc

        from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

        def _binding(label: str, tool: str, fingerprint: str) -> BindingSnapshot:
            return BindingSnapshot(
                label=label,
                provider_type="mcp",
                provider_name=label.split(":")[1],
                tools=(SubjectFingerprint(kind="tool", name=tool, fingerprint=fingerprint),),
                resources=(),
            )

        b1 = _binding("mcp:auth", "login", "sha256:1111")
        b2 = _binding("mcp:db", "query", "sha256:2222")
        b3 = _binding("mcp:storage", "save", "sha256:3333")
        pkg = _pkg_base(bindings=(b1, b2, b3))
        pkg = _dc.replace(
            pkg,
            replay_config=_dc.replace(
                pkg.replay_config, required_bindings=("mcp:auth", "mcp:db", "mcp:storage")
            ),
        )
        return pkg

    def _binding(self, label: str, tool: str, fingerprint: str) -> Any:
        from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

        return BindingSnapshot(
            label=label,
            provider_type="mcp",
            provider_name=label.split(":")[1],
            tools=(SubjectFingerprint(kind="tool", name=tool, fingerprint=fingerprint),),
            resources=(),
        )

    def test_check_stage4_schema_drift_first_binding_position(self) -> None:
        # Arrange
        from taketurn.errors import InstrumentationSchemaDriftError

        pkg = self._three_binding_pkg()
        b2 = self._binding("mcp:db", "query", "sha256:2222")
        b3 = self._binding("mcp:storage", "save", "sha256:3333")
        live = _live(bindings=(self._binding("mcp:auth", "login", "sha256:drift1"), b2, b3))
        # Act / Assert
        with pytest.raises(InstrumentationSchemaDriftError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert len(ei.value.drift_items) == 1
        assert ei.value.drift_items[0].provider_type == "mcp"
        assert ei.value.drift_items[0].subject_name == "login"
        assert ei.value.drift_items[0].expected == "sha256:1111"
        assert ei.value.drift_items[0].actual == "sha256:drift1"
        assert "mcp tool 'login' expected sha256:1111 actual sha256:drift1" in render_drift(
            ei.value.drift_items
        )

    def test_check_stage4_schema_drift_middle_binding_position(self) -> None:
        # Arrange
        from taketurn.errors import InstrumentationSchemaDriftError

        pkg = self._three_binding_pkg()
        b1 = self._binding("mcp:auth", "login", "sha256:1111")
        b3 = self._binding("mcp:storage", "save", "sha256:3333")
        live = _live(bindings=(b1, self._binding("mcp:db", "query", "sha256:drift2"), b3))
        # Act / Assert
        with pytest.raises(InstrumentationSchemaDriftError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert len(ei.value.drift_items) == 1
        assert ei.value.drift_items[0].provider_type == "mcp"
        assert ei.value.drift_items[0].subject_name == "query"
        assert ei.value.drift_items[0].expected == "sha256:2222"
        assert ei.value.drift_items[0].actual == "sha256:drift2"
        assert "mcp tool 'query' expected sha256:2222 actual sha256:drift2" in render_drift(
            ei.value.drift_items
        )

    def test_check_stage4_schema_drift_last_binding_position(self) -> None:
        # Arrange
        from taketurn.errors import InstrumentationSchemaDriftError

        pkg = self._three_binding_pkg()
        b1 = self._binding("mcp:auth", "login", "sha256:1111")
        b2 = self._binding("mcp:db", "query", "sha256:2222")
        live = _live(bindings=(b1, b2, self._binding("mcp:storage", "save", "sha256:drift3")))
        # Act / Assert
        with pytest.raises(InstrumentationSchemaDriftError) as ei:
            CompatibilityChecker.check(pkg, live)
        assert len(ei.value.drift_items) == 1
        assert ei.value.drift_items[0].provider_type == "mcp"
        assert ei.value.drift_items[0].subject_name == "save"
        assert ei.value.drift_items[0].expected == "sha256:3333"
        assert ei.value.drift_items[0].actual == "sha256:drift3"
        assert "mcp tool 'save' expected sha256:3333 actual sha256:drift3" in render_drift(
            ei.value.drift_items
        )


class TestDiscoveryPurity:
    @pytest.mark.asyncio
    async def test_live_session_view_discovery_purity(self) -> None:
        # Arrange
        spy = SpyProvider()
        # Act
        view = await build_live_session_view("ses_test", providers=[spy])
        # Assert
        assert view.session_id == "ses_test"
        assert spy.call_tool_count == 0
        assert spy.read_resource_count == 0
        assert spy.list_tools_count == 1
        assert spy.list_resources_count == 1

    def test_window_only_package_no_provider_discovery(self) -> None:
        # Arrange
        import dataclasses as _dc

        from taketurn.sequence.package import WindowTargetSnapshot

        pkg = _pkg_base(operations=(), bindings=())
        pkg = _dc.replace(
            pkg,
            replay_config=_dc.replace(
                pkg.replay_config, required_bindings=(), requires_window_target=True
            ),
        )
        live = _live(
            bindings=(),
            window_target=WindowTargetSnapshot(target_key="win_main"),
        )
        # Act
        result = CompatibilityChecker.check(pkg, live)
        # Assert
        assert result is None

    def test_matching_package_passes_compatibility(self) -> None:
        # Arrange
        pkg = _pkg_base()
        live = _live()
        # Act
        result = CompatibilityChecker.check(pkg, live)
        # Assert
        assert result is None


class TestSignatureAndDeterminism:
    def test_checker_signature_no_bypass_parameters(self) -> None:
        # Arrange
        sig = inspect.signature(CompatibilityChecker.check)
        # Act
        names = list(sig.parameters.keys())
        # Assert
        assert names == ["pkg", "live"]
        for forbidden in ("force", "bypass", "skip_check", "ignore_drift", "relaxed"):
            assert forbidden not in names

    def test_drift_determinism_byte_identical_str(self) -> None:
        # Arrange
        from taketurn.errors import InstrumentationSchemaDriftError
        from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

        pkg = _pkg_base()
        live_binding = BindingSnapshot(
            label="mcp:fs",
            provider_type="mcp",
            provider_name="fs",
            tools=(SubjectFingerprint(kind="tool", name="calc", fingerprint="sha256:bbbb"),),
        )
        live = _live(bindings=(live_binding,))
        # Act
        with pytest.raises(InstrumentationSchemaDriftError) as e1:
            CompatibilityChecker.check(pkg, live)
        with pytest.raises(InstrumentationSchemaDriftError) as e2:
            CompatibilityChecker.check(pkg, live)
        # Assert
        assert str(e1.value) == str(e2.value)
        assert str(e1.value).encode("utf-8") == str(e2.value).encode("utf-8")

    def test_compat_module_scope_guards(self) -> None:
        # Arrange
        path = Path("src/taketurn/sequence/compat.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # Act: collect imports
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        # Assert: observable source behavior — no json import, no mutable globals
        assert "json" not in imported
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets: list[str] = []
                if isinstance(node, ast.Assign):
                    targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
                elif isinstance(node.target, ast.Name):
                    targets = [node.target.id]
                for name in targets:
                    assert name.isupper(), f"mutable module state: {name}"
