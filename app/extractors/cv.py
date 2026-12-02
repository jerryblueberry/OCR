"""Curriculum Vitae / resume extractor — section-aware, multi-field."""

from __future__ import annotations

import html
import re

from app.extractors.base import empty_fields, field
from app.normalisers.dates import normalise_date
from app.normalisers.names import normalise_person_name
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?:\+?61|0)[\d\s\-()]{8,16}"
    r"|\+\d{1,3}[\s\-]?\d[\d\s\-()]{7,14}"
    r"|\b\d{4}\s?\d{3}\s?\d{3}\b"
)
_LINKEDIN_RE = re.compile(
    r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9\-_%/]+",
    re.IGNORECASE,
)
_DOB_RE = re.compile(
    r"(?i)(?:date\s+of\s+birth|\bdob\b)\s*[:\-]?\s*"
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|"
    r"[A-Za-z]{3,9}\s+[0-9]{1,2},?\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4})"
)

_SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "summary": (
        "professional summary",
        "career summary",
        "summary of qualifications",
        "professional profile",
        "personal profile",
        "career profile",
        "career objective",
        "personal statement",
        "about me",
        "profile",
        "objective",
        "summary",
    ),
    "experience": (
        "professional experience",
        "relevant experience",
        "employment experience",
        "employment history",
        "additional experience",
        "volunteer experience",
        "voluntary work",
        "work experience",
        "career experience",
        "career history",
        "work history",
        "professional history",
        "volunteering",
        "internships",
        "employment",
        "experience",
    ),
    "education": (
        "education and training",
        "education & training",
        "educational background",
        "academic background",
        "academic qualifications",
        "academic history",
        "qualifications",
        "education",
    ),
    "skills": (
        "technical skills",
        "technical expertise",
        "areas of expertise",
        "core competencies",
        "key competencies",
        "professional skills",
        "computer skills",
        "key skills",
        "core skills",
        "it skills",
        "competencies",
        "skills",
        "expertise",
    ),
    "languages": ("languages", "language skills", "availability & languages", "availability and languages"),
    "availability": (
        "availability & languages",
        "availability and languages",
        "availability",
    ),
    "certifications": (
        "checks & certifications",
        "checks and certifications",
        "licenses and certifications",
        "licences and certifications",
        "licenses & certifications",
        "licences & certifications",
        "professional development",
        "professional training",
        "certifications",
        "certificates",
        "licences",
        "licenses",
        "courses",
        "training",
    ),
    "projects": (
        "projects",
        "personal projects",
        "selected projects",
        "key projects",
    ),
    "referees": ("referees", "references"),
}

_HEADING_RE = re.compile(
    r"(?im)^[ \t]*(?:"
    + "|".join(
        re.escape(alias)
        for aliases in _SECTION_ALIASES.values()
        for alias in sorted(aliases, key=len, reverse=True)
    )
    + r")[ \t]*[:\-]?[ \t]*$"
)

_PERIOD_RE = re.compile(
    r"(?i)("
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{2,4}"
    r"|\d{1,2}[\/\-]\d{4}"
    r"|\d{4}"
    r")\s*[-–—to]+\s*("
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{2,4}"
    r"|\d{1,2}[\/\-]\d{4}"
    r"|\d{4}"
    r"|Present|Current|Now"
    r")"
)

_ROLE_AT_COMPANY_RE = re.compile(
    r"^([A-Z][A-Za-z0-9/&\- ]{2,60}?)\s+(?:at|@|-|–|—|,)\s+([A-Z][A-Za-z0-9/&\- .]{2,60})$"
)
_LOCATION_LINE_RE = re.compile(
    r"(?i)\b([A-Z][a-z]+(?:[\s\-][A-Z][a-z]+){0,2}),?\s+"
    r"(NSW|VIC|QLD|WA|SA|TAS|NT|ACT)\b"
    r"(?:\s+\d{4})?"
)


