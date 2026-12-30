"""My resume as data: read it from a PDF, Word or text file, and write it as simple Markdown.

Reading a PDF is guesswork, because a PDF only says where letters sit on the page. The result is
therefore shown to me as Markdown to correct, and that corrected text is what everything else uses:

    # Name
    email | phone | links

    ## Projects
    ### Title | tools or organisation | dates | link
    - what I did
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from xml.etree import ElementTree

import pypdf

from career_buddy.text import fold

MAX_BYTES = 10 * 1024 * 1024
FILE_TYPES = ("pdf", "docx", "txt", "md")

# Section heading -> what kind of section it is. Compared without spaces, because small capitals in a
# PDF often come out as "E DUCATION".
_HEADINGS = {
    "summary": "summary, objective, profile, about, about me, career objective, professional summary",
    "experience": "experience, work experience, professional experience, internships, internship, "
    "internship experience, internships and training, employment, employment history, work history",
    "projects": "projects, project, academic projects, personal projects, key projects, selected projects, "
    "technical projects, projects and research, project work",
    "education": "education, academic details, academics, educational qualifications, academic background, "
    "education and coursework, academic qualifications",
    "skills": "skills, technical skills, skills and tools, core skills, tech stack, technologies, "
    "key skills, skill set, technical proficiency, skills summary, skills and interests",
    "certifications": "certifications, certificates, courses, courses and certifications, "
    "certifications and courses, licenses and certifications, training",
    "achievements": "achievements, awards, honours, honors, awards and honours, awards and achievements, "
    "accomplishments, achievements and awards, honors and awards",
    "other": "extracurricular activities, extracurriculars, activities, languages, interests, hobbies, "
    "positions of responsibility, position of responsibility, leadership, volunteering, coursework, "
    "relevant coursework, publications, references, additional information, leadership and activities",
}
_KIND_OF = {
    name.strip().replace(" ", ""): kind for kind, names in _HEADINGS.items() for name in names.split(",")
}
_PROPER_NAME = {
    name.strip().replace(" ", ""): name.strip().capitalize()
    for names in _HEADINGS.values()
    for name in names.split(",")
}
_MARKS = re.compile(r"(?i)^(?:c?gpa|percentage|score|grade|marks)\b")  # belongs under a degree
_ENTRY_KINDS = ("experience", "projects")  # sections made of titled entries with bullets

_BULLET = re.compile(r"^\s*(?:[•●▪■◦‣∙·❖➢➤✓*–—]|-(?=\s)|o(?=\s{1,3}[A-Z])|\uf0b7|\u27a2)\s*")
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_POINT = rf"(?:{_MONTH}\s*,?\s*'?\d{{2,4}}|\d{{1,2}}/\d{{4}}|(?:19|20)\d{{2}})"
_DATES = re.compile(
    rf"(?i)\(?\b(?:expected\s+)?{_POINT}(?:\s*(?:-|–|—|to)\s*(?:{_POINT}|present|now|current|ongoing|{_MONTH}))?\)?\s*$"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]*\w")
_PHONE = re.compile(r"(?<![\w/])\+?\d[\d\s()-]{8,15}\d(?!\w)")
_URL = re.compile(r"(?i)\b(?:https?://)?(?:www\.)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s|,]*)?")
_COLUMN_GAP = re.compile(r"\s{3,}|\t+|\s+[|•·]\s+|\s\|\s?")


# Joined letters that many fonts put into a PDF. Left alone, "profile" would not match "pro\ufb01le".
_LIGATURES = str.maketrans(
    {
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\u00a0": " ",
        "\u200b": "",
    }
)


class UnreadableResume(ValueError):
    """The file holds no text we can use. The message says what to do about it."""


@dataclass(frozen=True)
class Entry:
    """One job, project or degree."""

    title: str
    detail: str = ""  # tools, organisation, place
    dates: str = ""
    link: str = ""
    bullets: tuple[str, ...] = ()

    def text(self) -> str:
        return "\n".join([f"{self.title}, {self.detail}", *(f"- {bullet}" for bullet in self.bullets)])


@dataclass(frozen=True)
class Section:
    name: str
    kind: str
    lines: tuple[str, ...] = ()  # text that belongs to no entry: a summary, skill lists, awards
    entries: tuple[Entry, ...] = ()

    def text(self) -> str:
        return "\n".join([*(f"- {line}" for line in self.lines), *(entry.text() for entry in self.entries)])


@dataclass(frozen=True)
class Resume:
    name: str = ""
    contacts: tuple[str, ...] = ()
    sections: tuple[Section, ...] = field(default_factory=tuple)

    def of_kind(self, kind: str) -> list[Section]:
        return [section for section in self.sections if section.kind == kind]

    def with_section(self, old: Section, new: Section) -> Resume:
        return replace(self, sections=tuple(new if s is old else s for s in self.sections))


def heading_kind(line: str) -> str | None:
    """The kind of section a line opens, or None when it is not a heading."""
    if len(line) > 45:
        return None
    squashed = re.sub(r"[^a-z]", "", fold(line).replace("&", "and"))
    return _KIND_OF.get(squashed)


# --- Contact details -----------------------------------------------------------------------------


def contact(resume: Resume) -> dict[str, str]:
    """Email, phone and links found at the top of the resume."""
    text = " | ".join(resume.contacts)
    found: dict[str, str] = {}
    if email := _EMAIL.search(text):
        found["email"] = email.group()
    without_email = _EMAIL.sub(" ", text)
    for url in _URL.findall(without_email):
        address = url if url.lower().startswith("http") else f"https://{url}"
        low = address.lower()
        name = "linkedin" if "linkedin.com/" in low else "github" if "github.com/" in low else "website"
        found.setdefault(name, address.rstrip("/."))
    if phone := _PHONE.search(_URL.sub(" ", without_email)):
        found["phone"] = " ".join(phone.group().split())
    return found


_SCHOOL = re.compile(
    r"(?i)\b(?:universit\w+|institut\w+|college|school|academy|vidyapee?th\w*|II[IT]T?|NIT|BITS)\b"
)
_GRADE = re.compile(
    r"(?i)\b[CS]?GPA\b\W{0,3}(?:of\W+)?(\d{1,2}(?:\.\d{1,2})?)|(\d{1,2}\.\d{1,2})\s*(?:/\s*10\s*)?[CS]?GPA\b"
)


def studies(resume: Resume) -> dict[str, str]:
    """Degree, college, CGPA and last year of the newest degree, each only when the resume states it."""
    entries = [entry for section in resume.of_kind("education") for entry in section.entries]
    if not entries:
        return {}
    entry = entries[0]
    found = {}
    parts = [part.strip() for part in f"{entry.title}, {entry.detail}".split(",") if part.strip()]
    if school := next((part for part in parts if _SCHOOL.search(part)), None):
        found["university"] = school
    # Some resumes put the college in the title and the degree beside it.
    title_is_school = bool(school) and school in entry.title
    if degree := (entry.detail.strip() if title_is_school else entry.title):
        found["degree"] = degree
    if grade := _GRADE.search(entry.text()):
        found["cgpa"] = grade.group(1) or grade.group(2)
    years = re.findall(r"\b20\d\d\b", entry.dates)
    # "2025 - Present" states when it began, not when it ends.
    if years and (len(years) > 1 or re.search(r"(?i)expected|graduat", entry.dates)):
        found["graduation"] = years[-1]
    return found


# --- Markdown ------------------------------------------------------------------------------------


def _entry_heading(parts: Iterable[str]) -> Entry:
    """Sort the pieces of a heading into title, dates, link and the rest."""
    title, dates, link, rest = "", "", "", []
    for part in (piece.strip(" ,|") for piece in parts):
        if not part:
            continue
        if not title:
            # "Data pipeline  Jan 2026" in one piece: the dates come off the end.
            found = _DATES.search(part)
            if found and found.start() > 3:
                dates, part = found.group().strip(" ()"), part[: found.start()].strip(" ,|(-–")
            title = part
        elif (found := _DATES.search(part)) and not dates:
            dates = found.group().strip(" ()")
            if left := part[: found.start()].strip(" ,|(-–"):
                rest.append(left)
        elif not link and re.fullmatch(r"(?i)https?://\S+", part):
            link = part
        else:
            rest.append(part)
    return Entry(title, ", ".join(rest), dates, link)


def from_markdown(text: str) -> Resume:
    """Read the simple Markdown described at the top of this file."""
    name, contacts = "", []
    sections: list[dict] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("### ") and sections:
            sections[-1]["entries"].append([_entry_heading(line[4:].split(" | ")), []])
        elif line.startswith("## "):
            title = line[3:].strip()
            sections.append(
                {"name": title, "kind": heading_kind(title) or "other", "lines": [], "entries": []}
            )
        elif line.startswith("# ") and not name:
            name = line[2:].strip()
        else:
            words = re.sub(r"^[-*•]\s+", "", line)
            if not sections:
                contacts += [part.strip() for part in words.split("|") if part.strip()]
            elif sections[-1]["entries"]:
                sections[-1]["entries"][-1][1].append(words)
            else:
                sections[-1]["lines"].append(words)
    return Resume(
        name,
        tuple(contacts),
        tuple(
            Section(
                s["name"],
                s["kind"],
                tuple(s["lines"]),
                tuple(replace(entry, bullets=tuple(bullets)) for entry, bullets in s["entries"]),
            )
            for s in sections
        ),
    )


def to_markdown(resume: Resume) -> str:
    out = [f"# {resume.name}", " | ".join(resume.contacts), ""]
    for section in resume.sections:
        out.append(f"## {section.name}")
        plain = section.kind == "summary"
        out += [line if plain else f"- {line}" for line in section.lines]
        for entry in section.entries:
            out.append(
                "### " + " | ".join(p for p in (entry.title, entry.detail, entry.dates, entry.link) if p)
            )
            out += [f"- {bullet}" for bullet in entry.bullets]
        out.append("")
    return "\n".join(out).strip() + "\n"


# --- Files ---------------------------------------------------------------------------------------


def _pdf_lines(content: bytes) -> tuple[list[str], list[str]]:
    """(lines of text, addresses behind clickable words)."""
    try:
        reader = pypdf.PdfReader(io.BytesIO(content))
        if reader.is_encrypted and not reader.decrypt(""):
            raise UnreadableResume("This PDF needs a password. Save a copy without one and upload that.")
        pages = list(reader.pages)
        text = "\n".join(page.extract_text(extraction_mode="layout") or "" for page in pages)
        links = []
        for page in pages:
            for item in page.get("/Annots") or []:
                action = item.get_object().get("/A")
                uri = action.get_object().get("/URI") if action else None
                if uri:
                    links.append(str(uri))
    except UnreadableResume:
        raise
    except Exception as exc:  # pypdf raises many different errors on a damaged file
        raise UnreadableResume(f"This PDF could not be read ({type(exc).__name__}).") from exc
    return text.splitlines(), links


_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_lines(content: bytes) -> tuple[list[str], list[str]]:
    """A Word file is a zip with the text in one XML file, so no extra library is needed."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if archive.getinfo("word/document.xml").file_size > MAX_BYTES * 3:
                raise UnreadableResume("This Word file is too large to be a resume.")
            body = ElementTree.fromstring(archive.read("word/document.xml"))  # noqa: S314 - my own file
            names = archive.namelist()
            rels = (
                archive.read("word/_rels/document.xml.rels")
                if "word/_rels/document.xml.rels" in names
                else b""
            )
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise UnreadableResume("This does not look like a Word .docx file.") from exc
    lines = []
    for paragraph in body.iter(f"{_WORD}p"):
        pieces = []
        for node in paragraph.iter():
            if node.tag == f"{_WORD}t":
                pieces.append(node.text or "")
            elif node.tag == f"{_WORD}tab":
                pieces.append("\t")
            elif node.tag == f"{_WORD}br":
                pieces.append("\n")
        bullet = paragraph.find(f"{_WORD}pPr/{_WORD}numPr") is not None
        lines += [("• " if bullet else "") + line for line in "".join(pieces).split("\n")]
    links = re.findall(r'Target="(https?://[^"]+|mailto:[^"]+)"', rels.decode("utf-8", "ignore"))
    return lines, links


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _is_continuation(line: str, previous: str, widest: int) -> bool:
    """Whether a line without a bullet carries on the bullet above it."""
    if _DATES.search(line) or len(_COLUMN_GAP.split(line)) > 1:
        return False
    if line[:1].islower() or previous.endswith((",", "-", " and", " the", " of", " with", " to")):
        return True
    return len(previous) > 0.8 * widest and not previous.endswith((".", "!", ";"))


