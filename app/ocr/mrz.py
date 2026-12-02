"""ICAO MRZ parsing (TD1/TD3) with checksum validation — no OCR required once lines exist."""

from __future__ import annotations

import re
from dataclasses import dataclass

_TD3_RE = re.compile(
    r"(P[<A-Z]{1}[A-Z<]{3}[A-Z<]+)<<([A-Z<]+)<<*|"
    r"([A-Z0-9<]{9})[0-9]([A-Z<]{3})(\d{6})[0-9]([MF<])(\d{6})[0-9A-Z<]+",
    re.I,
)

_WEIGHTS = (7, 3, 1)
_CHAR_VALUES = {**{str(i): i for i in range(10)}, **{chr(ord("A") + i): 10 + i for i in range(26)}, "<": 0}


@dataclass(frozen=True)
class MRZResult:
    document_type: str  # P, I, A, C, ...
    issuing_country: str | None
    surname: str | None
    given_names: str | None
    passport_number: str | None
    nationality: str | None
    date_of_birth: str | None  # YYMMDD raw
    sex: str | None
    expiry_date: str | None  # YYMMDD raw
    raw_lines: list[str]
    checksum_ok: bool


def extract_mrz_from_text(text: str) -> MRZResult | None:
    """Find and parse MRZ lines embedded in OCR/PDF text."""
    lines = [
        re.sub(r"\s+", "", line.strip().upper().replace(" ", ""))
        for line in text.splitlines()
    ]
    mrz_lines = [ln for ln in lines if _looks_like_mrz_line(ln)]
    if len(mrz_lines) >= 2:
        # Prefer TD3 (passport): 2 lines of 44
        td3 = [ln for ln in mrz_lines if len(ln) >= 44]
        if len(td3) >= 2:
            return parse_td3(td3[0][:44], td3[1][:44])
        if len(mrz_lines) >= 3:
            return parse_td1(mrz_lines[0][:30], mrz_lines[1][:30], mrz_lines[2][:30])
    # Flattened OCR sometimes joins lines.
    flat = re.sub(r"\s+", "", text.upper())
    match = re.search(
        r"(P[A-Z<][A-Z<]{3}[A-Z<]{39})([A-Z0-9<]{44})",
        flat,
    )
    if match:
        return parse_td3(match.group(1), match.group(2))
    return None


def parse_td3(line1: str, line2: str) -> MRZResult:
    line1 = line1.ljust(44, "<")[:44]
    line2 = line2.ljust(44, "<")[:44]
    names = line1[5:].split("<<", 1)
    surname = names[0].replace("<", " ").strip() or None
    given = names[1].replace("<", " ").strip() if len(names) > 1 else None
    passport_number = line2[0:9].replace("<", "")
    nationality = line2[10:13].replace("<", "") or None
    dob = line2[13:19]
    sex = line2[20].replace("<", "") or None
    expiry = line2[21:27]
    checksum_ok = (
        _check(line2[0:9], line2[9])
        and _check(dob, line2[19])
        and _check(expiry, line2[27])
    )
    return MRZResult(
        document_type=line1[0],
        issuing_country=line1[2:5].replace("<", "") or None,
        surname=surname,
        given_names=given,
        passport_number=passport_number or None,
        nationality=nationality,
        date_of_birth=dob,
        sex=sex,
        expiry_date=expiry,
        raw_lines=[line1, line2],
        checksum_ok=checksum_ok,
    )


def parse_td1(line1: str, line2: str, line3: str) -> MRZResult:
    line1, line2, line3 = line1[:30], line2[:30], line3[:30]
    names = line3.split("<<", 1)
    surname = names[0].replace("<", " ").strip() or None
    given = names[1].replace("<", " ").strip() if len(names) > 1 else None
    doc_number = line1[5:14].replace("<", "")
    dob = line2[0:6]
    sex = line2[7].replace("<", "") or None
    expiry = line2[8:14]
    checksum_ok = _check(line1[5:14], line1[14]) and _check(dob, line2[6]) and _check(
        expiry, line2[14]
    )
    return MRZResult(
        document_type=line1[0],
        issuing_country=line1[2:5].replace("<", "") or None,
        surname=surname,
        given_names=given,
        passport_number=doc_number or None,
        nationality=line2[15:18].replace("<", "") or None,
        date_of_birth=dob,
        sex=sex,
        expiry_date=expiry,
        raw_lines=[line1, line2, line3],
        checksum_ok=checksum_ok,
    )


def mrz_yymmdd_to_au(yymmdd: str | None) -> str | None:
    """Convert MRZ YYMMDD to dd/mm/yyyy (pivot 50 for century)."""
    if not yymmdd or len(yymmdd) != 6 or not yymmdd.isdigit():
        return None
    yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6])
    year = 1900 + yy if yy >= 50 else 2000 + yy
    if not (1 <= mm <= 12 and 1 <= dd <= 31):
        return None
    return f"{dd:02d}/{mm:02d}/{year:04d}"


def _looks_like_mrz_line(line: str) -> bool:
    if len(line) < 28:
        return False
    if not re.fullmatch(r"[A-Z0-9<]+", line):
        return False
    return line.count("<") >= 2


def _check(data: str, check_char: str) -> bool:
    if not check_char or check_char not in _CHAR_VALUES:
        return False
    total = 0
    for i, ch in enumerate(data):
        total += _CHAR_VALUES.get(ch, 0) * _WEIGHTS[i % 3]
    return (total % 10) == _CHAR_VALUES[check_char]
