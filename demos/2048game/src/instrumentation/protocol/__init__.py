"""Shared protocol mapping layer (I-12). Stdlib only."""

from src.instrumentation.protocol.inbound import INBOUND_MAX_BYTES, Request, decode_request
from src.instrumentation.protocol.mapping import (
    adapter_error,
    error_object,
    resource_descriptors,
    resource_read_result,
    tool_call_result,
    tool_descriptors,
)

__all__ = [
    "INBOUND_MAX_BYTES",
    "Request",
    "adapter_error",
    "decode_request",
    "error_object",
    "resource_descriptors",
    "resource_read_result",
    "tool_call_result",
    "tool_descriptors",
]
