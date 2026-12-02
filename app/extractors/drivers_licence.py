"""Multi-country driver licence extractor (AU + Kenya; UK stub)."""

from __future__ import annotations

import re

from app.extractors.base import empty_fields, field
from app.jurisdiction.detect import (
    country_display_name,
    detect_country_profile,
)
from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

_BLOOD_RE = re.compile(
    r"(?:blood\s*(?:group|type)\s*[:\-]?\s*)(AB|A|B|O)\s*([+\-]|positive|negative)?",
    re.I,
)
_KE_DL_RE = re.compile(r"\bDL[-\s]?([0-9]{5,10})\b", re.I)
_KE_DL_LOOSE_RE = re.compile(
    r"(?:LICENCE|LICENSE)\s*No\.?\s*[:\|]?\s*.{0,20}?\bDL[-\s]?([0-9]{5,10})\b",
    re.I,
)
_KE_ID_RE = re.compile(
    r"(?:NATIONAL\s*ID(?:-?\s*No)?|ID\s*No\.?|ID\s*NUMBER|ID\s*Wo)\s*[:\-]?\s*"
    r"(?:[A-Z]{1,12}\s+){0,3}(?:Ni?c\s*)?(?:LICENCE\s*No\.?\s*[:\|]?\s*)?([0-9]{6,10})",
    re.I,
)
_AU_LICENCE_RE = re.compile(
    r"(?:LICENCE|LICENSE)\s*(?:NUMBER|NO\.?|#)\s*[:\-]?\s*([A-Z0-9]{5,12})",
    re.I,
)
_AU_LICENCE_STOP = {
    "SURNAME",
    "REPUBLIC",
    "NATIONAL",
    "KENYA",
    "NUMBER",
    "LICENSE",
    "LICENCE",
    "DRIVER",
    "DRIVING",
}
_DOT_DATES_RE = re.compile(r"\b([0-9]{1,2}\.[0-9]{1,2}\.[0-9]{2,4})\b")
_COUNTY_RE = re.compile(
    r"COUNTY\s+OF\s+RESIDENCE\s*[:\-]?\s*.{0,40}?\b([A-Z][A-Z\s]{2,30})\b",
    re.I,
)
_CONDITIONS_RE = re.compile(
    r"(?i)(?:conditions?|restrictions?)\s*[:\-]?\s*"
    r"([A-Za-z0-9][A-Za-z0-9 ,/\-]{0,80}?)(?=\s+(?:Date|Licence|License|Address|Class|Expiry|Sex|Gender)\b|$)",
)
_AU_ISSUERS: list[tuple[str, str]] = [
    (r"(?i)\btransport\s+for\s+nsw\b|\btfnsw\b|\bnew\s+south\s+wales\b", "Transport for NSW"),
    (r"(?i)\bvicroads\b|\bvictoria\b", "VicRoads"),
    (r"(?i)\btmr\b|\bqueensland\b", "TMR Queensland"),
    (r"(?i)\bdepartment\s+of\s+transport\b.*\bwa\b|\bwestern\s+australia\b", "DoT Western Australia"),
    (r"(?i)\bsa\s+gov\b|\bsouth\s+australia\b", "Service SA"),
    (r"(?i)\btasmania\b", "Service Tasmania"),
    (r"(?i)\bnorthern\s+territory\b", "MVR Northern Territory"),
    (r"(?i)\bact\b|\baccess\s+canberra\b", "Access Canberra"),
]


