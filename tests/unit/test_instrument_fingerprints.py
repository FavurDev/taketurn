"""Red-phase unit tests for frozen v1 schema fingerprinter (Phase 5 Sprint 1 Task 3).

Covers VC-1.3 key-order invariance, VC-1.4 sensitivity, description/extra
exclusion, TT-133 non-finite and non-object rejection, resource None
mime_type, frozen v1 metadata, and cross-process determinism.
Expected to FAIL (red) until taketurn.instrument.fingerprints exists.
"""

from __future__ import annotations

import hashlib

import pytest

from taketurn.errors import SchemaInvalidError
from taketurn.instrument.fingerprints import fingerprint
from taketurn.instrument.models import ResourceDescriptor, ToolDescriptor


def test_fingerprint_key_order_and_whitespace_invariant() -> None:
    # Arrange
    schema_a = {
        "type": "object",
        "properties": {"a": {"type": "string"}, "b": {"type": "integer"}},
        "required": ["a"],
    }
    schema_b = {
        "required": ["a"],
        "properties": {"b": {"type": "integer"}, "a": {"type": "string"}},
        "type": "object",
    }
    tool_a = ToolDescriptor(name="test_tool", input_schema=schema_a, fingerprint="placeholder")
    tool_b = ToolDescriptor(name="test_tool", input_schema=schema_b, fingerprint="placeholder")
    # Act
    fp_a = fingerprint(tool_a)
    fp_b = fingerprint(tool_b)
    # Assert
    assert fp_a == fp_b
    assert fp_a.startswith("sha256:")
    assert len(fp_a) == 71


def test_fingerprint_property_change_sensitivity() -> None:
    # Arrange
    base_schema = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}
    modified_schema = {
        "type": "object",
        "properties": {"x": {"type": "string"}, "y": {"type": "number"}},
        "required": ["x"],
    }
    tool_base = ToolDescriptor(name="tool", input_schema=base_schema, fingerprint="dummy")
    tool_mod = ToolDescriptor(name="tool", input_schema=modified_schema, fingerprint="dummy")
    # Act
    fp_base = fingerprint(tool_base)
    fp_mod = fingerprint(tool_mod)
    # Assert
    assert fp_base != fp_mod


def test_fingerprint_excludes_description_and_extra() -> None:
    # Arrange
    schema = {"type": "object", "properties": {"cmd": {"type": "string"}}}
    tool_1 = ToolDescriptor(
        name="exec",
        input_schema=schema,
        fingerprint="d",
        description="Original doc",
        extra={"author": "alice"},
    )
    tool_2 = ToolDescriptor(
        name="exec",
        input_schema=schema,
        fingerprint="d",
        description="Updated documentation",
        extra={"author": "bob", "tag": 123},
    )
    # Act
    fp_1 = fingerprint(tool_1)
    fp_2 = fingerprint(tool_2)
    # Assert
    assert fp_1 == fp_2


def test_fingerprint_rejects_non_finite_numbers_with_path() -> None:
    # Arrange
    schema_nan = {"type": "object", "properties": {"threshold": float("nan")}}
    schema_inf = {"type": "object", "properties": {"nested": {"items": [1.0, float("inf")]}}}
    tool_nan = ToolDescriptor(name="nan_tool", input_schema=schema_nan, fingerprint="d")
    tool_inf = ToolDescriptor(name="inf_tool", input_schema=schema_inf, fingerprint="d")
    # Act & Assert
    with pytest.raises(SchemaInvalidError) as exc_nan:
        fingerprint(tool_nan)
    assert exc_nan.value.code == "TT-133"
    assert exc_nan.value.subject_name == "nan_tool"
    assert exc_nan.value.json_path == "inputSchema.properties.threshold"
    with pytest.raises(SchemaInvalidError) as exc_inf:
        fingerprint(tool_inf)
    assert exc_inf.value.code == "TT-133"
    assert exc_inf.value.subject_name == "inf_tool"
    assert exc_inf.value.json_path == "inputSchema.properties.nested.items[1]"


def test_fingerprint_rejects_non_object_input_schema() -> None:
    # Arrange
    tool = ToolDescriptor(
        name="invalid_tool", input_schema="not_an_object", fingerprint="placeholder"
    )  # type: ignore[arg-type]
    # Act & Assert
    with pytest.raises(SchemaInvalidError) as exc:
        fingerprint(tool)
    assert exc.value.code == "TT-133"
    assert exc.value.subject_name == "invalid_tool"
    assert exc.value.json_path == "inputSchema"


def test_resource_fingerprint_with_none_mime_type() -> None:
    # Arrange
    res_none = ResourceDescriptor(uri="file:///test", name="res", mime_type=None, fingerprint="d")
    res_typed = ResourceDescriptor(
        uri="file:///test", name="res", mime_type="text/plain", fingerprint="d"
    )
    # Act
    fp_none = fingerprint(res_none)
    fp_typed = fingerprint(res_typed)
    # Assert
    assert fp_none != fp_typed
    assert fp_none.startswith("sha256:")


def test_fingerprint_version_constant_and_module_docstring() -> None:
    # Arrange
    import taketurn.instrument.fingerprints as fingerprints

    # Act
    v = fingerprints.fingerprint_version
    doc = fingerprints.__doc__
    # Assert
    assert v == 1
    assert doc is not None
    assert "ADR-507" in doc
    assert "v1" in doc


def test_cross_process_determinism() -> None:
    # Arrange
    tool = ToolDescriptor(
        name="calc",
        input_schema={"type": "object", "properties": {"op": {"type": "string"}}},
        fingerprint="placeholder",
    )
    canonical = (
        '{"inputSchema":{"properties":{"op":{"type":"string"}},"type":"object"},"name":"calc"}'
    )
    expected = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    # Act
    fp = fingerprint(tool)
    # Assert
    assert fp == expected
