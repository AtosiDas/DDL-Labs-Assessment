"""Deterministic fake LLM for tests and offline demos of the agent loop.

Give it a list of steps; each step is either an LLMResponse, an Exception to raise,
or a callable(turns) -> LLMResponse that can look at earlier tool results.
"""
from __future__ import annotations

from collections.abc import Callable

from app.llm.base import LLMResponse, ToolCall, ToolSchema, Turn

Step = LLMResponse | Exception | Callable[[list[Turn]], LLMResponse]


class ScriptedLLM:
    name = "scripted"

    def __init__(self, steps: list[Step]):
        self.steps = list(steps)
        self.calls: list[dict] = []  # what the agent sent, for assertions

    def generate(self, system: str, turns: list[Turn], tools: list[ToolSchema]) -> LLMResponse:
        self.calls.append({"system": system, "turns": list(turns), "tools": [t.name for t in tools]})
        if not self.steps:
            return LLMResponse(text="(scripted LLM: no more steps)", tool_calls=[])
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step(turns)
        return step


def call(name: str, **args) -> LLMResponse:
    """Shorthand: a response that requests one tool call."""
    return LLMResponse(text=None, tool_calls=[ToolCall(name=name, args=args)])


def calls(*pairs: tuple[str, dict]) -> LLMResponse:
    """Shorthand: several tool calls in one step (parallel calls)."""
    return LLMResponse(text=None, tool_calls=[ToolCall(name=n, args=a) for n, a in pairs])


def say(text: str) -> LLMResponse:
    return LLMResponse(text=text, tool_calls=[])