def extract_cv_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("cv")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "email",
        "phone",
        "linkedin_url",
        "location",
        "professional_summary",
        "skills",
        "languages",
        "work_experience",
        "education",
        "certifications",
        "date_of_birth",
        "country",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []

    # Preserve newlines for section parsing; compress spaces within lines.
    lines = [_clean_line(line) for line in text.splitlines()]
    lines = [line for line in lines if line]
    joined = "\n".join(lines)
    flat = re.sub(r"\s+", " ", joined).strip()

    # Contact
    emails = _EMAIL_RE.findall(flat)
    if emails:
        fields["email"] = field(
            emails[0].lower(),
            raw_text=emails[0],
            confidence=0.95,
            source_page=source_page,
        )

    raw_phones = _PHONE_RE.findall(flat)
    phones = [_normalise_phone(p) for p in raw_phones]
    if phones and phones[0]:
        fields["phone"] = field(
            phones[0],
            raw_text=raw_phones[0].strip(),
            confidence=0.9,
            source_page=source_page,
        )

    linkedin = _LINKEDIN_RE.search(flat)
    if linkedin:
        url = linkedin.group(0)
        if not url.lower().startswith("http"):
            url = "https://" + url
        fields["linkedin_url"] = field(
            url.rstrip("/"),
            raw_text=linkedin.group(0),
            confidence=0.9,
            source_page=source_page,
        )

    loc = _extract_location(lines)
    if loc:
        fields["location"] = field(
            loc,
            raw_text=loc,
            confidence=0.8,
            source_page=source_page,
        )

    dob = _DOB_RE.search(flat)
    if dob:
        iso, date_warnings = normalise_date(dob.group(1))
        for code in date_warnings:
            warnings.append(
                WarningItem(code=code, field="date_of_birth", message=code)
            )
        fields["date_of_birth"] = field(
            iso,
            raw_text=dob.group(1),
            confidence=0.85 if iso else 0.3,
            source_page=source_page,
        )

    # Name: first non-contact heading-like line near top
    name = _extract_name(lines, emails)
    if name:
        fields["full_name"] = field(
            normalise_person_name(name),
            raw_text=name,
            confidence=0.85,
            source_page=source_page,
        )

    sections = _split_sections(joined)

    if "summary" in sections:
        summary = sections["summary"].strip()
        if summary:
            fields["professional_summary"] = field(
                _prose_to_html(summary[:800]),
                raw_text=summary[:200],
                confidence=0.8,
                source_page=source_page,
            )

    if "skills" in sections:
        skills = _parse_skill_list(sections["skills"])
        if skills:
            fields["skills"] = field(
                skills,
                raw_text=", ".join(skills[:12]),
                confidence=0.85,
                source_page=source_page,
            )

    language_source = sections.get("languages") or ""
    languages = _parse_languages(joined, language_source or None)
    fields["languages"] = field(
        languages,
        raw_text=", ".join(languages),
        confidence=0.85 if _explicit_language_line(joined) else 0.6,
        source_page=source_page,
        derived=not bool(_explicit_language_line(joined) or language_source),
    )

    availability = _parse_availability(joined)
    if availability and "availability" in fields:
        fields["availability"] = field(
            availability,
            raw_text=availability,
            confidence=0.8,
            source_page=source_page,
        )

    if "experience" in sections:
        jobs = _parse_experience(sections["experience"])
        if jobs:
            fields["work_experience"] = field(
                jobs,
                raw_text=f"{len(jobs)} role(s)",
                confidence=0.8,
                source_page=source_page,
            )

    if "education" in sections:
        edu = _parse_education(sections["education"])
        if edu:
            fields["education"] = field(
                edu,
                raw_text=f"{len(edu)} item(s)",
                confidence=0.8,
                source_page=source_page,
            )

    if "certifications" in sections:
        cert_lines = [
            ln.strip(" -•*")
            for ln in sections["certifications"].splitlines()
            if ln.strip() and not _is_heading(ln)
        ]
        certs = [_clip(c, 160) for c in cert_lines[:15] if len(c) > 2]
        if not certs:
            certs = _parse_skill_list(sections["certifications"])
        if certs:
            fields["certifications"] = field(
                certs,
                raw_text="; ".join(certs[:5]),
                confidence=0.75,
                source_page=source_page,
            )

    # Word boundaries so "service" does not look like the state VIC.
    if re.search(
        r"(?i)\b(?:australia|nsw|vic|qld|wa|sa|tas|nt|act|perth|sydney|melbourne)\b",
        flat,
    ):
        fields["country"] = field(
            "Australia",
            raw_text="Australia",
            confidence=0.7,
            source_page=source_page,
        )

    return fields, warnings


