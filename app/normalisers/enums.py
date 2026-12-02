from __future__ import annotations

import re

_STATE_MAP = {
    "nsw": "NSW",
    "new south wales": "NSW",
    "vic": "VIC",
    "victoria": "VIC",
    "qld": "QLD",
    "queensland": "QLD",
    "wa": "WA",
    "western australia": "WA",
    "sa": "SA",
    "south australia": "SA",
    "tas": "TAS",
    "tasmania": "TAS",
    "nt": "NT",
    "northern territory": "NT",
    "act": "ACT",
    "australian capital territory": "ACT",
}


def normalise_state_or_territory(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = re.sub(r"\s+", " ", str(raw)).strip().lower()
    if text in _STATE_MAP:
        return _STATE_MAP[text]
    for key, value in _STATE_MAP.items():
        # Short codes must be whole words so "service" is not VIC.
        if len(key) <= 3:
            if re.search(rf"\b{re.escape(key)}\b", text):
                return value
        elif key in text:
            return value
    return None
