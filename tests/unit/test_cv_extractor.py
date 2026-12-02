import json
from pathlib import Path

from app.classifiers.rules_classifier import classify_document
from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache, get_document_type

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "cv"


def test_registry_cv_fields():
    clear_registry_cache()
    spec = get_document_type("cv")
    assert spec is not None
    assert "work_experience" in spec.fields
    assert "education" in spec.fields
    assert "skills" in spec.fields
    assert spec.fields["full_name"].required is True


def test_cv_fixture_extracts_core_sections():
    clear_registry_cache()
    sample = json.loads((FIXTURES / "sample_01.json").read_text())
    expected = json.loads((FIXTURES / "sample_01.expected.json").read_text())
    classification = classify_document(sample["text"], sample.get("hinted_document_type"))
    assert classification["document_type"] == "cv"
    fields, _warnings, status, extras = extract_for_type(
        "cv", sample["text"], source_page=1
    )
    assert status in {"completed", "needs_review"}
    for key, value in expected["fields"].items():
        assert fields[key].value == value, f"{key}: {fields[key].value!r}"
    experience = fields["work_experience"].value
    education = fields["education"].value
    assert isinstance(experience, list) and len(experience) >= expected["work_experience_min"]
    assert isinstance(education, list) and len(education) >= expected["education_min"]
    assert experience[0].get("title")
    assert education[0].get("qualification")
    assert extras.get("emails") or fields["email"].value
    assert experience[0].get("current") is True


SAJAN_CV = """
Sajan Koirala
Email: sajankoi46@gmail.com
Phone: 9861816233

Professional Summary
Full-stack developer specializing in React and Node.js services.

Technical Skills
Frontend & UI Development: React, Next.js, TailwindCSS
Backend & API Design: Node.js, Express.js, REST APIs

Education
Bachelor of Information Technology (BIT)
IIMS College (UCSI University, Malaysia – Affiliated), Kathmandu
GPA: 3.0 / 4.0
Higher Secondary Education (+2 Science)
Kathmandu World School, Bhaktapur
GPA: 3.0 / 4.0
Secondary Education Examination (SEE)
Eureka High School, Kathmandu
GPA: 3.75 / 4.0

Professional Experience
React Native & Node.js Developer Intern – Amnil Technologies | 2024
● Developed mobile UI components for e-commerce apps using React Native
● Built and maintained REST APIs with Node.js

Junior Web Developer (HTML & CSS) – Encodes Technologies | Aug 2022 – Jan
2023
● Developed responsive websites using HTML5 and CSS3

Projects
Yatra Himalaya – Next.js Full-Stack Project
● Built a production-ready travel website
"""


def test_sajan_cv_splits_role_company_and_dates():
    clear_registry_cache()
    fields, _warnings, status, _extras = extract_for_type("cv", SAJAN_CV, source_page=1)
    assert fields["full_name"].value == "Sajan Koirala"
    assert fields["linkedin_url"].value is None
    assert fields["country"].value is None
    assert fields.get("state_or_territory") is None or fields["state_or_territory"].value is None
    location = fields["location"].value
    assert location is None or "geospatial" not in str(location).lower()

    jobs = fields["work_experience"].value
    assert isinstance(jobs, list)
    titles = [job.get("title") for job in jobs]
    assert "Yatra Himalaya – Next.js Full-Stack Project" not in titles
    assert all("Yatra" not in str(title) for title in titles)

    intern = jobs[0]
    assert intern["title"] == "React Native & Node.js Developer Intern"
    assert intern["company"] == "Amnil Technologies"
    assert intern["start_date"] == "2024"
    assert intern["end_date"] is None
    assert intern["current"] is True
    assert "<ul><li>Developed mobile UI" in str(intern["description"])
    assert str(intern["description"]).endswith("</ul>")
    summary = fields["professional_summary"].value
    assert isinstance(summary, str) and summary.startswith("<p>")
    assert "Full-stack developer" in summary

    junior = jobs[1]
    assert junior["company"] == "Encodes Technologies"
    assert junior["start_date"] == "Aug 2022"
    assert junior["end_date"] == "Jan 2023"
    assert junior["current"] is False

    education = fields["education"].value
    assert isinstance(education, list) and len(education) >= 3
    assert education[0]["qualification"].startswith("Bachelor of Information Technology")
    assert "IIMS College" in education[0]["institution"]
    assert "GPA" not in education[0]["institution"]
    skills = fields["skills"].value
    assert isinstance(skills, list)
    assert all(not str(item).startswith(("●", "•", "·")) for item in skills)
    assert "React" in skills
    assert "Next.js" in skills
    assert fields["languages"].value == ["English"]
    assert status in {"completed", "needs_review"}