def _clean_line(line: str) -> str:
    return re.sub(r"[ \t]+", " ", line).strip()


def _is_heading(line: str) -> bool:
    return bool(_HEADING_RE.match(line.strip()))


_ALIASES_BY_LENGTH: tuple[tuple[str, str], ...] = tuple(
    sorted(
        (
            (alias, key)
            for key, aliases in _SECTION_ALIASES.items()
            for alias in aliases
        ),
        key=lambda item: len(item[0]),
        reverse=True,
    )
)


def _section_key_for_heading(line: str) -> str | None:
    lower = line.strip().lower().rstrip(":-–— ")
    for key, aliases in _SECTION_ALIASES.items():
        if lower in aliases:
            return key
    return None


def _match_heading(line: str) -> tuple[str, str] | None:
    """Return (section, remainder). Remainder is set when a heading is glued to its body."""
    stripped = line.strip()
    if not stripped:
        return None
    exact = _section_key_for_heading(stripped)
    if exact is not None:
        return exact, ""
    lower = stripped.lower()
    for alias, key in _ALIASES_BY_LENGTH:
        if not lower.startswith(alias):
            continue
        rest = stripped[len(alias) :]
        if not rest:
            return key, ""
        if rest[0] in ":–—-|":
            return key, rest[1:].strip()
        if rest[0] != " ":
            continue
        body = rest.strip()
        if not body:
            return key, ""
        # "Professional Summary Full-stack..." — multi-word headings are safe.
        if " " in alias:
            return key, body
        # "Education Bachelor of ..." — only when the body starts a new capitalised phrase.
        if body[0].isupper() and len(body.split()) >= 2:
            return key, body
    return None


def _split_sections(text: str) -> dict[str, str]:
    lines = text.splitlines()
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        matched = _match_heading(line) if line.strip() else None
        if matched:
            current, rest = matched
            sections.setdefault(current, [])
            if rest:
                sections[current].append(rest)
            continue
        if current:
            sections[current].append(line)
    return {key: "\n".join(vals).strip() for key, vals in sections.items() if vals}


def _extract_location(lines: list[str]) -> str | None:
    # Prefer dedicated location lines: "Kalgoorlie, WA 6430"
    line_re = re.compile(
        r"(?i)^([A-Z][a-z]+(?:[\s\-][A-Z][a-z]+)?),?\s+"
        r"(NSW|VIC|QLD|WA|SA|TAS|NT|ACT)(?:\s+\d{4})?$"
    )
    for line in lines[:20]:
        match = line_re.match(line.strip())
        if match:
            return f"{match.group(1).strip().title()}, {match.group(2).upper()}"
    match = _LOCATION_LINE_RE.search(" ".join(lines[:8]))
    if match:
        city = match.group(1).strip()
        # A name on the previous line is often glued on: "Brooks Parramatta, NSW".
        parts = city.split()
        prefixes = {"st", "saint", "port", "new", "north", "south", "east", "west", "mount", "mt"}
        if len(parts) > 1 and parts[-2].lower().rstrip(".") not in prefixes:
            city = parts[-1]
        return f"{city.title()}, {match.group(2).upper()}"
    return None


def _extract_name(lines: list[str], emails: list[str]) -> str | None:
    blocked = {
        "curriculum vitae",
        "resume",
        "cv",
        "contact",
        "email",
        "phone",
        "mobile",
        "address",
        "full-stack",
        "software engineer",
        "developer",
    }
    # Strip simple HTML tags from PDF/HTML resumes before name heuristics.
    clean_lines: list[str] = []
    for raw in lines[:16]:
        text = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
        text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            clean_lines.append(text)

    for line in clean_lines:
        lower = line.lower()
        if any(b == lower or lower.startswith(b + " ") for b in blocked):
            continue
        if "@" in line or _PHONE_RE.search(line) or _LINKEDIN_RE.search(line):
            continue
        if _is_heading(line):
            continue
        # Typical name: 2–5 words, letters (unicode-aware for AU/intl resumes)
        tokens = line.split()
        if 2 <= len(tokens) <= 5 and all(
            re.fullmatch(r"[^\W\d_][^\W\d_'\-]*\.?", t, flags=re.UNICODE) for t in tokens
        ):
            if emails and any(
                emails[0].split("@")[0].lower() in t.lower() for t in tokens
            ):
                pass
            return line
    return None


