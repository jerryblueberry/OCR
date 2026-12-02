"""Shared LLM provider errors."""


class LLMProviderError(RuntimeError):
    """Provider unavailable, timeout, or invalid response."""