def from_lines(lines: Iterable[str], links: Iterable[str] = ()) -> Resume:
    """Guess the structure of plain text: name, contacts, sections, entries and bullets."""
    lines = [line.translate(_LIGATURES).rstrip() for line in lines]
    lines = [line for line in lines if line.strip()]
    widest = max((len(line.strip()) for line in lines), default=0)
    # Some programs draw bullets as shapes, so the text has none. Indented lines are the bullets then.
    drawn_bullets = not any(_BULLET.match(line) for line in lines)
    margin = min((_indent(line) for line in lines), default=0)
    name, contacts = "", []
    sections: list[dict] = []
    previous, after_bullet = "", False
    for raw in lines:
        line = raw.strip()
        kind = heading_kind(line)
        if kind:
            title = " ".join(line.strip(" :_-–").split())
            if title.isupper():
                title = _PROPER_NAME[re.sub(r"[^a-z]", "", fold(line).replace("&", "and"))]
            sections.append({"name": title, "kind": kind, "lines": [], "entries": []})
            previous, after_bullet = "", False
            continue
        if not sections:
            if not name and not _EMAIL.search(line) and not re.search(r"\d{4}", line):
                name = " ".join(line.split())
            else:
                contacts += [
                    part.strip(" ,|") for part in _COLUMN_GAP.split(line) if part and part.strip(" ,|")
                ]
            continue
        section = sections[-1]
        bullet = _BULLET.match(raw)
        words = " ".join(raw[bullet.end() :].split()) if bullet else " ".join(line.split())
        if drawn_bullets and _indent(raw) >= margin + 2 and not _DATES.search(line):
            bullet = not (after_bullet and _is_continuation(line, previous, widest))
        if section["kind"] == "education" and section["entries"] and _MARKS.match(words):
            bullet = True
        target = section["entries"][-1][1] if section["entries"] else section["lines"]
        if bullet:
            target.append(words)
            after_bullet = True
        elif after_bullet and target and _is_continuation(line, previous, widest):
            joined = target[-1]
            target[-1] = joined[:-1] + words if re.search(r"[a-z]-$", joined) else f"{joined} {words}"
        elif section["kind"] in _ENTRY_KINDS or section["kind"] == "education":
            parts = [part for part in _COLUMN_GAP.split(line) if part and part.strip()]
            entries = section["entries"]
            if (
                entries
                and not entries[-1][1]
                and (section["kind"] != "education" or not entries[-1][0].detail)
            ):
                # A second line before any bullet says where or with what.
                head = entries[-1][0]
                extra = _entry_heading(["x", *parts])
                detail = ", ".join(part for part in (head.detail, extra.detail) if part)
                entries[-1][0] = replace(
                    head, detail=detail, dates=head.dates or extra.dates, link=head.link or extra.link
                )
            else:
                entries.append([_entry_heading(parts), []])
            after_bullet = False
        elif (section["lines"] and section["kind"] == "summary") or (
            section["lines"]
            and section["kind"] == "skills"
            and ":" not in words
            and ":" in section["lines"][-1]
        ):
            section["lines"][-1] += f" {words}"
        else:
            section["lines"].append(words)
            after_bullet = False
        previous = line
    if not sections:
        raise UnreadableResume(
            "No headings such as Education, Projects or Skills were found. If this is a scan or an image, "
            "export the resume again from Word, Google Docs or LaTeX, or paste its text."
        )
    contacts = _joined(contacts)
    links = _useful_links(links, contacts)
    # "LinkedIn" as a word is replaced by the address it was linked to.
    contacts = [c for c in contacts if not any(f"{fold(c)}.com" in link.lower() for link in links)] + links
    return Resume(
        name,
        tuple(contacts),
        tuple(
            Section(
                s["name"],
                s["kind"],
                tuple(s["lines"]),
                tuple(replace(entry, bullets=tuple(bullets)) for entry, bullets in s["entries"]),
            )
            for s in sections
        ),
    )