_SKILL_NOISE = {
    "and",
    "or",
    "skills",
    "languages",
    "responsive",
    "accessible",
    "interfaces",
    "optimization",
    "strategies",
    "practices",
}
_LANGUAGE_NAMES = (
    "English",
    "Nepali",
    "Hindi",
    "French",
    "Spanish",
    "Chinese",
    "Mandarin",
    "Arabic",
    "Swahili",
    "Kikuyu",
    "German",
    "Japanese",
    "Korean",
    "Urdu",
    "Bengali",
    "Tamil",
    "Sinhala",
    "Portuguese",
    "Italian",
    "Russian",
    "Punjabi",
    "Malay",
    "Indonesian",
    "Thai",
    "Vietnamese",
)


def _parse_skill_list(block: str) -> list[str]:
    out: list[str] = []
    for raw_line in block.splitlines():
        line = _strip_bullets(raw_line)
        if not line or _is_heading(line):
            continue
        # "Frontend & UI Development: React, Next.js" → the skills after the colon.
        if ":" in line:
            line = line.split(":", 1)[1]
        line = line.replace("•", ",").replace("·", ",").replace("●", ",")
        line = _strip_bullets(line)
        for part in re.split(r"[,;]", line):
            item = _clean_skill(part)
            if item and item not in out:
                out.append(item)
    return out[:40]


def _strip_bullets(text: str) -> str:
    return re.sub(r"^[\s●•·▪►\-\*\u200b\u2022\u25cf\u25e6]+", "", text).strip()


def _bullets_to_html(bullets: list[str]) -> str:
    items = "".join(
        f"<li>{html.escape(item)}</li>" for item in bullets if item.strip()
    )
    return f"<ul>{items}</ul>" if items else ""


def _prose_to_html(text: str) -> str:
    """Paragraphs as <p>, bullet lines as <ul><li> for the rich-text editor."""
    chunks: list[str] = []
    bullets: list[str] = []
    prose: list[str] = []

    def flush_prose() -> None:
        if prose:
            chunks.append(f"<p>{html.escape(' '.join(prose))}</p>")
            prose.clear()

    def flush_bullets() -> None:
        if bullets:
            chunks.append(_bullets_to_html(bullets))
            bullets.clear()

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^[\s●•·▪►\-\*\u200b\u2022\u25cf\u25e6]+", line):
            flush_prose()
            bullets.append(_strip_bullets(line))
            continue
        flush_bullets()
        prose.append(line)
    flush_prose()
    flush_bullets()
    if chunks:
        return "".join(chunks)
    return f"<p>{html.escape(text.strip())}</p>"


def _clean_skill(part: str) -> str | None:
    item = _strip_bullets(part).strip(" .\t")
    item = re.sub(r"(?i)^and\s+", "", item)
    item = re.sub(r"\s+", " ", item).strip(" .")
    if len(item) < 2 or len(item) > 40:
        return None
    if item.lower() in _SKILL_NOISE or _is_heading(item):
        return None
    if item.endswith(".") or len(item.split()) > 5:
        return None
    if re.search(r"[●•·]", item):
        return None
    return item


_LANGUAGE_LINE_RE = re.compile(r"(?i)^languages\s*[:\-]\s*(.+)$")
_AVAILABILITY_LINE_RE = re.compile(r"(?i)^availability\s*[:\-]\s*(.+)$")


def _explicit_language_line(text: str) -> list[str]:
    found: list[str] = []
    for line in text.splitlines():
        match = _LANGUAGE_LINE_RE.match(line.strip())
        if match is None:
            continue
        for part in re.split(r"[;,/]", match.group(1)):
            name = part.strip(" .")
            if not name:
                continue
            label = name.title()
            if label not in found:
                found.append(label)
    return found


def _parse_languages(text: str, section: str | None) -> list[str]:
    """English is always included. A Languages: line wins over a name scan."""
    found = _explicit_language_line(section or "") or _explicit_language_line(text)
    if not found:
        source = section if section and section.strip() else text
        for name in _LANGUAGE_NAMES:
            if re.search(rf"(?i)\b{re.escape(name)}\b", source):
                found.append(name)
    if "English" not in found:
        found.insert(0, "English")
    return found


def _parse_availability(text: str) -> str | None:
    for line in text.splitlines():
        match = _AVAILABILITY_LINE_RE.match(line.strip())
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip()
    return None


