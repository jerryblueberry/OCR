from __future__ import annotations

import re

# Longer titles first so Miss is not partially eaten as Ms.
# Include common courtesy / professional designations seen on IDs and certificates.
_HONORIFIC = (
    r"(?:mrs|miss|mister|madame|madam|mr|ms|mx|dr|prof|professor|"
    r"sir|dame|lord|lady|hon|rev|reverend|fr|father|capt|captain|"
    r"major|col|colonel|lt|lieutenant|sgt|sergeant|esq)"
)
_LEADING_HONORIFICS = re.compile(rf"(?i)^(?:{_HONORIFIC}\.?\s+)+")
_TRAILING_HONORIFIC = re.compile(rf"(?i)\s+{_HONORIFIC}\.?$")

# Headers / mottos / country lines OCR often mistakes for a person name.
_NON_PERSON_PHRASES = re.compile(
    r"(?i)\b(?:"
    r"jamhuri\s+ya\s+kenya|republic\s+of\s+kenya|republic\s+of|"
    r"government\s+of|commonwealth\s+of|united\s+states|"
    r"certificate\s+of|statement\s+of\s+attainment|"
    r"working\s+with\s+children|national\s+police|"
    r"department\s+of|ministry\s+of|authority\s+of|"
    r"insurance\s+policy|certificate\s+of\s+currency|"
    r"driver(?:'?s)?\s+licen[cs]e|passport\s+office"
    r")\b"
)

_NON_PERSON_EXACT = {
    "kenya",
    "australia",
    "republic",
    "government",
    "commonwealth",
    "jamhuri",
}


def strip_person_honorifics(raw: str | None) -> str | None:
    """Remove leading/trailing Mr/Mrs/Ms/Miss/Mx/Dr/Prof/Sir/Madam/… (optional period)."""
    if raw is None:
        return None
    text = re.sub(r"\s+", " ", str(raw)).strip()
    if not text:
        return None
    text = _LEADING_HONORIFICS.sub("", text)
    text = _TRAILING_HONORIFIC.sub("", text)
    text = text.strip(" -:")
    return text or None


def looks_like_person_name(raw: str | None) -> bool:
    """
    True when the string is plausible as a personal name for NAME_MISMATCH.
    Rejects empty values, institutional headers, and country mottos.
    """
    cleaned = normalise_person_name(raw)
    if not cleaned:
        return False
    if _NON_PERSON_PHRASES.search(cleaned):
        return False
    tokens = re.findall(r"[A-Za-z]+", cleaned)
    if not tokens:
        return False
    if any(tok.lower() in _NON_PERSON_EXACT for tok in tokens):
        # Allow if there are also clear given/family tokens (e.g. "Kenya Smith")
        personish = [t for t in tokens if t.lower() not in _NON_PERSON_EXACT]
        if len(personish) < 2:
            return False
    # Single-token "names" are weak for mismatch scoring
    if len(tokens) < 2:
        return False
    # Too many tokens usually means OCR glued labels into the name field
    if len(tokens) > 6:
        return False
    return True


def normalise_person_name(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = strip_person_honorifics(raw)
    if text is None:
        return None
    text = re.sub(r"\s+", " ", text).strip(" -:")
    text = re.sub(r"[^A-Za-z' \-]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    # Title Case while preserving internal apostrophes/hyphens.
    parts: list[str] = []
    for token in text.split(" "):
        if not token:
            continue
        if "-" in token:
            parts.append("-".join(p.capitalize() for p in token.split("-")))
        elif "'" in token:
            pieces = token.split("'")
            parts.append("'".join(p.capitalize() for p in pieces))
        else:
            parts.append(token.capitalize())
    return " ".join(parts) or None