def test_cv_layouts_from_common_templates():
    """Title/company, company/title, date-first, and headings glued to the body."""
    clear_registry_cache()

    title_then_company = """
Amelia Chen
amelia.chen@example.com
0412 111 222
Melbourne, VIC

PROFESSIONAL SUMMARY
Registered nurse with ward and community experience.

EXPERIENCE
Registered Nurse
Royal Melbourne Hospital
March 2021 – Present
• Delivered inpatient care
• Mentored graduate nurses

Assistant in Nursing
St Vincent's Hospital
June 2019 – February 2021
• Supported nursing staff
"""
    fields, _warnings, status, _extras = extract_for_type(
        "cv", title_then_company, source_page=1
    )
    assert fields["full_name"].value == "Amelia Chen"
    assert fields["email"].value == "amelia.chen@example.com"
    assert fields["phone"].value == "0412 111 222"
    assert fields["location"].value == "Melbourne, VIC"
    jobs = fields["work_experience"].value
    assert jobs[0]["title"] == "Registered Nurse"
    assert jobs[0]["company"] == "Royal Melbourne Hospital"
    assert jobs[0]["current"] is True
    assert jobs[0]["start_date"] == "Mar 2021"
    assert "<li>Delivered inpatient care</li>" in jobs[0]["description"]
    assert jobs[1]["title"] == "Assistant in Nursing"
    assert jobs[1]["company"] == "St Vincent's Hospital"
    assert jobs[1]["start_date"] == "Jun 2019"
    assert jobs[1]["end_date"] == "Feb 2021"
    assert status in {"completed", "needs_review"}

    company_then_title = """
Priya Shah
priya.shah@example.com
+977 9861816233

Employment History
Google LLC
Software Engineer
Jan 2020 – Dec 2022
• Built APIs
"""
    fields, _warnings, _status, _extras = extract_for_type(
        "cv", company_then_title, source_page=1
    )
    jobs = fields["work_experience"].value
    assert jobs[0]["company"] == "Google LLC"
    assert jobs[0]["title"] == "Software Engineer"
    assert jobs[0]["start_date"] == "Jan 2020"
    assert jobs[0]["end_date"] == "Dec 2022"
    assert jobs[0]["current"] is False
    assert fields["phone"].value

    date_first = """
Noah Brown
noah.brown@example.com

WORK EXPERIENCE
2021 – Present
Project Coordinator
Oxfam Australia
• Coordinated volunteers

VOLUNTEER EXPERIENCE
Mentor
Code Club
2019 - 2020
• Mentored students
"""
    fields, _warnings, _status, _extras = extract_for_type(
        "cv", date_first, source_page=1
    )
    jobs = fields["work_experience"].value
    assert jobs[0]["title"] == "Project Coordinator"
    assert jobs[0]["company"] == "Oxfam Australia"
    assert jobs[0]["start_date"] == "2021"
    assert jobs[0]["current"] is True
    assert jobs[1]["title"] == "Mentor"
    assert jobs[1]["company"] == "Code Club"
    assert jobs[1]["start_date"] == "2019"
    assert jobs[1]["end_date"] == "2020"

    inline = """
Jane Doe
jane.doe@example.com

Professional Summary Experienced support worker in disability services.

Work Experience
Support Worker – Helping Hand | Jan 2021 – Present
• Completed shift notes

Education
Bachelor of Nursing, University of Sydney, 2018 – 2021
"""
    fields, _warnings, _status, _extras = extract_for_type("cv", inline, source_page=1)
    assert "Experienced support worker" in fields["professional_summary"].value
    assert fields["professional_summary"].value.startswith("<p>")
    jobs = fields["work_experience"].value
    assert jobs[0]["title"] == "Support Worker"
    assert jobs[0]["company"] == "Helping Hand"
    assert jobs[0]["current"] is True
    education = fields["education"].value
    assert education[0]["qualification"] == "Bachelor of Nursing"
    assert education[0]["institution"] == "University of Sydney"
    assert education[0]["start_date"] == "2018"
    assert education[0]["end_date"] == "2021"


NDIS_COMPANIES = {
    "Amelia Brooks": ["Harbour Pathways Support", "Bright Days Community Services"],
    "Joshua Mensah": ["Oakview Residential Care"],
    "Priya Nair": ["Northside Inclusion Co-op", "Everyday Ability Network"],
    "Liam O'Connor": ["Geelong Neighbour Connect", "Bay Street Cafe"],
    "Fatima Hassan": ["Kindred Living Supports", "CareBridge at Home"],
    "Noah Williams": ["Mallee Support Services"],
}


def test_ndis_dataset_detects_company_names():
    clear_registry_cache()
    seen: set[str] = set()
    for sample_path in sorted(FIXTURES.glob("sample_*.json")):
        if sample_path.name.endswith(".expected.json"):
            continue
        sample = json.loads(sample_path.read_text())
        fields, _warnings, status, _extras = extract_for_type(
            "cv", sample["text"], source_page=1
        )
        name = fields["full_name"].value
        if name not in NDIS_COMPANIES:
            continue
        seen.add(name)
        jobs = fields["work_experience"].value
        assert [job["company"] for job in jobs] == NDIS_COMPANIES[name]
        assert all(job["title"] for job in jobs)
        assert fields["email"].value
        assert fields["phone"].value
        assert fields["location"].value
        assert fields["skills"].value
        assert fields["education"].value
        assert fields["certifications"].value
        assert "English" in fields["languages"].value
        assert status == "completed"
    assert seen == set(NDIS_COMPANIES)