def extract_drivers_licence_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("drivers_licence")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "date_of_birth",
        "document_number",
        "national_id_number",
        "blood_group",
        "gender",
        "licence_class",
        "issue_date",
        "expiry_date",
        "country",
        "state_or_territory",
        "county_or_region",
        "conditions",
        "issuing_body",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()
    upper = normalized.upper()

    profile = detect_country_profile(normalized)
    country = country_display_name(profile)
    if country:
        fields["country"] = field(
            country,
            raw_text=country,
            confidence=0.9,
            source_page=source_page,
        )

    # --- Name ---
    raw_name = _extract_name(normalized, profile)
    if raw_name:
        fields["full_name"] = field(
            normalise_person_name(raw_name),
            raw_text=raw_name,
            confidence=0.85,
            source_page=source_page,
        )

    # --- Licence number ---
    licence_raw = None
    licence_value = None
    ke_dl = _KE_DL_RE.search(normalized) or _KE_DL_LOOSE_RE.search(normalized)
    if ke_dl and profile in {"KE", "unknown"}:
        licence_raw = ke_dl.group(0)
        licence_value = f"DL-{ke_dl.group(1)}"
    elif profile == "KE":
        ke_alt = re.search(r"\bDL\b.{0,24}?([0-9]{6,10})\b", normalized, re.I)
        if ke_alt:
            licence_raw = ke_alt.group(0)
            licence_value = f"DL-{ke_alt.group(1)}"
    if licence_value is None and profile == "UK":
        uk = re.search(
            r"(?i)(?:licence|license)\s*(?:number|no\.?|#)\s*[:\-]?\s*([A-Z0-9]{5,20})",
            normalized,
        )
        if uk and uk.group(1).upper() not in _AU_LICENCE_STOP:
            licence_raw = uk.group(1)
            licence_value = normalise_document_number(uk.group(1))
    elif licence_value is None and profile in {"AU", "unknown", "NZ"}:
        au = _AU_LICENCE_RE.search(normalized)
        if au and au.group(1).upper() not in _AU_LICENCE_STOP:
            licence_raw = au.group(1)
            licence_value = normalise_document_number(au.group(1))
    if licence_value:
        fields["document_number"] = field(
            licence_value,
            raw_text=licence_raw,
            confidence=0.9,
            source_page=source_page,
        )

    # --- National ID (Kenya and similar) ---
    ke_id = _KE_ID_RE.search(normalized)
    if ke_id and profile in {"KE", "unknown"}:
        fields["national_id_number"] = field(
            normalise_document_number(ke_id.group(1)),
            raw_text=ke_id.group(1),
            confidence=0.9,
            source_page=source_page,
        )

    # --- Gender / sex ---
    gender = _extract_gender(normalized)
    if gender and "gender" in fields:
        fields["gender"] = field(
            gender,
            raw_text=gender,
            confidence=0.85,
            source_page=source_page,
        )

    # --- Blood group ---
    blood = _BLOOD_RE.search(normalized)
    if blood:
        letter = blood.group(1).upper()
        sign_raw = (blood.group(2) or "").strip().lower()
        if sign_raw in {"+", "positive"}:
            sign = "+"
        elif sign_raw in {"-", "negative"}:
            sign = "-"
        else:
            sign = ""
        fields["blood_group"] = field(
            f"{letter}{sign}",
            raw_text=blood.group(0).strip(),
            confidence=0.8,
            source_page=source_page,
        )

    # --- Dates ---
    _fill_labelled_date(fields, warnings, normalized, "date_of_birth", source_page)
    _fill_labelled_date(fields, warnings, normalized, "issue_date", source_page)
    _fill_labelled_date(fields, warnings, normalized, "expiry_date", source_page)

    dotted = _DOT_DATES_RE.findall(normalized)
    iso_dates: list[tuple[str, str]] = []
    for raw_date in dotted:
        iso, date_warnings = normalise_date(raw_date)
        # Ambiguous AU day/month only — skip UNPARSEABLE noise when parse worked.
        for code in date_warnings:
            if code == "DATE_AMBIGUOUS":
                warnings.append(WarningItem(code=code, field=None, message=code))
        if iso:
            iso_dates.append((raw_date, iso))

    dob_iso = fields.get("date_of_birth") and fields["date_of_birth"].value
    remaining = [(raw, iso) for raw, iso in iso_dates if iso != dob_iso]

    if profile == "KE":
        if fields["issue_date"].value is None and len(remaining) >= 1:
            fields["issue_date"] = field(
                remaining[0][1],
                raw_text=remaining[0][0],
                confidence=0.8,
                source_page=source_page,
            )
        if fields["expiry_date"].value is None and len(remaining) >= 2:
            fields["expiry_date"] = field(
                remaining[1][1],
                raw_text=remaining[1][0],
                confidence=0.85,
                source_page=source_page,
            )
        elif fields["expiry_date"].value is None and len(remaining) == 1:
            fields["expiry_date"] = field(
                remaining[0][1],
                raw_text=remaining[0][0],
                confidence=0.7,
                source_page=source_page,
            )
        if fields["date_of_birth"].value is None:
            warnings.append(
                WarningItem(
                    code="FIELD_MISSING",
                    field="date_of_birth",
                    message="DOB not clearly readable on this licence scan",
                )
            )
        else:
            # Drop stale DOB-missing warnings if dotted/labelled recovery filled it.
            warnings[:] = [
                w
                for w in warnings
                if not (w.code == "FIELD_MISSING" and w.field == "date_of_birth")
            ]
    elif fields["expiry_date"].value is None and remaining:
        fields["expiry_date"] = field(
            remaining[-1][1],
            raw_text=remaining[-1][0],
            confidence=0.7,
            source_page=source_page,
        )

    # --- Region / state (country-gated) ---
    if profile == "KE":
        county = _extract_kenya_county(normalized)
        if county:
            fields["county_or_region"] = field(
                normalise_person_name(county),
                raw_text=county,
                confidence=0.8,
                source_page=source_page,
            )
        fields["state_or_territory"] = field(None, confidence=0.0, source_page=source_page)
    elif profile in {"UK", "NZ"}:
        # Do not invent AU state codes on UK/NZ licences.
        fields["state_or_territory"] = field(None, confidence=0.0, source_page=source_page)
    elif profile in {"AU", "unknown"}:
        state = normalise_state_or_territory(normalized)
        if state and profile == "AU":
            fields["state_or_territory"] = field(
                state,
                raw_text=state,
                confidence=0.85,
                source_page=source_page,
            )
        elif state and profile == "unknown":
            # Only accept AU state when the card also looks Australian.
            if re.search(
                r"(?i)\b(?:driver|drivers|driving)\s+licen[cs]e\b|\baustralian\b",
                normalized,
            ):
                fields["state_or_territory"] = field(
                    state,
                    raw_text=state,
                    confidence=0.8,
                    source_page=source_page,
                )
                if fields["country"].value is None:
                    fields["country"] = field(
                        "Australia",
                        raw_text="Australia",
                        confidence=0.75,
                        source_page=source_page,
                    )

    # Licence class
    class_match = re.search(
        r"(?:LICENCE|LICENSE)\s*CLASS(?:ES)?\s*[:\-]?\s*"
        r"([A-Z0-9]{1,4}(?:\s*,\s*[A-Z0-9]{1,4})*)",
        normalized,
        re.I,
    )
    if not class_match:
        class_match = re.search(
            r"(?i)\bCLASS(?:ES)?\s*[:\-]?\s*([A-Z0-9]{1,4}(?:\s*,\s*[A-Z0-9]{1,4})*)\b",
            normalized,
        )
    if class_match and "licence_class" in fields:
        fields["licence_class"] = field(
            class_match.group(1).upper().replace(" ", ""),
            raw_text=class_match.group(1),
            confidence=0.8,
            source_page=source_page,
        )

    # Conditions / restrictions
    if "conditions" in fields:
        cond = _CONDITIONS_RE.search(normalized)
        if cond:
            value = re.sub(r"\s+", " ", cond.group(1)).strip(" :-")
            if value and value.lower() not in {"none", "nil", "n/a", "na"}:
                fields["conditions"] = field(
                    value,
                    raw_text=value,
                    confidence=0.75,
                    source_page=source_page,
                )
            elif value and value.lower() in {"none", "nil"}:
                fields["conditions"] = field(
                    "None",
                    raw_text=value,
                    confidence=0.8,
                    source_page=source_page,
                )

    # Issuing body
    if "issuing_body" in fields:
        issuer = _extract_issuing_body(normalized, profile)
        if issuer:
            fields["issuing_body"] = field(
                issuer,
                raw_text=issuer,
                confidence=0.8,
                source_page=source_page,
            )

    return fields, warnings


