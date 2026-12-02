"""Local CPU hashing embedder for few-shot RAG (no cloud, no heavy model download)."""

from __future__ import annotations

import hashlib
import math
import re

from app.core.config import settings
from app.llm.scrub import normalize_for_embedding

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}", re.I)


def embed_text(text: str, *, dim: int | None = None) -> list[float]:
    """
    Deterministic bag-of-tokens hashing embedder.

    Text is scrubbed/normalised first so retrieval matches document *structure*
    (labels, type words) rather than specific IDs/emails — reducing copy-risk
    from similar RAG neighbours. Swappable later for sentence-transformers.
    """
    size = dim or settings.LLM_RAG_EMBED_DIM
    size = max(32, int(size))
    vec = [0.0] * size
    normalised = normalize_for_embedding(text)
    tokens = _TOKEN_RE.findall(normalised.lower()) if normalised else []
    if not tokens:
        # Fall back to raw tokens if scrub emptied everything.
        tokens = _TOKEN_RE.findall((text or "").lower())
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % size
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    if n == 0:
        return 0.0
    return sum(a[i] * b[i] for i in range(n))
