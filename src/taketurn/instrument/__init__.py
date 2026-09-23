"""Provider-neutral normalized instrumentation surface (Phase 5 Sprint 1 Task 2)."""

# CHANGELOG:
# - Phase 5 Sprint 1 Task 2: Created instrument package surface re-exporting
#   normalized models, provider protocol, and service shell.

from __future__ import annotations

from taketurn.instrument.models import (
    ContentBlock,
    HttpEndpoint,
    JsonObject,
    JsonValue,
    McpEndpoint,
    McpEndpointAlias,
    McpEndpointUnion,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    StdioEndpoint,
    ToolDescriptor,
    ToolResult,
)
from taketurn.instrument.providers.base import InstrumentProvider
from taketurn.instrument.service import (
    InstrumentBinding,
    InstrumentBindingRegistry,
    InstrumentService,
)

__all__ = [
    "JsonValue",
    "JsonObject",
    "ToolDescriptor",
    "ResourceDescriptor",
    "ContentBlock",
    "ToolResult",
    "ResourceContent",
    "ProviderHandshake",
    "InstrumentProvider",
    "HttpEndpoint",
    "StdioEndpoint",
    "McpEndpoint",
    "McpEndpointUnion",
    "McpEndpointAlias",
    "InstrumentBinding",
    "InstrumentBindingRegistry",
    "InstrumentService",
]