_ROLE_WORD_RE = re.compile(
    r"(?i)\b(?:developer|engineer|intern|manager|worker|officer|assistant|nurse|"
    r"teacher|coordinator|analyst|consultant|specialist|director|designer|"
    r"administrator|supervisor|associate|representative|technician|carer|"
    r"barista|chef|volunteer|researcher|tutor|lecturer|professor|accountant|"
    r"executive|founder|therapist|counsellor|counselor|receptionist|"
    r"pharmacist|physiotherapist|midwife|educator|advisor|adviser|lead)\b"
)
_ORG_RE = re.compile(
    r"(?i)\b(?:pty\.?\s*ltd|ltd|llc|inc|limited|technologies|technology|services|"
    r"hospital|university|college|school|group|corp|corporation|company|clinic|"
    r"council|foundation|bank|solutions|systems|labs|partners|holdings|centre|"
    r"center|health|medical|agency|cafe|café|restaurant|hotel|trust|institute|"
    r"academy)\b"
)
_BULLET_VERBS = {
    "delivered",
    "built",
    "developed",
    "supported",
    "assisted",
    "maintained",
    "implemented",
    "provided",
    "completed",
    "created",
    "designed",
    "led",
    "worked",
    "helped",
    "responsible",
    "managed",
    "prepared",
    "coordinated",
    "mentored",
    "ensured",
    "collaborated",
    "optimized",
    "optimised",
    "integrated",
    "applied",
    "converted",
    "displayed",
    "automated",
    "enforced",
}


def _is_role_title(line: str) -> bool:
    return bool(_ROLE_WORD_RE.search(line))


def _is_org_line(line: str) -> bool:
    return bool(_ORG_RE.search(line))


def _is_bullet_line(line: str) -> bool:
    if re.match(r"^[\-\*\u2022\u25cf\u25e6●•·▪►]", line.strip()):
        return True
    first = re.split(r"\s+", line.strip(), maxsplit=1)[0].lower().strip(".,:;")
    return first in _BULLET_VERBS


def _absorb_title_or_company(
    current: dict[str, str | bool | None] | None,
    bullets: list[str],
    line: str,
    role_match: re.Match[str] | None,
) -> bool:
    """Fill title or company on the open job. A dated role stays one entry."""
    if current is None or bullets:
        return False
    if current.get("title") and current.get("company"):
        return False
    if not current.get("title"):
        title, company = _title_company_from_line(line, role_match)
        current["title"] = title
        if company:
            current["company"] = company
        return True
    if role_match is not None or ("," in line and _is_role_title(line)):
        return False
    existing = str(current.get("title") or "")
    if _is_org_line(existing) and _is_role_title(line) and not _is_org_line(line):
        current["company"] = existing
        current["title"] = line.strip()
        return True
    if not _is_role_title(line):
        current["company"] = line.strip()
        return True
    return False


def _title_company_from_line(
    line: str, role_match: re.Match[str] | None
) -> tuple[str | None, str | None]:
    if role_match is not None:
        return role_match.group(1).strip(), role_match.group(2).strip()
    if "," in line:
        left, right = line.split(",", 1)
        return left.strip() or None, right.strip() or None
    return line.strip() or None, None


