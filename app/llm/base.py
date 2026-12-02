"""Provider protocol for local structured generation."""

from __future__ import annotations

from typing import Any, Protocol


class LLMProvider(Protocol):
    def generate_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        """Return a JSON-compatible dict matching ``schema`` semantics."""
        ...
