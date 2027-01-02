"""Local chat console for the personal research agent.

See ``docs/03-CHAT-AGENT.md`` for the use case, wire protocol and delivery checklist.
"""
from .engine import (
    ChatEngine,
    ChatInputError,
    SessionStore,
    validate_attachment,
    validate_message,
    sse_encode,
    TOOL_LABELS,
    friendly_tool_name,
)

__all__ = [
    "ChatEngine",
    "ChatInputError",
    "SessionStore",
    "validate_attachment",
    "validate_message",
    "sse_encode",
    "TOOL_LABELS",
    "friendly_tool_name",
]
