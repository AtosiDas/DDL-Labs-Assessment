"""Provider-neutral LLM interface used by the agent (lets tests swap in a scripted fake)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.errors import ServiceUnavailableError


class LLMError(ServiceUnavailableError):
    code = "llm_unavailable"


@dataclass
class ToolCall:
    name: str
    args: dict
    id: str | None = None


@dataclass
class ToolSchema:
    name: str
    description: str
    parameters: dict  # JSON schema (object)


@dataclass
class Turn:
    """One entry of the agent's working conversation.

    role: "user" | "assistant" | "assistant_tool_calls" | "tool_results"
    """

    role: str
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[tuple[ToolCall, dict]] = field(default_factory=list)
    raw: Any = None  # provider-native message (preserves e.g. Gemini thought signatures)


@dataclass
class LLMResponse:
    text: str | None
    tool_calls: list[ToolCall]
    raw: Any = None


class LLMClient(Protocol):
    name: str

    def generate(self, system: str, turns: list[Turn], tools: list[ToolSchema]) -> LLMResponse: ...
