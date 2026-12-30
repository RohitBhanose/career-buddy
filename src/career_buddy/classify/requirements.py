"""Read what a posting asks for, from its title and plain-text description.

Every finding carries the words it came from, so each decision can show its evidence.
Nothing here knows about the student: that is `eligibility.py`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cached_property
from typing import Any

from career_buddy import student


@dataclass(frozen=True)
class Found:
    """A value and the words it was read from. `value` is None when the post says nothing."""

    value: Any = None
    snippet: str = ""


@dataclass(frozen=True)
class Sentence:
    text: str
    section: str  # main (requirements, duties), nice (preferred) or about (company, benefits)

    @cached_property
    def low(self) -> str:
        return self.text.lower()

    def has(self, *words: str) -> bool:
        """A cheap test before a costly pattern: most sentences mention none of these."""
        return any(map(self.low.__contains__, words))


@dataclass(frozen=True)
class Requirements:
    min_years: Found  # float
    degree: Found  # "none", "bachelors", "masters" or "phd": the lowest level that is enough
    degree_status: str | None  # "pursuing", "completed" or None
    batch_years: Found  # list of graduation years
    study_years: Found  # student.YearsNamed
    students: Found  # True when addressed to people who are still studying
    graduates: Found  # True when it asks for people who have already graduated
    internship: Found  # bool
    duration: Found  # text
    pay: Found  # text
    deadline: Found  # date
    visa: Found  # True: sponsors visas, False: does not
    restricted_to: Found  # country code that the right to work is limited to
    seniority: Found  # intern, entry, mid, senior, lead or manager
    students_excluded: Found  # True when people still studying may not apply
    experienced: Found  # True when it asks for an experienced person without giving years
    college: Found  # name of the one college whose students it is limited to


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


# --- Splitting a description into sentences with their section ------------------------------------

_NICE_HEADING = _rx(
    r"nice[- ]to[- ]have|good[- ]to[- ]have|preferred|\bbonus|\bpluses|plus points|stand out|brownie"
    r"|desirable|even better|extra credit|\b(it'?s|would be) (great|nice)\b|a plus"
)
_MAIN_HEADING = _rx(
    r"requirement|qualification|what you|who you are|who (can|should) apply|you (have|are|bring|might|may|will)|skills|eligib"
    r"|must[- ]have|responsibilit|about (the|this|you)\b|looking for|minimum|basic|the role|your (role|profile|impact)"
)
_ABOUT_HEADING = _rx(
    r"^about\b|who we are|our (story|values|mission|culture|benefits|company)|benefits|perks"
    r"|what we offer|why (join|work|you'?ll love)|compensation|equal (opportunity|employment)|life at"
)
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])(?<![A-Z]\.)\s+(?=[A-Z(0-9])|(?<=;)\s+|\s*[•●▪]\s*")
# The same without bullets in the middle of a line, which few posts have. It is several times faster.
_PLAIN_BREAK = re.compile(r"\s(?<=[.!?]\s)(?<![A-Z]\.\s)\s*(?=[A-Z(0-9])|\s(?<=;\s)\s*")
_BULLETS = ("•", "●", "▪")
# "(MBA preferred)" is about the MBA only; a bare "(preferred)" is about the whole sentence.
_ASIDE = re.compile(r"(?i)\((?!\s*(preferred|a plus|desired|bonus)\s*\))[^()]*\)")
# "Minimum 5 years ... a law firm is preferred" still requires the 5 years.
_FIRM = re.compile(r"(?i)\b(minimum|at least|must)\b")
_PREFERENCE_HINTS = ("plus", "bonus", "advantage", "nice", "good", "preferred", "ideally", "desir")
_PREFERENCE = _rx(
    r"\b(a|is|as|an) (strong |big |huge |definite |added )?(plus|bonus|advantage)\b|nice[- ]to[- ]have"
    r"|good[- ]to[- ]have|^\W*(preferred|ideally|bonus|nice)\b|\b(preferred|desired|desirable)\b\W*$"
    r"|\b(experience|degree)\W+(is )?(strongly |highly )?(preferred|desired)"
    r"|\byears?\b( of)?( [\w-]+){0,3} (is )?(preferred|desired)\b"
)


def _section_of_heading(line: str) -> str:
    if _NICE_HEADING.search(line):
        return "nice"
    if _MAIN_HEADING.search(line):
        return "main"
    return "about" if _ABOUT_HEADING.search(line) else "main"


def _is_heading(line: str) -> bool:
    if line.startswith("- ") or len(line) > 70 or any(ch.isdigit() for ch in line):
        return False
    if line.endswith(":"):
        return True
    if ": " in line:  # "Education: B.Tech - must have" is a requirement, not a heading
        return False
    known = _NICE_HEADING.search(line) or _ABOUT_HEADING.search(line) or _MAIN_HEADING.search(line)
    return not line.endswith((".", "!")) and len(line.split()) <= 7 and bool(known)


def sentences(description: str) -> list[Sentence]:
    """Cut a description into sentences, remembering which part of the post each came from."""
    found, section = [], "main"
    for raw in (description or "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if _is_heading(line):
            section = _section_of_heading(line)
            continue
        breaks = _SENTENCE_BREAK if any(map(line.__contains__, _BULLETS)) else _PLAIN_BREAK
        for part in breaks.split(line.removeprefix("- ")):
            if part.strip():
                sentence = Sentence(part.strip(), section)
                wished = section == "main" and sentence.has(*_PREFERENCE_HINTS)
                if wished and not _FIRM.search(part) and _PREFERENCE.search(_ASIDE.sub("", part)):
                    sentence = Sentence(sentence.text, "nice")
                found.append(sentence)
    return found


def snippet(text: str, start: int, end: int, width: int = 130) -> str:
    """A short quote around text[start:end], cut at word boundaries."""
    if len(text) <= width:
        return text.strip()
    left = max(0, start - (width - (end - start)) // 2)
    right = min(len(text), left + width)
    words = text[left:right].split()
    if left > 0:
        words = words[1:]
    if right < len(text):
        words = words[:-1]
    return " ".join(words)


def _quote(sentence: str, match: re.Match[str]) -> str:
    return snippet(sentence, match.start(), match.end())


# --- Years of experience --------------------------------------------------------------------------

_WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15,
}  # fmt: skip
_NUMBER = r"(?:\d{1,2}(?:\.\d)?|" + "|".join(_WORD_NUMBERS) + r")"
_YEARS = _rx(
    rf"(?<![\w$₹.,/±])(?<!± )(?P<low>{_NUMBER})(?:\s*±\s*(?P<spread>\d))?(?:\s*\(\s*\d+\s*\))?\s*\+?\s*(?:(?:(?P<low_unit>months?|years?|yrs?)\s*)?(?:-|–|—|to|or)\s*{_NUMBER}\s*\+?\s*)?"
    r"(?:or more\s+|plus\s+)?(?P<unit>years?|yrs?|yoe|months?)\b"
)
_YEARS_AFTER_LABEL = _rx(
    rf"(?:years? of experience|experience \(?(?:in )?years?\)?|\byoe)\s*[:\-–]\s*(?P<low>{_NUMBER})(?P<unit>)"
)
_CEILING = _rx(r"\b(up ?to|maximum( of)?|max\.?|less than|under|no more than)\s+(around |about )?$")
_RANGE_OR_PLUS = _rx(r"\+|\d\s*(-|–|—|to)\s*\d|±|or more")
_AT_LEAST = _rx(r"\b(at least|minimum( of)?|min\.?)\s*:?\s*$")
_ALTERNATIVE = _rx(r"\bor\b(?=\s+(a\s+|an\s+)?(\d|master|ph\.?d|bachelor|m\.?s\b|m\.?tech|mba))")
_EXPERIENCE_WORDS = _rx(
    r"experienc|\bexp\b|\byoe\b|professional|industry|hands[- ]on|\bwork(ing|ed)?\b|develop|engineer|programming"
    r"|coding|building|software|\brole\b"
)
_NOT_AFTER = _rx(
    r"^\W*(old\b|of age|ago\b|degree|program|college|university|vest|cliff|in a row|running|straight|left\b|remaining"
    r"|of (history|study|school|college|university|your (degree|stud)|operation|growth|service|existence)"
    r"|(plan|roadmap|vision|strategy|horizon|contract|bond|period|term|warranty|history)\b)"
)
_NOT_BEFORE = _rx(
    r"\b(past|last|next|first|within|after|every|in|in the|over the)\s+$"
    r"|\bage[ds]?( group| range| bracket| limit)?( of| is| between|:)?\s*$"  # "age group of 18-30 years"
)
_COMPANY_TALK = _rx(
    r"\bwe (have|'ve|bring)|we've|\bour (team|founders|leadership|company|engineers)|founded|years in business"
    r"|\bfor (over|more than|the)\b|\bhas (over|more than|been|spent)"
)
_COLLEAGUES = _rx(r"\bcombined\b|\b(engineers|mentors|people|leaders|experts|team) (who (have|bring)|with)\b")
_ABOUT_THE_APPLICANT = _rx(
    r"\b(you|your|candidate|applicant|looking for|require|seeking|ideal|must|need|minimum|at least)"
)
_NOT_WORK_EXPERIENCE = _rx(
    r"coursework|course work|academic (project|experience|work)|personal project|leave\b|sabbatical|\bvest(s|ing|ed)?\b|401|insurance|of age|years old"
)
_NO_EXPERIENCE = _rx(
    r"\bno (prior |previous |professional |work )?(work )?experience (is )?(required|needed|necessary)"
    r"|\bfreshers?\b(?!\s*(need not|cannot|should not|not |who joined|we hired))|\bfresh graduates? (are )?(welcome|can apply|may apply)"
    r"|\bno prior experience\b"
)


def _number(text: str) -> float:
    return float(_WORD_NUMBERS.get(text.lower(), text) if text.isalpha() else text)


def _experience_figures(part: Sentence) -> list[tuple[float, re.Match[str]]]:
    """Minimum years in each mention of experience in one sentence."""
    text = part.text
    if not part.has("year", "yr", "yoe", "month") or _NOT_WORK_EXPERIENCE.search(text):
        return []
    if _COMPANY_TALK.search(text) and not _ABOUT_THE_APPLICANT.search(text):
        return []
    figures = []
    for match in [*_YEARS.finditer(text), *_YEARS_AFTER_LABEL.finditer(text)]:
        unit = match["unit"].lower()
        before, after = text[: match.start()], text[match.end() :]
        if _NOT_AFTER.search(after) or _NOT_BEFORE.search(before) or _COLLEAGUES.search(before):
            continue
        # "5+ years" or "3-6 years" reads as experience on its own; a bare "3 years" needs a word saying so.
        written_as_requirement = unit.startswith("y") and (
            _RANGE_OR_PLUS.search(match.group()) or _AT_LEAST.search(before)
        )
        if not (written_as_requirement or _EXPERIENCE_WORDS.search(text)):
            continue
        in_months = (match.groupdict().get("low_unit") or unit).lower().startswith("month")
        if unit.startswith("month") and not re.match(r"(?i)\W*(of )?([\w-]+ ){0,3}experience", after):
            continue
        value = 0.0 if _CEILING.search(before) else _number(match["low"])
        if match.groupdict().get("spread"):  # "12 ± 1 years"
            value -= float(match["spread"])
        if in_months:
            value = round(value / 12, 2)
        if 0 <= value <= 20:
            figures.append((value, match))
    return figures


def _sentence_minimum(part: Sentence) -> tuple[float, re.Match[str]] | None:
    """ "8+ years, 2 of them leading" needs 8; "4 years with a Bachelor's or 2 with a Master's" needs 2."""
    figures = _experience_figures(part)
    if not figures:
        return None
    breaks = [found.start() for found in _ALTERNATIVE.finditer(part.text)]
    options: dict[int, tuple[float, re.Match[str]]] = {}
    for value, match in figures:
        option = sum(position < match.start() for position in breaks)
        if option not in options or value > options[option][0]:
            options[option] = (value, match)
    return min(options.values(), key=lambda pair: pair[0])


def min_years(title: str, parts: list[Sentence]) -> Found:
    """The low end of each range, the cheaper of two alternatives, the largest across required sentences."""
    best = Found()
    for part in [Sentence(title, "main"), *parts]:
        if part.section != "main":
            continue
        lowest = _sentence_minimum(part)
        if not lowest:
            continue
        value, match = lowest
        if best.value is None or value > best.value:
            best = Found(value, _quote(part.text, match))
    if best.value is not None:
        return best
    for part in [Sentence(title, "main"), *parts]:
        match = part.has("experience", "fresh") and _NO_EXPERIENCE.search(part.text)
        if match and part.section != "about":
            return Found(0.0, _quote(part.text, match))
    return best


# --- Degree ---------------------------------------------------------------------------------------

_CS_FIELD = r"in (computer|a |an |engineering|data|statistics|math|electrical|cs\b|information|the |software)"
_PHD = _rx(r"\bph\.?\s?d\b|\bph\.d\.|\bdoctora(te|l)\b")
_MASTERS = _rx(
    r"\bmaster[’']s\b|\bmasters?\s*(degree|of\b|in\b|or\b|and\b|/|students?|program|candidates?|level)"
    r"|\bm[.\- ]{0,2}tech\b|\bm[.\- ]{0,2}pharma?\b|\bpharm[.\- ]{0,2}d\b|\bdoctor of pharmacy\b|\bmba\b|\bmca\b|\bpost[- ]?graduat(e|ion)\b"
    rf"|(?-i:\bM\.?S\.?c?\b|\bM\.S\.)(?=\s*(/|degree|or ph|and ph|, ph|{_CS_FIELD}|students?))"
    r"|(?<=BS/)MS\b|(?<=BS or )MS\b|(?<=B\.S\./)M\.S\b"
)
_BACHELORS = _rx(
    r"\bbachelor([’']?s)?\b|\bb[.\- ]{0,2}tech\b|\bb[.\- ]{0,2}pharma?\b|\bbca\b|\bb\.?com\b|\bbba\b|\bundergrad(uate)?s?\b|\bany graduate\b"
    r"|\bgraduates?\s*(/|or|and)\s*post[- ]?graduat"
    r"|\b(diploma|degree)\s*(,|/|or|and)\s*(or\s+)?(a\s+)?masters?\b|\b(diploma|degree)\s*(,|/|or|and)\s*(or\s+)?master[’']s"
    rf"|(?-i:\bB\.?E\.?\b|\bB\.?S\.?c?\b)(?=\s*(/|degree|{_CS_FIELD}|or (?-i:M)|or equivalent|, ?(?-i:[BM])))"
    r"|(?-i:\bB\.S\.|\bB\.E\.|\bBA/BS\b)|\b(4|four)[- ]year (college |university )?degree\b"
)
_PLAIN_DEGREE = _rx(
    r"\b(university|engineering|college|computer science|technical|related|stem|pharmacy|life sciences?) degree\b"
    r"|\bdegree in (computer|a technical|engineering|cs\b|a related|pharmacy|life sciences?)"
)
_DEGREE_HINTS = (
    "bachelor", "degree", "master", "phd", "ph.d", "ph d", "doctora", "graduat", "btech", "b.tech", "b tech",
    "mtech", "m.tech", "m tech", "b-tech", "m-tech", "b. tech", "m. tech", "mba", "mca", "bca", "pharm", "b.com", "bcom", "bba",
)  # fmt: skip
_DEGREE_INITIALS = re.compile(r"[BM]\.?(?:S|E|Sc|SC)(?![a-z])|BA/BS")  # BS, B.E., MSc: capitals only
# "(MBA preferred)" and "preferably a Master's" are wishes, not the level that is asked for.
_PREFERRED_DEGREE = _rx(r"\([^()]*\b(preferred|preferably|a plus)\b[^()]*\)|\bpreferabl[ey]\b[^,;.()]*")
_NOT_A_REQUIREMENT = _rx(
    r"tuition|reimburs|education (assistance|benefit)|\bour (team|founders)|\bfounded\b|alongside|collaborat|mentor"
    r"|\bwe (are|have)\b.{0,60}(phd|doctor)|work(ing)? (closely )?with .{0,30}(phd|doctor)|scrum master"
)
_PURSUING = _rx(
    r"pursu|enrol|work(ing)? toward|studying|\bstudents?\b|candidate for|final[- ]year|penultimate"
    r"|currently (in|doing|completing)|expected to graduate|graduating"
)
_COMPLETED = _rx(
    r"\bmust[- ]have\b|-\s*must\b|^\W*(any )?graduates?\s*(/|or|and)\s*post[- ]?graduat|\bcompleted\b|must (have|hold)|\bhave (a|an)\b|\bholds?\b|\bearned\b|recent(ly)? graduate|graduated|with (a|an)\b"
)


def _levels(part: Sentence) -> dict[str, re.Match[str]]:
    text = part.text
    if not (part.has(*_DEGREE_HINTS) or _DEGREE_INITIALS.search(text)) or _NOT_A_REQUIREMENT.search(text):
        return {}
    # Blank the wishes out with spaces so the quote still lines up with the sentence.
    text = _PREFERRED_DEGREE.sub(lambda wish: " " * len(wish.group()), text)
    levels = {}
    for level, pattern in (("phd", _PHD), ("masters", _MASTERS), ("bachelors", _BACHELORS)):
        match = pattern.search(text)
        if match:
            levels[level] = match
    plain = _PLAIN_DEGREE.search(text)
    if plain and not levels:
        levels["bachelors"] = plain
    return levels


def degree(title: str, parts: list[Sentence]) -> tuple[Found, str | None]:
    """Lowest degree level that satisfies the post, and whether it may still be in progress.

    The description wins over the title: a "PhD Intern" post that accepts a Bachelor's asks for a Bachelor's.
    """
    mentions: dict[str, list[tuple[str, re.Match[str]]]] = {}
    for part in parts:
        if part.section == "main":
            for level, match in _levels(part).items():
                mentions.setdefault(level, []).append((part.text, match))
    if not mentions:
        mentions = {level: [(title, match)] for level, match in _levels(Sentence(title, "main")).items()}
    for level in ("bachelors", "masters", "phd"):
        if level in mentions:
            text = " ".join(sentence for sentence, _ in mentions[level])
            status = (
                "pursuing" if _PURSUING.search(text) else "completed" if _COMPLETED.search(text) else None
            )
            sentence, match = mentions[level][0]
            return Found(level, _quote(sentence, match)), status
    return Found("none"), None


# --- Who may apply: graduation batch and year of study --------------------------------------------

_YEAR = re.compile(r"\b20[2-3]\d\b")
_BATCH_WORD = _rx(
    r"graduat\w*|\bgrads?\b|class of|\bbatch(es)?\b|\bpass(ing|ed)?[- ]?outs?\b|year of passing|passing year|\byop\b"
)
_YEARS_JUST_BEFORE = _rx(r"((20[2-3]\d\s*(,|/|&|-|and|or)\s*)*20[2-3]\d)\s*(university |new |college )?$")
_SEASON_BEFORE = _rx(r"(summer|winter|fall|autumn|spring)\s*'?$")
_PROGRAM_AFTER = _rx(r"^\s*(intern|program|cohort|season|analyst)")
_OR_LATER = _rx(r"\b(or|and) (later|after|beyond)\b|\bonwards\b|\bgraduat\w* (on or )?after\b")
_OR_EARLIER = _rx(r"\b(or|and) (earlier|before)\b|\b(on or )?before\b|\bno later than\b|\bgraduat\w* by\b")
_RANGE = _rx(r"between|\b20[2-3]\d\s*(-|–|—|to)\s*(\w+\s+)?20[2-3]\d")


def _years_near(text: str, word: re.Match[str]) -> list[int]:
    before = _YEARS_JUST_BEFORE.search(text[: word.start()])
    years = [int(y) for y in _YEAR.findall(before.group(1))] if before else []
    window = text[word.end() : word.end() + 100]
    for match in _YEAR.finditer(window):
        intake = _SEASON_BEFORE.search(window[: match.start()]) and _PROGRAM_AFTER.search(
            window[match.end() :]
        )
        if not intake:
            years.append(int(match.group()))
    return years


def batch_years(title: str, parts: list[Sentence]) -> Found:
    """Graduation years that may apply, with ranges and "or later" written out year by year."""
    years: set[int] = set()
    quote = ""
    for part in [Sentence(title, "main"), *parts]:
        text = part.text
        if part.section == "about" or "20" not in text or not _YEAR.search(text):
            continue
        for word in _BATCH_WORD.finditer(text):
            near = _years_near(text, word)
            if not near:
                continue
            low, high = min(near), max(near)
            if _RANGE.search(text):
                near = list(range(low, high + 1))
            if _OR_LATER.search(text):
                near += range(high, high + 6)
            if _OR_EARLIER.search(text):
                near += range(low - 3, low + 1)
            years.update(near)
            quote = quote or _quote(text, word)
    return Found(sorted(years), quote) if years else Found()


_ANY_YEAR = _rx(
    r"\b(any|all) years? of (study|their|your|degree|college|university|engineering|b\.?tech)"
    r"|students? (of|from|in) (any|all) years?|\ball years\b|\bany year (student|of)|regardless of (your )?year"
)
_YEAR_ITEM = r"(?:1st|first|2nd|second|3rd|third|4th|fourth|5th|fifth|pre-?final|penultimate|final|last)"
# "2nd year", "second or third-year", "1st, 2nd and 3rd years", "3rd to final year"
_YEAR_PHRASE = _rx(
    rf"\b{_YEAR_ITEM}(?:[- ]?years?)?(?:\s*(?:,|/|&|-|–|\band\b|\bor\b|\bto\b|\bthrough\b)+\s*{_YEAR_ITEM})*[- ]*years?\b"
    r"(?P<up>(?:\s*students?)?\s*(?:(?:and|or|&)\s*(?:above|higher|later)|onwards?)\b)?"
)
_YEAR_RANGE = _rx(rf"({_YEAR_ITEM})(?:[- ]?years?)?\s*(?:-|–|to|through)\s*({_YEAR_ITEM})")
# "In your first year you will own a service" is about the job, so the first year needs a student next to it.
_FIRST_YEAR_STUDENT = _rx(r"^.{0,25}\b(students?|undergrad\w*|b\.?tech|b\.?e\b)")
_YEAR_WORDS = (
    (_rx(r"\bfreshm[ae]n\b"), (1,)),
    (_rx(r"\bsophomores?\b(?!.{0,20}\bjuniors?\b)"), (2,)),
    (_rx(r"\bsophomores?\b.{0,20}\bjuniors?\b"), (2, 3)),
    (_rx(r"\bjuniors? (and|or|/) seniors?\b"), (3, 4, student.FINAL)),
    (_rx(r"\brising juniors?\b"), (3,)),
    (_rx(r"\brising seniors?\b"), (4, student.FINAL)),
    (_rx(r"\bfinal semester\b"), (student.FINAL,)),
    (_rx(r"\b[34]th semester|\b3rd semester"), (2,)),
    (_rx(r"\b[56]th semester"), (3,)),
    (_rx(r"\b[78]th semester"), (4,)),
)  # fmt: skip
_YEAR_NUMBERS = {"1st": 1, "first": 1, "2nd": 2, "second": 2, "3rd": 3, "third": 3, "4th": 4, "fourth": 4,
                 "5th": 5, "fifth": 5}  # fmt: skip
_LAST_YEAR_OF_STUDY = _rx(r"last year of (study|your|college|degree)")
_REFUSED_BEFORE = _rx(
    r"\b(not|cannot|can't|don't|won't|never)( be)? (open|eligible|accept\w*|consider\w*|available|meant|suitable|for)\b[^.;]*$"
    r"|\b(except|excluding|other than)\b[^.;]*$"
)
_REFUSED_AFTER = _rx(
    r"^[^.;,]{0,30}\b((are|is|will|can|need|should|may|must) ?not|cannot|can't|won't|aren't|excluded)\b"
)
_STUDY_CONTEXT = _rx(
    r"student|stud(y|ies)|college|university|undergrad|b\.?tech|b\.?e\b|degree|pursuing|enrol|semester|engineering"
)
_STUDENTS = _rx(
    r"(pursuing|enrolled|studying|working towards?|completing)\b.{0,90}(bachelor|b\.?\s?tech|b\.?e\b|\bbs\b|b\.s\b"
    r"|undergrad|degree|computer science|engineering|university|college)"
    r"|\b(undergraduate|bachelor[’']?s|b\.?tech|college|university|engineering|computer science|cs) students?\b"
    r"|\bstudents? (pursuing|enrolled|studying|of computer|in computer|majoring)|\bcurrent(ly)? (a )?students?\b"
    r"|\bcurrently (pursuing|enrolled|studying)\b|\bstudent (currently )?(pursuing|enrolled)"
    r"|\bstudents?\b[^.;]{0,160}\b(can|may|are (welcome|encouraged) to) apply\b"
    r"|\bstudents? (and|or|&|/) (recent |fresh )?(freshers?|graduates?)\b"
    r"|\b(freshers?|graduates?) (and|or|&|/) (current |college |university )?students?\b"
)
_STUDENTS_EXCLUDED = _rx(
    r"\bstudents?\b[^.;]{0,40}\b(are|is|will) not (be )?(eligible|considered)|\bstudents? (need|should) not apply"
    r"|\bpursuing\b[^.;]{0,60}\bnot (be )?eligible|\bmust have (already )?(completed|graduated)\b[^.;]{0,50}\bappl"
)
_EXPERIENCED = _rx(
    r"\b(ideal|suited|designed|looking) (for |)(an? )?experienced\b|\bfor experienced (engineers|professionals|candidates)"
)
_GRADUATES = _rx(
    r"recent(ly)? graduate[ds]?\b|\bfresh graduates?\b|\bhave (already )?graduated\b"
    r"|\bcompleted (your|a|their) (bachelor|degree|b\.?tech|graduation)"
)


_YEAR_HINTS = ("year", "freshm", "sophomore", "junior", "semester", "penultimate", "final")
_STUDENT_HINTS = ("student", "pursu", "enrol", "studying", "working toward", "completing")


def _first(
    pattern: re.Pattern[str], parts: list[Sentence], value: Any, hints: tuple[str, ...],
    context: re.Pattern[str] | None = None,
) -> Found:  # fmt: skip
    """The first sentence outside the company blurb that matches the pattern."""
    for part in parts:
        if part.section == "about" or not part.has(*hints):
            continue
        match = pattern.search(part.text)
        if match and (context is None or context.search(part.text)):
            return Found(value, _quote(part.text, match))
    return Found()


def _turned_away(text: str, match: re.Match[str]) -> bool:
    """True when the words round a year of study refuse it: "not open to second-year students"."""
    before, after = text[max(0, match.start() - 60) : match.start()], text[match.end() : match.end() + 60]
    return bool(_REFUSED_BEFORE.search(before) or _REFUSED_AFTER.search(after))


def _year_token(word: str) -> int | str:
    word = word.lower()
    if word in _YEAR_NUMBERS:
        return _YEAR_NUMBERS[word]
    return student.FINAL if word in ("final", "last") else student.PRE_FINAL


def _years_in(phrase: re.Match[str]) -> set[int | str]:
    """Every year of study a phrase covers, with ranges and "and above" written out."""
    text = phrase.group()
    years = {_year_token(word) for word in re.findall(_YEAR_ITEM, text, re.IGNORECASE)}
    for first, last in _YEAR_RANGE.findall(text):
        low, high = _year_token(first), _year_token(last)
        if isinstance(low, int):
            years |= set(range(low, high + 1 if isinstance(high, int) else 6))
            years |= set() if isinstance(high, int) else {student.PRE_FINAL}
    if phrase.group("up"):
        years |= {
            *range(min((y for y in years if isinstance(y, int)), default=5), 6),
            student.PRE_FINAL,
            student.FINAL,
        }
    return years


def _year_mentions(text: str) -> list[tuple[re.Match[str], set[int | str]]]:
    found: list[tuple[re.Match[str], set[int | str]]] = []
    for match in _YEAR_PHRASE.finditer(text):
        years = _years_in(match)
        if "last" in match.group().lower() and not _LAST_YEAR_OF_STUDY.search(text):
            continue
        if years != {1} or _FIRST_YEAR_STUDENT.search(text[match.end() :]):
            found.append((match, years))
    for pattern, years in _YEAR_WORDS:
        if match := pattern.search(text):
            found.append((match, set(years)))
    return found


def study_years(parts: list[Sentence]) -> Found:
    """The years of study a post is open to and those it turns away, as `student.YearsNamed`."""
    allowed: set[int | str] = set()
    refused: set[int | str] = set()
    quote = ""
    for part in parts:
        if part.section == "about" or not part.has(*_YEAR_HINTS) or not _STUDY_CONTEXT.search(part.text):
            continue
        mentions = _year_mentions(part.text)
        if anyone := _ANY_YEAR.search(part.text):
            mentions.append((anyone, {"any"}))
        for match, years in mentions:
            (refused if _turned_away(part.text, match) else allowed).update(years)
            quote = quote or _quote(part.text, match)
    named = student.YearsNamed(frozenset(allowed), frozenset(refused))
    return Found(named, quote) if named else Found()


def students_excluded(parts: list[Sentence]) -> Found:
    """Students as such may not apply. A sentence about one year of study is left to `study_years`."""
    hints = ("student", "pursuing", "must have")
    general = [p for p in parts if p.has(*hints) and not _year_mentions(p.text)]
    return _first(_STUDENTS_EXCLUDED, general, True, hints)


# --- Internship, duration, pay, deadline, visa, seniority -----------------------------------------

_INTERN_TITLE = _rx(
    r"\b(intern|interns|internship|trainee|apprentice(ship)?|co-?op|working student|werkstudent|summer analyst"
    r"|student (researcher|worker|developer|engineer|assistant|program(me)?|ambassador)|campus (crew|ambassador)|industrial placement|placement year)\b"
)
_NOT_INTERN_TITLE = _rx(
    r"\b(intern(ship)?s?|early careers?) (program(me)?s? )?(manager|coordinator|lead|recruiter|specialist|director)"
    r"|\b(manager|director|head|recruiter|coordinator|specialist)\b.{0,30}\bintern(ship)?s? program"
    r"|\b(graduate( engineer)?|management) trainee\b"
)
_INTERN_PHRASE = _rx(
    r"\bthis (is an? )?([\w-]+ ){0,3}internship\b|\bas an? ([\w-]+ ){0,3}intern\b|\binternship duration\b"
    r"|\bduration of (the |this )?internship\b|\b(looking|hiring|searching) for (an? )?([\w-]+ ){0,4}interns?\b"
)


_INTERN_TYPE = _rx(r"\bintern|trainee|apprentice|co-?op|working student")
_PERMANENT = _rx(
    r"\b(full[- ]time|permanent) (position|role|job|employment)\b|employment type\s*:\s*full[- ]time"
)


def internship(title: str, parts: list[Sentence], employment_type: str | None = None) -> Found:
    if _NOT_INTERN_TITLE.search(title):
        return Found(False, title)
    match = _INTERN_TITLE.search(title)
    if match:
        return Found(True, _quote(title, match))
    listed = _INTERN_TYPE.search(employment_type or "") and not _SENIOR_TITLE.search(title)
    if listed and not _first(_PERMANENT, parts, True, ("full", "permanent")).value:
        return Found(True, employment_type)
    if not _SENIOR_TITLE.search(title):
        found = _first(_INTERN_PHRASE, parts, True, ("intern",))
        if found.value:
            return found
    return Found(False)


_DURATION = _rx(r"\b\d{1,2}\s*(\+|(-|–|to)\s*\d{1,2})?[\s-]*(months?|weeks?)\b")
_DURATION_CONTEXT = _rx(r"intern|duration|contract|program|apprentice|placement|co-?op")


def duration(title: str, parts: list[Sentence]) -> Found:
    for part in [Sentence(title, "main"), *parts]:
        match = part.has("month", "week") and _DURATION.search(part.text)
        if not match or part.section == "about" or not _DURATION_CONTEXT.search(part.text):
            continue
        if not re.match(r"(?i)\W*(of )?(\w+ )?experience", part.text[match.end() :]):
            return Found(match.group().strip(), _quote(part.text, match))
    return Found()


_MONEY = r"(?:₹|\$|€|£|\bINR\b|\bUSD\b|\bRs\.?)\s?\d[\d,.]*\s?(?:k\b|LPA\b|lakhs?\b|L\b)?"
_PAY = _rx(
    rf"{_MONEY}(?:\s*(?:-|–|—|to|and)\s*(?:{_MONEY}|\d[\d,.]*\s?(?:k\b|LPA\b|lakhs?\b|L\b)?))?"
    r"(?:\s*(?:per|/|a|an)\s*(?:hour|month|annum|year|week|hr)\b)?|\b\d+(\.\d+)?\s*(-|to)?\s*(\d+(\.\d+)?\s*)?LPA\b"
)
_PAY_CONTEXT = _rx(
    r"stipend|salary|compensation|\bpay\b|\bctc\b|\brange\b|per (hour|month|annum)|/ ?(hr|hour|month)|\bLPA\b|\bOTE\b"
)


_UNPAID = _rx(
    r"(?<!not )(?<!not an )\bunpaid\b(?!\s*(leave|time|parental|sick|pto|invoice))|\bno stipend\b|\bwithout (a |any )?(stipend|remuneration)\b"
    r"|\bvolunteer (role|position|internship|opportunity|basis)\b|\bthis is a (purely )?volunteer\b"
)


def pay(title: str, parts: list[Sentence]) -> Found:
    """The stipend or salary as written, or "unpaid" when the post says so."""
    for part in [Sentence(title, "main"), *parts]:
        match = part.has("unpaid", "stipend", "volunteer", "remuneration") and _UNPAID.search(part.text)
        if match:
            return Found("unpaid", _quote(part.text, match))
    for part in parts:
        money = part.has("$", "₹", "€", "£", "inr", "usd", "rs.", "lpa", "stipend", "salary", "ctc")
        if not (money and _PAY_CONTEXT.search(part.text)):
            continue
        match = _PAY.search(part.text)
        if match:
            return Found(match.group().strip(" .,"), _quote(part.text, match))
    return Found()


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATES = (
    _rx(rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?:of )?(?P<m>{_MONTH}),?(?:[\s-]+(?P<y>20\d\d))?"),
    _rx(rf"\b(?P<m>{_MONTH})\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b,?(?:\s+(?P<y>20\d\d))?"),
    _rx(r"\b(?P<y>20\d\d)-(?P<m>\d\d)-(?P<d>\d\d)\b"),
    _rx(r"\b(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<y>20\d\d)\b"),  # day first, as written in India
)
_DEADLINE_WORDS = _rx(
    r"apply (by|before|on or before)|applications? (deadline|close[sd]?|closing|will close|(are |remain )?open (un)?til)"
    r"|(last|closing) date( to apply| of application| for applications?)?|deadline( to apply| for applications?)?"
    r"|applications? (must be )?(received|submitted) (by|before)"
)


def _to_date(match: re.Match[str], today: date | None) -> date | None:
    """A date from a match. Without a year, the next occurrence from `today` is meant."""
    month = match["m"]
    number = int(month) if month.isdigit() else _MONTHS.index(month[:3].lower()) + 1
    year = match["y"]
    if not year and not today:
        return None
    try:
        found = date(int(year) if year else today.year, number, int(match["d"]))
        if not year and found < today - timedelta(days=60):
            found = found.replace(year=found.year + 1)
    except ValueError:
        return None
    return found


def deadline(parts: list[Sentence], today: date | None = None) -> Found:
    for part in parts:
        words = part.has(
            "apply", "application", "closing", "deadline", "last date"
        ) and _DEADLINE_WORDS.search(part.text)
        if not words:
            continue
        window = part.text[words.end() : words.end() + 60]
        matches = [m for pattern in _DATES if (m := pattern.search(window))]
        if matches:
            found = _to_date(min(matches, key=lambda m: m.start()), today)
            if found:
                return Found(found, _quote(part.text, words))
    return Found()


_VISA_TOPIC = _rx(
    r"visa|immigration|work (authori[sz]ation|permit)|sponsorship (for|to) (work|employ)|require sponsorship"
)
_NO_SPONSOR = _rx(
    r"(not|unable to|cannot|can'?t|won'?t|don'?t|doesn'?t|do not|does not)\b[^.]{0,40}\bsponsor|\bno (visa |work |immigration )?sponsorship"
    r"|sponsorship (is )?(not|un)\s?(available|offered|provided)|without (the need for )?([\w-]+ ){0,3}sponsorship"
)
_PARTLY = _rx(r"for (every|all) (role|candidate|position)s?( and (every|all) (role|candidate)s?)?")
_SPONSORS = _rx(
    r"\bwe (do |can |will )?(sponsor|offer|provide|support)\b[^.]{0,40}(visa|sponsorship)|we do sponsor"
    r"|visa sponsorship (is )?(available|offered|provided|possible)|(offers?|provides?) visa sponsorship"
    r"|sponsorship (is )?available|we sponsor visas"
)
_AUTHORISED = _rx(
    r"(authori[sz]ed|eligible|legally (able|permitted|entitled)|right|authori[sz]ation) to work (lawfully )?(in|within) (the )?"
    r"(?P<place>united states|u\.?s\.?a?\b|united kingdom|u\.?k\.?\b|canada|european union|\beu\b|australia|singapore|germany)"
    r"|(?P<citizen>\b(u\.?s\.?|united states) (citizen(ship)?|person)s?\b[^.]{0,20}(only|required)|must be (a )?u\.?s\.? citizen"
    r"|security clearance)"
)
_PLACE_CODES = {"united states": "US", "us": "US", "usa": "US", "united kingdom": "GB", "uk": "GB", "canada": "CA",
                "european union": "EU", "eu": "EU", "australia": "AU", "singapore": "SG", "germany": "DE"}  # fmt: skip


def visa(parts: list[Sentence]) -> Found:
    """True when the post offers sponsorship, False when it rules it out."""
    yes = Found()
    for part in parts:
        if not (
            part.has("visa", "sponsor", "authori", "permit", "immigration") and _VISA_TOPIC.search(part.text)
        ):
            continue
        match = _NO_SPONSOR.search(_PARTLY.sub("", part.text))
        if match and not _PARTLY.search(part.text):
            return Found(False, snippet(part.text, match.start(), match.end()))
        match = _SPONSORS.search(part.text)
        if match and not yes.value:
            yes = Found(True, _quote(part.text, match))
    return yes


def restricted_to(parts: list[Sentence]) -> Found:
    """Country whose work permit or citizenship the post insists on."""
    for part in parts:
        hinted = part.has("authori", "eligible", "right", "citizen", "person", "clearance", "legally")
        if part.section == "nice" or not hinted:
            continue
        match = _AUTHORISED.search(part.text)
        if match:
            place = (match["place"] or "").lower().replace(".", "")
            return Found(_PLACE_CODES.get(place, "US"), _quote(part.text, match))
    return Found()


_DIRECTOR = r"\b(director|head of|vice president|vp|svp|avp|chief)\b|\bhead,"
_MANAGER_TITLE = _rx(rf"\bmanager\b|{_DIRECTOR}")
DIRECTOR_TITLE = _rx(_DIRECTOR)
_LEAD_TITLE = _rx(r"\b(lead|leader)\b(?![- ]gen)")
_SENIOR_TITLE = _rx(r"\b(senior|sr|staff|principal|distinguished|architect|expert)\b|\bSr\.")
_LEVEL = _rx(r"(\b(engineer|developer|sde|swe|mts|analyst|scientist|consultant|designer|specialist)\b[\s,-]*|\bL)"
             r"(?P<level>[1-9]|I{1,3}|IV|V)\b(?!\+)")  # fmt: skip
_ENTRY_TITLE = _rx(
    r"\b(junior|jr|associate|graduate|new grad|fresher|entry[- ]level|university|campus|early[- ]career|trainee)\b"
)


def _level_seniority(match: re.Match[str]) -> str:
    level = match["level"].upper()
    if match.group().upper().startswith("L") and level.isdigit():  # company ladders: L3 is the first rung
        return "entry" if int(level) <= 3 else "mid" if level == "4" else "senior"
    number = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}.get(level) or int(level)
    return "entry" if number == 1 else "mid" if number == 2 else "senior"


def seniority(title: str, is_intern: bool, years: float | None) -> Found:
    """Read the title; when it says nothing, fall back to the years of experience asked for."""
    if is_intern:
        return Found("intern", title)
    # Associate Product Manager is a known first job; other "Associate Manager" titles are not.
    first_job = _rx(r"\bassociate (product|program(me)?) manager\b").search(title)
    for pattern, value in ((_SENIOR_TITLE, "senior"), (_LEAD_TITLE, "lead"), (_MANAGER_TITLE, "manager")):
        match = pattern.search(title)
        if match and not (value == "manager" and first_job):
            return Found(value, _quote(title, match))
    level = _LEVEL.search(title)
    if level:
        return Found(_level_seniority(level), _quote(title, level))
    match = _ENTRY_TITLE.search(title)
    if match:
        return Found("entry", _quote(title, match))
    if years is None:
        return Found()
    value = "senior" if years >= 5 else "mid" if years >= 2 else "entry"
    return Found(value, f"{years:g}+ years asked")


_COLLEGE = (
    r"(BITS( Pilani)?|I?IIT[- ]?(Delhi|Bombay|Madras|Kanpur|Kharagpur|Roorkee|Guwahati|Hyderabad|BHU)"
    r"|IIIT[- ]?\w+|NIT[- ]?(Trichy|Warangal|Surathkal|Calicut|Rourkela)|DTU|NSUT|Thapar)"
)
_COLLEGE_TITLE = _rx(rf"\b{_COLLEGE}\b(?!.{{0,20}}(research park|preferred))")
_COLLEGE_ONLY = _rx(
    r"\b(only|exclusively) (for |open to )?(the )?(students?|candidates?) (of|from|at|studying at) "
    rf"(?P<name>{_COLLEGE})\b"
)


def college(title: str, parts: list[Sentence], is_intern: bool) -> Found:
    """The one college a posting is limited to, named in an internship title or in words like "only"."""
    match = _COLLEGE_TITLE.search(title)
    if match and is_intern:
        return Found(match.group(), title)
    for part in parts:
        match = part.has("only", "exclusively") and _COLLEGE_ONLY.search(part.text)
        if match:
            return Found(match["name"], _quote(part.text, match))
    return Found()


def extract(title: str, description: str = "", employment_type: str | None = None,
            today: date | None = None) -> Requirements:  # fmt: skip
    """Everything the post asks for. `today` is only used for deadlines written without a year."""
    title = " ".join((title or "").split())
    parts = sentences(description)
    years = min_years(title, parts)
    level, status = degree(title, parts)
    intern = internship(title, parts, employment_type)
    return Requirements(
        min_years=years,
        degree=level,
        degree_status=status,
        batch_years=batch_years(title, parts),
        study_years=study_years([Sentence(title, "main"), *parts]),
        students=_first(_STUDENTS, parts, True, _STUDENT_HINTS),
        students_excluded=students_excluded(parts),
        graduates=_first(_GRADUATES, parts, True, ("graduat", "completed")),
        internship=intern,
        duration=duration(title, parts),
        pay=pay(title, parts),
        deadline=deadline(parts, today),
        visa=visa(parts),
        restricted_to=restricted_to(parts),
        seniority=seniority(title, intern.value, years.value),
        experienced=_first(_EXPERIENCED, parts, True, ("experienced",)),
        college=college(title, parts, intern.value),
    )
