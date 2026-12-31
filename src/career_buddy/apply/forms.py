"""What an application form asks, where it lives, and which answers I have already given.

Greenhouse publishes each form's questions through its official job board API, so those are shown to
me before I approve anything. Other systems publish no questions; their forms are read in the browser
after I approve, and anything I have not answered waits for me there.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any
from urllib.parse import parse_qs, urlsplit

from career_buddy import config
from career_buddy.http import FetchError, PoliteClient
from career_buddy.me import vault
from career_buddy.sources.boards import board_name
from career_buddy.text import fold, html_to_text, safe_url

DETAILS, ANSWERS = "details.json", "answers.json"
CONTACT_FIELDS = {
    "name": "Full name",
    "email": "Email",
    "phone": "Phone",
    "city": "City",
    "country": "Country",
    "linkedin": "LinkedIn",
    "github": "GitHub",
    "website": "Website or portfolio",
}
EDUCATION_FIELDS = {
    "university": "College or university",
    "degree": "Degree",
    "graduation": "Graduation year",
    "cgpa": "CGPA or percentage so far",
    "class12_school": "Class 12 or diploma: school or college",
    "class12_marks": "Class 12 or diploma: marks",
    "class12_year": "Class 12 or diploma: year",
    "class10_school": "Class 10: school",
    "class10_marks": "Class 10: marks",
    "class10_year": "Class 10: year",
    "other_degree": "Another degree you have",
}
DETAIL_FIELDS = CONTACT_FIELDS | EDUCATION_FIELDS
_MARKS = re.compile(r"(\d{1,3}(?:\.\d{1,2})?)\s*(%|percent|/\s*10|cgpa)?", re.IGNORECASE)
# Sites whose rules forbid automation, or that this project does not touch. I apply there by hand.
HANDS_OFF = (
    "linkedin.com",
    "naukri.com",
    "internshala.com",
    "indeed.com",
    "glassdoor.com",
    "glassdoor.co.in",
)

# Only I can answer these. They are never filled in from memory.
_AGREEMENT = re.compile(
    r"(?i)\b(?:i (?:agree|consent|acknowledge|certify|confirm|understand|accept)|agree(?:ment)?|consent|"
    r"acknowledg\w+|arbitrat\w+|privacy (?:policy|notice)|polic(?:y|ies)|terms|certif(?:y|ication that)|declar\w+|"
    r"confidential\w*|gdpr)\b"
)
_IDENTITY = re.compile(
    r"(?i)\b(?:gender|sex|race|racial|ethnic\w*|disabilit\w+|veteran|sexual orientation|religion|pronouns?|"
    r"caste|marital|date of birth|age|transgender|lgbt\w*)\b"
)
_TWELVE = r"(?:class )?(?:12th|12|xii|xiith|hsc|intermediate)(?: (?:standard|std|class|grade))?"
_TEN = r"(?:class )?(?:10th|10|x|xth|ssc|sslc|matriculation)(?: (?:standard|std|class|grade))?"
_MARKS_WORD = r"(?:marks|percentage|percent|score|aggregate|%)(?: ?\(?%\)?)?"
# (what a question must look like, the detail that answers it)
_KNOWN = (
    (r"^(?:legal |your |preferred )?first name$|^given name$", "first_name"),
    (r"^(?:legal |your )?(?:last|family) name$|^surname$", "last_name"),
    (r"^(?:your |legal )?(?:full )?name$|^full legal name$|^candidate name$", "name"),
    (r"^(?:your )?e-?mail(?: address| id)?$", "email"),
    (r"^(?:your )?(?:phone|mobile|contact)(?: number| no)?$|^phone$", "phone"),
    (r"^(?:your )?linked ?in(?: profile| url| profile url| profile link)?$", "linkedin"),
    (r"^(?:your )?git ?hub(?: profile| url| profile url| username| link)?$", "github"),
    (r"^(?:personal )?(?:website|portfolio)(?: url| link)?$|^portfolio(?: or |/| & )website$|^other website$", "website"),
    (r"^(?:current |your )?(?:location|city)(?: \(city\))?$|^(?:current )?city$|^where are you (?:currently )?(?:based|located)$", "city"),
    (r"^(?:current )?country(?: of residence)?$", "country"),
    (r"^(?:name of )?(?:school|college|university|institute)(?: name)?$|^college or university$", "university"),
    (r"^(?:current )?degree(?: name)?$", "degree"),
    (r"^(?:current |overall |your )?c?gpa(?: ?/ ?c?gpa)?(?: score)?$", "cgpa"),
    (r"^(?:current |overall |your )?(?:c?gpa(?: ?/ ?| or )percentage|percentage(?: ?/ ?| or )c?gpa)$", "marks"),
    (rf"^{_TWELVE} {_MARKS_WORD}$|^{_MARKS_WORD} (?:in|of) {_TWELVE}$", "class12_marks"),
    (rf"^{_TEN} {_MARKS_WORD}$|^{_MARKS_WORD} (?:in|of) {_TEN}$", "class10_marks"),
    (rf"^{_TWELVE} (?:passing year|year of passing|year)$|^year of passing {_TWELVE}$", "class12_year"),
    (rf"^{_TEN} (?:passing year|year of passing|year)$|^year of passing {_TEN}$", "class10_year"),
    (r"^(?:expected )?(?:graduation year|year of graduation|graduation batch|passing year|year of passing)$", "graduation"),
)  # fmt: skip


@dataclass(frozen=True)
class Question:
    key: str  # the field's name in the form
    label: str
    kind: str  # text, long, choice, choices or file
    required: bool
    options: tuple[str, ...] = ()
    only_me: bool = False  # an agreement, or a question about who I am
    note: str = ""  # the text under the question, such as the agreement itself

    @property
    def reusable(self) -> bool:
        return not self.only_me and self.kind != "file"


@dataclass(frozen=True)
class Destination:
    """Where one application is made, and how far the helper may go there."""

    system: str  # greenhouse, lever, ashby, other or by_hand
    url: str  # the page the helper opens
    token: str = ""
    posting: str = ""  # the posting's id, which must be in the address before anything is sent
    hosts: tuple[str, ...] = ()

    @property
    def can_send(self) -> bool:
        """Whether the helper may press the send button, once I approved and nothing is left open.

        Not on Ashby: its form could not be read when this was built, so it is unproven there.
        """
        return self.fills_itself and may_press_send()

    @property
    def fills_itself(self) -> bool:
        """Whether the helper knows this system's forms well enough to fill one in without being asked."""
        return self.system in ("greenhouse", "lever")

    def is_form(self, url: str) -> bool:
        """True only on this posting's own form, never on a page it links or redirects to."""
        parts = urlsplit(url)
        return bool(
            self.fills_itself
            and parts.scheme == "https"
            and parts.hostname in self.hosts
            and self.posting in url
        )