def _extract_issuing_body(text: str, profile: str) -> str | None:
    if profile == "KE" or "NTSA" in text.upper() or "NATIONAL TRANSPORT" in text.upper():
        if "NTSA" in text.upper() or "NATIONAL TRANSPORT" in text.upper() or profile == "KE":
            if profile == "KE":
                return "NTSA"
    if profile == "UK" or "DVLA" in text.upper():
        return "DVLA"
    if profile == "NZ" or "NZTA" in text.upper() or "WAKA KOTAHI" in text.upper():
        return "NZTA"
    for pattern, name in _AU_ISSUERS:
        if re.search(pattern, text):
            return name
    return None


def _extract_name(text: str, profile: str) -> str | None:
    if profile == "KE":
        surname = None
        other = None
        reject = {
            "KENYA",
            "JAMHURI",
            "AMHURI",
            "REPUBLIC",
            "LICENCE",
            "LICENSE",
            "DRIVING",
            "HOLDER",
            "HOLDERS",
            "COUNTY",
            "NATIONAL",
        }
        before_other = re.search(
            r"\b([A-Z]{2,30})\b(?:[^A-Za-z]{0,12})\bOTHER\s+NAMES\b",
            text,
            re.I,
        )
        if before_other:
            cand = before_other.group(1).upper()
            if cand not in reject:
                surname = cand
        if surname is None:
            sm = re.search(
                r"SURNAME.{0,80}?\b([A-Z]{2,30})\b(?=\s*(?:\||—|-|_|\s)*OTHER\s+NAMES)",
                text,
                re.I,
            )
            if sm:
                cand = sm.group(1).upper()
                if cand not in reject:
                    surname = cand

        om = re.search(
            r"OTHER\s+NAMES\s*[:\-|]?\s*([A-Z][A-Z\s]{2,60}?)(?=\s+NATIONAL|\s+ID|\s+DL-|\s+DATE\b|$)",
            text,
            re.I,
        )
        if om:
            other = re.sub(r"\s+", " ", om.group(1)).strip(" |")
            parts = []
            for token in other.split():
                up = token.upper()
                if up in {"NATIONAL", "ID", "ID-NO", "DL", "DATE", "OF", "BIRTH"}:
                    break
                parts.append(token)
            other = " ".join(parts)

        if other and surname:
            return f"{other} {surname}"
        return other or surname

    # AU / UK / generic
    m = re.search(
        r"(?:^|\b)NAME\s*[:\-|]?\s*([A-Z][A-Z'\-]+(?:\s+[A-Z][A-Z'\-]+){0,5})",
        text,
        re.I,
    )
    if not m:
        return None
    stop = {
        "DATE",
        "OF",
        "BIRTH",
        "LICENCE",
        "LICENSE",
        "NUMBER",
        "CLASS",
        "EXPIRY",
        "ADDRESS",
        "CONDITIONS",
    }
    parts = []
    for token in m.group(1).split():
        if token.upper() in stop:
            break
        parts.append(token)
    return " ".join(parts) or None


