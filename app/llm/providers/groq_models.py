"""Groq model defaults and fallbacks (IDs change on Groq's free tier)."""

from __future__ import annotations

# Prefer small/fast JSON-capable chat models available on current Groq accounts.
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"

# Tried in order when the configured model returns model_not_found.
GROQ_MODEL_FALLBACKS: tuple[str, ...] = (
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
)