def may_press_send() -> bool:
    """The `apply.press_send` setting. Without it the answer is no: sending cannot be taken back."""
    return config.settings().get("apply", {}).get("press_send") is True


def host_matches(url: str, names: tuple[str, ...]) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == name or host.endswith(f".{name}") for name in names)


def destination(job: dict[str, Any]) -> Destination:
    """Recognise the application system behind a stored posting."""
    url = safe_url(job.get("url")) or ""
    parts = urlsplit(url)
    host, path = (parts.hostname or "").lower(), [p for p in parts.path.split("/") if p]
    if not url or host_matches(url, HANDS_OFF):
        return Destination("by_hand", url)
    if host in ("job-boards.greenhouse.io", "boards.greenhouse.io"):
        if len(path) >= 3 and path[1] == "jobs" and path[2].isdigit():
            return _greenhouse(path[0], path[2])
        query = parse_qs(parts.query)
        if query.get("for") and query.get("token"):
            return _greenhouse(query["for"][0], query["token"][0])
    if job.get("source") == "greenhouse" and job.get("feed_id") and job.get("source_job_id"):
        return _greenhouse(
            board_name(job["feed_id"]), str(job["source_job_id"])
        )  # shown on the company's own site
    if host in ("jobs.lever.co", "jobs.eu.lever.co") and len(path) >= 2:
        return Destination("lever", f"https://{host}/{path[0]}/{path[1]}/apply", path[0], path[1], (host,))
    if host == "jobs.ashbyhq.com" and len(path) >= 2:
        return Destination(
            "ashby", f"https://{host}/{path[0]}/{path[1]}/application", path[0], path[1], (host,)
        )
    return Destination("other", url)