def _extract_gender(text: str) -> str | None:
    match = re.search(
        r"(?:SEX|GENDER)\s*[:\-]?\s*(FEMALE|MALE|F|M)\b",
        text,
        re.I,
    )
    if match:
        token = match.group(1).upper()
        if token in {"F", "FEMALE"}:
            return "FEMALE"
        if token in {"M", "MALE"}:
            return "MALE"
    if re.search(r"\bFEMALES?\b", text, re.I):
        return "FEMALE"
    if re.search(r"\bMALES?\b", text, re.I):
        return "MALE"
    return None


def _extract_kenya_county(text: str) -> str | None:
    known = [
        "UASIN GISHU",
        "NAIROBI",
        "MOMBASA",
        "KISUMU",
        "NAKURU",
        "KIAMBU",
        "MACHAKOS",
        "KAKAMEGA",
        "KERICHO",
        "BUNGOMA",
        "TRANS NZOIA",
        "ELGEYO MARAKWET",
    ]
    upper = text.upper()
    for county in known:
        if county in upper:
            return county
    m = _COUNTY_RE.search(text)
    if not m:
        return None
    cand = re.sub(r"\s+", " ", m.group(1)).strip(" -")
    if cand.upper() in {"HOLDER", "HOLDERS", "DATE", "EXPIRY"}:
        return None
    return cand


def _fill_labelled_date(
    fields: dict[str, ExtractedField],
    warnings: list[WarningItem],
    text: str,
    key: str,
    source_page: int | None,
) -> None:
    labels = {
        "date_of_birth": r"DATE\s+OF\s+BIRTH|DOB",
        "issue_date": r"DATE\s+OF\s+ISSUE|ISSUE\s+DATE",
        "expiry_date": r"DATE\s+OF\s+EXPIRY|EXPIRY\s+DATE|EXPIRES",
    }
    pattern = labels.get(key)
    if not pattern:
        return
    m = re.search(
        rf"(?:{pattern})\s*[:\-|]?\s*"
        rf"([0-9]{{1,2}}[./\-][0-9]{{1,2}}[./\-][0-9]{{2,4}}|"
        rf"[0-9]{{1,2}}\s+[A-Za-z]{{3,9}}\s+[0-9]{{2,4}})",
        text,
        re.I,
    )
    if not m:
        return
    iso, date_warnings = normalise_date(m.group(1))
    if iso:
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field=key, message=code))
        fields[key] = field(
            iso,
            raw_text=m.group(1),
            confidence=0.85,
            source_page=source_page,
        )
        return
    # Failed labelled parse — leave empty for dotted-date recovery; do not
    # emit DATE_UNPARSEABLE yet (that triggers a destructive LLM repair wipe).
    fields[key] = field(
        None,
        raw_text=m.group(1),
        confidence=0.0,
        source_page=source_page,
        source="ocr",
    )
