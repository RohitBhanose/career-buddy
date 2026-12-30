"""Reading a resume from text, Word and PDF, and writing it back."""

from __future__ import annotations

import io
import zipfile

import pytest
from made_up_me import RESUME

from career_buddy.me import resume

PLAIN = """RAVI SAMPLE
Pune | ravi@example.org | +91-90000 00000 | LinkedIn | GitHub
OBJECTIVE
Second-year student who likes data, looking for an internship where I can
work on real pipelines.
E DUCATION
B.E. Information Science                                   2025 – 2029
Sample College of Engineering, Pune
CGPA: 8.1
TECHNICAL SKILLS
Languages: Python, C, SQL, JavaScript, HTML,
CSS
PROJECTS
Expense Tracker | React, Node.js, MongoDB                  Feb 2026 – Apr 2026
• Built a web app where a family can record shared expenses and see who owes
  whom at the end of the month
• Added sign-in with hashed passwords
Movie Finder
Python, Flask
– Recommends \ufb01lms from an open data set.
"""
LINKS = [
    "https://github.com/ravi-sample",
    "https://github.com/ravi-sample/x",
    "https://www.linkedin.com/in/ravi-s/",
]


def test_markdown_survives_a_round_trip():
    once = resume.from_markdown(RESUME)
    assert resume.from_markdown(resume.to_markdown(once)) == once
    assert [s.kind for s in once.sections] == [
        "education",
        "skills",
        "experience",
        "projects",
        "achievements",
    ]
    bus = once.of_kind("projects")[0].entries[1]
    assert (bus.title, bus.detail, bus.dates) == ("Bus Delay Explorer", "Python, Pandas, SQL", "Mar 2026")


def test_contact_details_are_found():
    found = resume.contact(resume.from_markdown(RESUME))
    assert found == {
        "email": "asha.testperson@example.com",
        "phone": "+91 98765 43210",
        "github": "https://github.com/asha-testperson",
        "linkedin": "https://linkedin.com/in/asha-testperson",
    }


def test_plain_text_becomes_sections_entries_and_bullets():
    read = resume.from_lines(PLAIN.splitlines(), LINKS)
    assert read.name == "RAVI SAMPLE"
    assert [s.name for s in read.sections] == ["Objective", "Education", "Technical skills", "Projects"]
    assert read.sections[0].lines[0].endswith("where I can work on real pipelines.")
    degree = read.sections[1].entries[0]
    assert (degree.title, degree.dates, degree.bullets) == (
        "B.E. Information Science",
        "2025 – 2029",
        ("CGPA: 8.1",),
    )
    assert read.sections[2].lines == ("Languages: Python, C, SQL, JavaScript, HTML, CSS",)
    tracker, movies = read.sections[3].entries
    assert tracker.detail == "React, Node.js, MongoDB"
    assert tracker.bullets[0].endswith("see who owes whom at the end of the month")
    assert len(tracker.bullets) == 2
    assert (movies.detail, movies.bullets) == ("Python, Flask", ("Recommends films from an open data set.",))


def test_my_studies_are_read_only_when_the_resume_states_them():
    assert resume.studies(resume.from_markdown(RESUME)) == {
        "university": "Example Institute of Technology",
        "degree": "B.Tech Computer Science (AI and Data Science)",
        "cgpa": "8.4",
        "graduation": "2029",
    }
    turned = "# A B\n\n## Education\n### Example College, Pune | B.Sc Physics | 2025 - Present\n- Final marks later\n"
    assert resume.studies(resume.from_markdown(turned)) == {
        "university": "Example College",
        "degree": "B.Sc Physics",
    }
    assert resume.studies(resume.from_markdown("# A B\n\n## Skills\n- Python\n")) == {}


def test_a_linked_word_is_replaced_by_its_address_but_a_project_link_is_not_a_contact():
    contacts = resume.from_lines(PLAIN.splitlines(), LINKS).contacts
    assert "GitHub" not in contacts and "https://github.com/ravi-sample" in contacts
    assert "https://github.com/ravi-sample/x" not in contacts


def test_indented_lines_are_bullets_when_the_marks_were_drawn():
    lines = ["Asha", "a@example.com", "Projects", "Chess Clock      Jan 2026", "   Built it in Java", "   Drew the screens",
             "Fines        Aug 2025", "   Counted fines"]  # fmt: skip
    first, second = resume.from_lines(lines).sections[0].entries
    assert first.bullets == ("Built it in Java", "Drew the screens")
    assert (second.title, second.bullets) == ("Fines", ("Counted fines",))


def word_file(paragraphs: list[tuple[str, bool]]) -> bytes:
    space = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        f"<w:p>{'<w:pPr><w:numPr/></w:pPr>' if bullet else ''}<w:r><w:t>{text}</w:t></w:r></w:p>"
        for text, bullet in paragraphs
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(
            "word/document.xml", f'<w:document xmlns:w="{space}"><w:body>{body}</w:body></w:document>'
        )
        archive.writestr(
            "word/_rels/document.xml.rels", '<R><r Target="https://github.com/asha-testperson"/></R>'
        )
    return out.getvalue()


def test_a_word_file_is_read():
    content = word_file([("Asha Testperson", False), ("asha@example.com", False), ("Projects", False),
                         ("Chess Clock", False), ("Built it in Java", True)])  # fmt: skip
    read = resume.read_file("cv.docx", content)
    assert read.name == "Asha Testperson"
    assert read.contacts == ("asha@example.com", "https://github.com/asha-testperson")
    assert read.sections[0].entries[0].bullets == ("Built it in Java",)


@pytest.mark.parametrize(
    ("name", "content", "advice"),
    [
        ("cv.pdf", b"not a pdf", "could not be read"),
        ("cv.docx", b"not a zip", "does not look like a Word"),
        ("cv.png", b"\x89PNG", "Upload a PDF, Word"),
        ("cv.txt", b"just a few words", "No headings"),
        ("cv.pdf", b"x" * (resume.MAX_BYTES + 1), "larger than 10 MB"),
    ],
)
def test_an_unusable_file_says_what_to_do(name, content, advice):
    with pytest.raises(resume.UnreadableResume, match=advice):
        resume.read_file(name, content)