def _greenhouse(token: str, posting: str) -> Destination:
    # The embed address shows the plain form even for companies that show jobs on their own site.
    return Destination(
        "greenhouse",
        f"https://job-boards.greenhouse.io/embed/job_app?for={token}&token={posting}",
        token,
        posting,
        ("job-boards.greenhouse.io", "boards.greenhouse.io"),
    )


# --- Questions -----------------------------------------------------------------------------------

_KINDS = {
    "input_text": "text",
    "textarea": "long",
    "input_file": "file",
    "multi_value_single_select": "choice",
    "multi_value_multi_select": "choices",
}


def only_me(label: str) -> bool:
    return bool(_AGREEMENT.search(label) or _IDENTITY.search(label))


def greenhouse_questions(place: Destination, client: PoliteClient | None = None) -> list[Question] | None:
    """Every question on the form, or None when Greenhouse did not answer."""
    client = client or PoliteClient()
    url = f"https://boards-api.greenhouse.io/v1/boards/{place.token}/jobs/{place.posting}"
    try:
        posting = client.get_json(url, params={"questions": "true"}, attempts=2)
    except FetchError:
        return None
    found = []
    for item in [*(posting.get("questions") or []), *(posting.get("location_questions") or [])]:
        fields = [f for f in item.get("fields") or [] if f.get("type") in _KINDS]
        if not fields:
            continue
        # "Resume/CV" offers a file or pasted text; the file comes first and one is enough.
        field = fields[0]
        label = " ".join(html_to_text(item.get("label")).split())
        options = tuple(" ".join(str(value.get("label", "")).split()) for value in field.get("values") or [])
        kind = _KINDS[field["type"]]
        note = html_to_text(item.get("description"))
        single = kind in ("choice", "choices") and len(options) == 1  # a box to tick is an agreement
        found.append(
            Question(
                field["name"],
                label,
                kind,
                bool(item.get("required")),
                options,
                single or only_me(label),
                note,
            )
        )
    # Voluntary in most forms, required in some, and never anyone's business but mine to answer.
    for item in (posting.get("demographic_questions") or {}).get("questions") or []:
        options = tuple(" ".join(str(o.get("label", "")).split()) for o in item.get("answer_options") or [])
        kind = "choices" if item.get("type") == "multi_value_multi_select" else "choice"
        label = " ".join(html_to_text(item.get("label")).split())
        found.append(Question(str(item["id"]), label, kind, bool(item.get("required")), options, True))
    return found


def basic_questions() -> list[Question]:
    """What nearly every form asks, shown when a system does not publish its questions."""
    return [
        Question("name", "Full name", "text", True),
        Question("email", "Email", "text", True),
        Question("phone", "Phone", "text", True),
        Question("city", "Location", "text", False),
        Question("linkedin", "LinkedIn", "text", False),
        Question("github", "GitHub", "text", False),
        Question("website", "Website", "text", False),
        Question("resume", "Resume", "file", True),
    ]


def to_dict(question: Question) -> dict[str, Any]:
    return asdict(question)


def from_dict(row: dict[str, Any]) -> Question:
    return Question(**(row | {"options": tuple(row["options"])}))


# --- My answers ----------------------------------------------------------------------------------


def normalise(label: str) -> str:
    """A question without stars, brackets such as "(optional)", and punctuation."""
    text = re.sub(r"\((?:optional|required|if any|if applicable)\)|[*✱:?]", " ", fold(label))
    return " ".join(text.split()).strip(" .-")


