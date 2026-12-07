"""Convert Pydantic argument models into the simple JSON-schema subset LLM tool APIs accept."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

_DROP_KEYS = {"title", "additionalProperties"}


def _clean(node: Any, defs: dict) -> Any:
    if isinstance(node, list):
        return [_clean(n, defs) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        ref = node["$ref"].rsplit("/", 1)[-1]
        merged = {**defs[ref], **{k: v for k, v in node.items() if k != "$ref"}}
        return _clean(merged, defs)
    if "anyOf" in node:  # Optional[X] -> X (optionality is expressed via "required")
        options = [o for o in node["anyOf"] if o.get("type") != "null"]
        rest = {k: v for k, v in node.items() if k != "anyOf"}
        if len(options) == 1:
            return _clean({**options[0], **rest}, defs)
    out = {}
    for k, v in node.items():
        if k in _DROP_KEYS or (k == "default" and v is None):
            continue
        out[k] = _clean(v, defs)
    return out


def model_to_tool_schema(model: type[BaseModel]) -> dict:
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})
    cleaned = _clean(schema, defs)
    cleaned.setdefault("type", "object")
    cleaned.setdefault("properties", {})
    return cleaned