def _joined(contacts: list[str]) -> list[str]:
    """Put back together an address that was broken at the end of a line."""
    whole: list[str] = []
    for part in contacts:
        if whole and re.search(r"(?i)\.(?:com|in)/\S*[-/]$", whole[-1]) and re.fullmatch(r"[\w-]+/?", part):
            whole[-1] += part
        else:
            whole.append(part)
    return whole


def _useful_links(links: Iterable[str], contacts: list[str]) -> list[str]:
    """Profile addresses hidden behind words such as "GitHub", which the text alone does not show."""
    known = " ".join(contacts).lower()
    found = []
    for link in links:
        address = link.removeprefix("mailto:").rstrip("/")
        profile = re.fullmatch(
            r"(?i)https?://(?:www\.)?(?:github\.com/[\w-]+|linkedin\.com/in/[\w%-]+)", address
        )
        if not profile and not _EMAIL.fullmatch(address):
            continue
        if re.sub(r"(?i)^https?://(?:www\.)?", "", address).lower() not in known and address not in found:
            found.append(address)
    return found


def read_file(name: str, content: bytes) -> Resume:
    """Read an uploaded resume. Raises `UnreadableResume` with advice when it cannot."""
    if len(content) > MAX_BYTES:
        raise UnreadableResume("This file is larger than 10 MB. Export a smaller copy.")
    ending = name.rsplit(".", 1)[-1].lower()
    if ending == "pdf":
        lines, links = _pdf_lines(content)
        if len("".join(lines).strip()) < 80:
            raise UnreadableResume(
                "This PDF holds almost no text, so it is probably a scan or an image. Export the resume "
                "again from Word, Google Docs or LaTeX."
            )
        return from_lines(lines, links)
    if ending == "docx":
        return from_lines(*_docx_lines(content))
    if ending in ("txt", "md"):
        text = content.decode("utf-8-sig", errors="replace")
        return from_markdown(text) if re.search(r"(?m)^## ", text) else from_lines(text.splitlines())
    raise UnreadableResume("Upload a PDF, Word (.docx) or text file.")
