"""Google Gemini client (google-genai SDK) with manual function calling.

Automatic function calling is disabled: the model only *proposes* tool calls; our agent
validates and executes them, so the model can never run anything we did not define.
"""
from __future__ import annotations

import logging
import time

from app.config import get_settings
from app.llm.base import LLMError, LLMResponse, ToolCall, ToolSchema, Turn

log = logging.getLogger(__name__)
RETRYABLE_CODES = {429, 500, 502, 503, 504}


class GeminiClient:
    def __init__(self, api_key: str | None = None, model: str | None = None, timeout_s: int | None = None):
        s = get_settings()
        self.api_key = api_key if api_key is not None else s.gemini_api_key
        self.model = model or s.gemini_model
        self.timeout_s = timeout_s or s.llm_timeout_seconds
        self.name = f"gemini:{self.model}"
        self._client = None

    def _get_client(self):
        if not self.api_key or self.api_key.startswith("your-"):
            raise LLMError("GEMINI_API_KEY is not configured. Add it to the .env file and restart the backend.")
        if self._client is None:
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=self.api_key, http_options=types.HttpOptions(timeout=self.timeout_s * 1000)
            )
        return self._client

    # ------------------------------------------------------------ conversion
    @staticmethod
    def _to_contents(turns: list[Turn]):
        from google.genai import types

        contents = []
        for t in turns:
            if t.role == "user":
                contents.append(types.Content(role="user", parts=[types.Part.from_text(text=t.text or "")]))
            elif t.role == "assistant":
                contents.append(types.Content(role="model", parts=[types.Part.from_text(text=t.text or "")]))
            elif t.role == "assistant_tool_calls":
                if t.raw is not None:  # exact model message incl. thought signatures
                    contents.append(t.raw)
                else:
                    contents.append(types.Content(role="model", parts=[
                        types.Part.from_function_call(name=c.name, args=c.args) for c in t.tool_calls]))
            elif t.role == "tool_results":
                contents.append(types.Content(role="user", parts=[
                    types.Part.from_function_response(name=call.name, response={"result": result})
                    for call, result in t.tool_results
                ]))
        return contents

    @staticmethod
    def _to_tools(tools: list[ToolSchema]):
        from google.genai import types

        if not tools:
            return None
        return [types.Tool(function_declarations=[
            types.FunctionDeclaration(
                name=t.name, description=t.description,
                # tools without arguments are declared without a parameters schema
                parameters_json_schema=t.parameters if t.parameters.get("properties") else None,
            )
            for t in tools
        ])]

    # ------------------------------------------------------------ call
    def generate(self, system: str, turns: list[Turn], tools: list[ToolSchema]) -> LLMResponse:
        from google.genai import errors, types

        client = self._get_client()
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=self._to_tools(tools),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.1,
        )
        contents = self._to_contents(turns)
        last_exc: Exception | None = None
        for attempt in range(2):  # one retry for rate limits / transient server errors
            try:
                resp = client.models.generate_content(model=self.model, contents=contents, config=config)
                return self._parse(resp)
            except errors.APIError as exc:
                last_exc = exc
                code = getattr(exc, "code", None)
                log.warning("Gemini API error (attempt %d): %s %s", attempt + 1, code, exc)
                if code in RETRYABLE_CODES and attempt == 0:
                    time.sleep(1.5)
                    continue
                if code in (401, 403):
                    raise LLMError("The Gemini API key was rejected. Check GEMINI_API_KEY.") from exc
                if code == 429:
                    raise LLMError("The Gemini rate limit or quota was exceeded. Please try again shortly.") from exc
                raise LLMError(f"The language model returned an error ({code}).") from exc
            except LLMError:
                raise
            except Exception as exc:  # timeouts, network errors, malformed responses
                last_exc = exc
                log.warning("Gemini call failed (attempt %d): %r", attempt + 1, exc)
                if attempt == 0:
                    time.sleep(1.0)
                    continue
        raise LLMError(f"The language model is unavailable right now ({last_exc.__class__.__name__}).") from last_exc

    @staticmethod
    def _parse(resp) -> LLMResponse:
        if not resp.candidates or resp.candidates[0].content is None:
            reason = getattr(getattr(resp, "prompt_feedback", None), "block_reason", None)
            raise LLMError(f"The language model returned no answer{f' (blocked: {reason})' if reason else ''}.")
        content = resp.candidates[0].content
        calls, texts = [], []
        for part in content.parts or []:
            if getattr(part, "function_call", None):
                fc = part.function_call
                calls.append(ToolCall(name=fc.name, args=dict(fc.args or {}), id=getattr(fc, "id", None)))
            elif getattr(part, "text", None) and not getattr(part, "thought", False):
                texts.append(part.text)
        return LLMResponse(text="".join(texts).strip() or None, tool_calls=calls, raw=content)