def _parse_experience(block: str) -> list[dict[str, str | bool | None]]:
    lines = _join_wrapped_dates(
        [ln.strip() for ln in block.splitlines() if ln.strip()]
    )
    jobs: list[dict[str, str | bool | None]] = []
    current: dict[str, str | bool | None] | None = None
    bullets: list[str] = []

    def flush() -> None:
        nonlocal current, bullets
        if current is None:
            return
        if bullets:
            description = _bullets_to_html(bullets[:8])
            current["highlights"] = description
            current["description"] = description
        jobs.append(current)
        current = None
        bullets = []

    for line in lines:
        if _is_heading(line) or _is_projects_heading(line):
            flush()
            if _is_projects_heading(line):
                break
            continue
        dashed = _split_dashed_role(line)
        if dashed is not None:
            flush()
            title, company, start, end, is_current = dashed
            current = _blank_job(title, company, start, end, is_current)
            continue

        if current is not None and _is_bullet_line(line):
            cleaned = _strip_bullets(line)
            if cleaned:
                bullets.append(_clip(cleaned, 200))
            continue

        period = _PERIOD_RE.search(line)
        role_match = _ROLE_AT_COMPANY_RE.match(line)
        date_only = bool(period and _PERIOD_RE.fullmatch(line.strip()))

        if date_only and current is not None and not current.get("start_date"):
            start, end, is_current = _dates_from_period(period)
            current["start_date"] = start
            current["end_date"] = end
            current["current"] = is_current
            continue

        if period and not date_only and (role_match or _looks_like_role_line(line)):
            flush()
            title, company = _split_role_company(line, period)
            start, end, is_current = _dates_from_period(period)
            current = _blank_job(title, company, start, end, is_current)
            continue

        if date_only:
            flush()
            start, end, is_current = _dates_from_period(period)
            current = _blank_job(None, None, start, end, is_current)
            continue

        if _absorb_title_or_company(current, bullets, line, role_match):
            continue

        if _looks_like_role_line(line) or role_match:
            flush()
            title = role_match.group(1).strip() if role_match else line
            company = role_match.group(2).strip() if role_match else None
            if not role_match and "," in line:
                left, right = line.split(",", 1)
                title, company = left.strip(), right.strip()
            current = _blank_job(title, company, None, None, False)
            continue

        if current is not None:
            cleaned = _strip_bullets(line)
            if cleaned and not re.fullmatch(r"\d{4}", cleaned):
                bullets.append(_clip(cleaned, 200))

    flush()
    return [job for job in jobs[:12] if job.get("title") or job.get("company")]


def _blank_job(
    title: str | None,
    company: str | None,
    start: str | None,
    end: str | None,
    is_current: bool,
) -> dict[str, str | bool | None]:
    return {
        "title": title,
        "company": company,
        "start_date": start,
        "end_date": end,
        "current": is_current,
        "highlights": None,
        "description": None,
    }


def _is_projects_heading(line: str) -> bool:
    return line.strip().lower().rstrip(":-") in {
        "projects",
        "personal projects",
        "selected projects",
        "key projects",
    }


def _join_wrapped_dates(lines: list[str]) -> list[str]:
    """Join a date wrapped onto the next line: '… – Jan' + '2023'."""
    out: list[str] = []
    index = 0
    month = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
    while index < len(lines):
        line = lines[index]
        if index + 1 < len(lines):
            nxt = lines[index + 1].strip()
            wraps = bool(re.search(rf"(?i)(?:[-–—]|{month})\s*$", line))
            nxt_is_date = bool(
                re.fullmatch(rf"(?i){month}\s+\d{{4}}|\d{{4}}|present|current|now", nxt)
            )
            if wraps and nxt_is_date:
                line = f"{line} {nxt}"
                index += 1
        out.append(line)
        index += 1
    return out


_PLACE_RE = re.compile(
    r"(?:[A-Z][A-Za-z]+(?:[\s\-][A-Z][A-Za-z]+){0,3})"
    r"(?:,\s*|\s+)?"
    r"(?:NSW|VIC|QLD|WA|SA|TAS|NT|ACT)?"
    r"(?:\s+\d{4})?"
)


def _looks_like_place(text: str) -> bool:
    cleaned = text.strip()
    if not cleaned or len(cleaned) > 40 or any(ch.isdigit() for ch in cleaned[:1]):
        return False
    if not _PLACE_RE.fullmatch(cleaned):
        return False
    # "Sydney NSW" / "Geelong" / "Footscray VIC 3011". A bare common word is not a place.
    if " " not in cleaned and not re.search(
        r"(?i)\b(NSW|VIC|QLD|WA|SA|TAS|NT|ACT)\b", cleaned
    ):
        return cleaned[:1].isupper() and cleaned[1:].islower()
    return True