def details() -> dict[str, str]:
    return vault.read_json(DETAILS, {})


def save_details(values: dict[str, str]) -> None:
    vault.write_json(
        DETAILS, {k: " ".join(values.get(k, "").split()) for k in DETAIL_FIELDS if values.get(k, "").strip()}
    )


def marks(text: str) -> str:
    """ "84 %" as "84%", and "8.4/10" as "8.4". Raises ValueError for what cannot be a mark."""
    found = _MARKS.fullmatch(text.strip())
    number, unit = (float(found.group(1)), (found.group(2) or "").lower()) if found else (0.0, "")
    percent = unit in ("%", "percent") or (not unit and number > 10)
    if not 0 < number <= (100 if percent else 10):
        raise ValueError(
            f"{text.strip()!r} is not a mark. Write a CGPA such as 8.4 or a percentage such as 84%."
        )
    return f"{found.group(1)}%" if percent else found.group(1)


def save_education(values: dict[str, str], today: date) -> None:
    """Check and keep what I typed about my education. My other details stay as they are."""
    checked = {key: value.strip() for key, value in values.items()}
    for key in ("cgpa", "class12_marks", "class10_marks"):
        if checked.get(key):
            checked[key] = marks(checked[key])
    for key in ("class12_year", "class10_year"):
        year = checked.get(key)
        if year and not (re.fullmatch(r"\d{4}", year) and today.year - 60 <= int(year) <= today.year):
            raise ValueError(f"{year!r} is not a year in which you can have finished school.")
    school = [int(checked[key]) for key in ("class10_year", "class12_year") if checked.get(key)]
    if len(school) == 2 and school[0] >= school[1]:
        raise ValueError("Class 12 comes after class 10. Check the two years.")
    save_details(details() | checked)


def saved_answers() -> dict[str, dict[str, str]]:
    """Question (normalised) -> {"label": as asked, "answer": mine}."""
    return vault.read_json(ANSWERS, {})


def remember(question: Question, answer: str) -> None:
    """Keep an answer for the next form that asks the same. Agreements are never kept."""
    if question.reusable and answer.strip():
        kept = saved_answers()
        kept[normalise(question.label)] = {"label": question.label, "answer": answer.strip()}
        vault.write_json(ANSWERS, kept)


def forget(key: str) -> None:
    kept = saved_answers()
    kept.pop(key, None)
    vault.write_json(ANSWERS, kept)


def known_answer(question: Question, mine: dict[str, str], saved: dict[str, dict[str, str]]) -> str:
    """My answer when I have already given it, else "". Never a guess, never for `only_me` questions."""
    if not question.reusable or only_me(question.label):
        return ""
    asked = normalise(question.label)
    answer = detail_answer(detail_asked(asked), mine) or saved.get(asked, {}).get("answer", "")
    if question.kind in ("choice", "choices"):
        return next((option for option in question.options if fold(option) == fold(answer)), "")
    return answer


def detail_asked(asked: str) -> str:
    """The detail a normalised question asks for, else ""."""
    return next((field for pattern, field in _KNOWN if re.search(pattern, asked)), "")


def detail_answer(field: str, mine: dict[str, str]) -> str:
    if field == "first_name":
        return mine.get("name", "").split(" ")[0]
    if field == "last_name":
        return " ".join(mine.get("name", "").split(" ")[1:])
    if field == "marks":
        return mine.get("cgpa", "")
    if field == "cgpa" and "%" in mine.get("cgpa", ""):
        return ""  # a percentage is no answer to a question about the CGPA
    return mine.get(field, "")


def is_resume(question: Question) -> bool:
    return question.kind == "file" and bool(
        re.search(r"(?i)\b(?:resume|résumé|cv)\b", f"{question.key} {question.label}")
    )


def unanswered(questions: list[Question], answers: dict[str, str]) -> list[Question]:
    """Required questions still without an answer. The resume itself is attached, so it counts as answered."""
    return [
        q for q in questions if q.required and not is_resume(q) and not str(answers.get(q.key, "")).strip()
    ]
