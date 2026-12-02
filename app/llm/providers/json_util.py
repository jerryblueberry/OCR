"""Shared JSON parsing for LLM providers."""

from __future__ import annotations

import json
import re
from typing import Any

from app.llm.providers.errors import LLMProviderError


def parse_json_object(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise LLMProviderError("LLM response was not JSON")
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise LLMProviderError("LLM JSON parse failed") from exc
    if not isinstance(parsed, dict):
        raise LLMProviderError("LLM JSON root must be an object")
    return parsed