def _split_dashed_role(
    line: str,
) -> tuple[str | None, str | None, str | None, str | None, bool] | None:
    """`Title — Company`, `Title — Company | City STATE`, or `Title – Company | dates`."""
    if not re.search(r"\s[–—-]\s", line):
        return None
    if _PERIOD_RE.fullmatch(line.strip()):
        return None
    title, rest = re.split(r"\s[–—-]\s", line, maxsplit=1)
    title = title.strip(" -–—")
    rest = rest.strip()
    if not title or not rest:
        return None
    start = end = None
    is_current = False
    if "|" in rest:
        company, right = (part.strip() for part in rest.split("|", 1))
        parsed_start, parsed_end, parsed_current = _parse_date_span(right)
        if parsed_start or parsed_end or parsed_current:
            start, end, is_current = parsed_start, parsed_end, parsed_current
        elif _looks_like_place(right):
            pass
        else:
            company = f"{company} | {right}".strip()
    else:
        # "Jan 2022 – Present" is a date range, not a company name.
        if re.fullmatch(r"(?i)present|current|now", rest) or _PERIOD_RE.search(rest):
            return None
        company = rest
    if not company or _PERIOD_RE.fullmatch(company):
        return None
    return title, company.strip(" -–—"), start, end, is_current


def _parse_pipe_role(
    line: str,
) -> tuple[str | None, str | None, str | None, str | None, bool] | None:
    """`Title – Company | Aug 2022 – Jan 2023` or `| 2024`."""
    if "|" not in line:
        return None
    left, right = line.split("|", 1)
    split = re.match(r"^(?P<title>.+?)\s+[–—-]\s+(?P<company>.+)$", left.strip())
    if split is None:
        return None
    start, end, is_current = _parse_date_span(right.strip())
    if start is None and end is None and not is_current:
        return None
    return (
        split.group("title").strip(),
        split.group("company").strip(" -–—"),
        start,
        end,
        is_current,
    )


def _parse_date_span(text: str) -> tuple[str | None, str | None, bool]:
    period = _PERIOD_RE.search(text)
    if period and _PERIOD_RE.fullmatch(text.strip()):
        return _dates_from_period(period)
    if re.fullmatch(r"\d{4}", text.strip()):
        return text.strip(), None, True
    if re.fullmatch(r"(?i)present|current|now", text.strip()):
        return None, None, True
    return None, None, False


def _dates_from_period(period: re.Match[str]) -> tuple[str | None, str | None, bool]:
    start = _soft_date(period.group(1))
    end_raw = period.group(2)
    if re.fullmatch(r"(?i)present|current|now", end_raw.strip()):
        return start, None, True
    return start, _soft_date(end_raw), False


def _parse_education(block: str) -> list[dict[str, str | None]]:
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    items: list[dict[str, str | None]] = []
    current: dict[str, str | None] | None = None

    def flush() -> None:
        nonlocal current
        if current and (current.get("qualification") or current.get("institution")):
            items.append(current)
            current = None

    for line in lines:
        if _is_heading(line):
            continue
        period = _PERIOD_RE.search(line)
        date_only = bool(period and _PERIOD_RE.fullmatch(line.strip()))
        if date_only and current is not None:
            current["start_date"] = _soft_date(period.group(1))
            current["end_date"] = _soft_date(period.group(2))
            continue
        if re.search(r"(?i)\bGPA\b", line):
            continue
        if (
            current is not None
            and not current.get("institution")
            and re.search(r"(?i)\b(tafe|university|college|school)\b", line)
            and not re.search(
                r"(?i)\b(bachelor|master|diploma|certificate|examination|\+2)\b",
                line,
            )
        ):
            current["institution"] = _clip(line, 160)
            continue
        if re.search(
            r"(?i)\b(bachelor|master|diploma|certificate|phd|degree|"
            r"higher secondary|secondary education|\+2|see|year\s+\d|high school)\b",
            line,
        ):
            flush()
            qualification, institution, start_date, end_date = _parse_education_entry(line)
            current = {
                "qualification": qualification,
                "institution": institution,
                "start_date": start_date,
                "end_date": end_date,
            }
            continue
        if current is not None:
            if period and not current.get("end_date"):
                current["start_date"] = _soft_date(period.group(1))
                current["end_date"] = _soft_date(period.group(2))
            elif not current.get("institution") and len(line) > 2 and not date_only:
                current["institution"] = _clip(line, 120)
            continue
        if re.search(r"(?i)\b(tafe|university|college|school)\b", line):
            flush()
            current = {
                "qualification": None,
                "institution": _clip(line, 120),
                "start_date": None,
                "end_date": None,
            }
    flush()
    return items[:10]


def _parse_education_entry(
    line: str,
) -> tuple[str, str | None, str | None, str | None]:
    """`Certificate III — Metro Skills College (2022)` or a comma-separated line."""
    text = line.strip()
    end_date = None
    trailing = re.search(r"\(([^)]+)\)\s*$", text)
    if trailing and not re.search(
        r"(?i)\b(disability|ageing|aging|support|community)\b", trailing.group(1)
    ):
        year = re.search(r"(19|20)\d{2}", trailing.group(1))
        if year:
            end_date = year.group(0)
        text = text[: trailing.start()].strip()
    if re.search(r"\s[–—-]\s", text):
        left, right = re.split(r"\s[–—-]\s", text, maxsplit=1)
        if re.search(
            r"(?i)\b(college|university|school|institute|academy|centre|center|hub|rto|education|training)\b",
            right,
        ):
            qualification = left.strip(" -–—,")
            institution = right.strip(" -–—,") or None
        else:
            qualification, institution = _split_qualification_line(text)
    else:
        qualification, institution = _split_qualification_line(text)
    period = _PERIOD_RE.search(text)
    start_date = _soft_date(period.group(1)) if period else None
    if end_date is None and period:
        end_raw = period.group(2)
        end_date = (
            None
            if re.fullmatch(r"(?i)present|current|now", end_raw.strip())
            else _soft_date(end_raw)
        )
    return qualification or line.strip(), institution, start_date, end_date


def _split_qualification_line(line: str) -> tuple[str, str | None]:
    text = _PERIOD_RE.sub("", line).strip(" -–—,|") or line.strip()
    if "," not in text:
        return text, None
    parts = [part.strip(" -–—") for part in text.split(",") if part.strip(" -–—")]
    institutions = [
        part
        for part in parts
        if re.search(
            r"(?i)\b(university|college|school|tafe|institute|academy)\b",
            part,
        )
    ]
    qualifications = [
        part
        for part in parts
        if part not in institutions and not re.fullmatch(r"\d{4}", part)
    ]
    if institutions and qualifications:
        return ", ".join(qualifications), ", ".join(institutions)
    return text, None


def _looks_like_role_line(line: str) -> bool:
    if len(line) < 4 or len(line) > 90:
        return False
    if line.lower().startswith(("responsible", "managed", "worked", "helped")):
        return False
    if _PERIOD_RE.fullmatch(line.strip()):
        return False
    if re.match(
        r"(?i)^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)",
        line,
    ) and _PERIOD_RE.search(line):
        return False
    return bool(re.match(r"^[A-Z]", line)) and not line.endswith(".")


def _split_role_company(
    line: str, period: re.Match[str]
) -> tuple[str | None, str | None]:
    without_period = _PERIOD_RE.sub("", line).strip(" -–—,|")
    role_match = _ROLE_AT_COMPANY_RE.match(without_period)
    if role_match:
        return role_match.group(1).strip(), role_match.group(2).strip()
    if " at " in without_period.lower():
        left, right = re.split(r"\s+at\s+", without_period, maxsplit=1, flags=re.I)
        return left.strip() or None, right.strip() or None
    if "," in without_period:
        left, right = without_period.split(",", 1)
        return left.strip() or None, right.strip() or None
    return without_period or None, None


def _soft_date(raw: str) -> str | None:
    text = raw.strip()
    if re.fullmatch(r"(?i)present|current|now", text):
        return "Present"
    # Prefer dd/mm/yyyy when full date; else keep Month YYYY / YYYY
    iso, _ = normalise_date(text)
    if iso:
        return iso
    # Month YYYY
    m = re.fullmatch(
        r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+(\d{4})",
        text,
        flags=re.I,
    )
    if m:
        return f"{m.group(1).title()} {m.group(2)}"
    if re.fullmatch(r"\d{4}", text):
        return text
    if re.fullmatch(r"\d{1,2}[\/\-]\d{4}", text):
        return text.replace("-", "/")
    return text


def _normalise_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 8:
        return None
    if digits.startswith("610") and len(digits) == 12:
        digits = "61" + digits[3:]
    if digits.startswith("61") and len(digits) == 11:
        rest = digits[2:]
        return f"+61 {rest[:3]} {rest[3:6]} {rest[6:]}"
    if digits.startswith("61") and len(digits) > 11:
        return f"+{digits}"
    if digits.startswith("0") and len(digits) == 10:
        return f"{digits[:4]} {digits[4:7]} {digits[7:]}"
    return raw.strip()


def _clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"
