"""Decide whether the student can apply: location first, then hard blocks, then study stage.

Anything the post does not say ends in `unclear`, never in `eligible_now`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from career_buddy import geo, student
from career_buddy.classify.requirements import Found, Requirements


@dataclass(frozen=True)
class Decision:
    eligibility: str  # eligible_now, eligible_later, not_eligible or unclear
    reasons: list[str]
    missing_one: str | None  # filled only when exactly one thing stands in the way
    location_fit: str  # profile_city, remote, sponsored_abroad, other_india_city, abroad, ...


@dataclass(frozen=True)
class Place:
    fit: str
    ok: bool | None  # None: the post does not say enough to know
    reason: str
    missing: str | None = None


@dataclass(frozen=True)
class Block:
    short: str
    reason: str


def cite(text: str, found: Found) -> str:
    return f'{text}: "{found.snippet}"' if found.snippet else text


# --- Location -------------------------------------------------------------------------------------

_LOCATION_PIECE = re.compile(r"(?i)\s*(?:[;,|/\n•&]|\bor\b|\band\b)\s*")
_OPEN_REGION = re.compile(r"(?i)\b(anywhere|worldwide|global(ly)?|apac|apj|asia|india)\b")
_CLOSED_REGION = re.compile(
    r"(?i)\b(emea|amer|americas|north america|south america|latam|latin america|europe|european|eu|anz|mena|africa|nordics|dach|benelux)\b"
)
_REMOTE_ANYWHERE = re.compile(
    r"(?i)\b(work|hire|hiring|apply) (from )?anywhere\b|\bremote (from )?anywhere\b|anywhere in (the world|india)"
    r"|\bremote[- ,(]+(worldwide|global|globally|india|apac)\b|(worldwide|globally)[- ]remote"
    r"|(candidates|applicants|hire|hiring|based) (located )?in (india|apac)\b"
)
_SAYS_REMOTE = re.compile(
    r"(?i)\b(fully|100%) remote\b|\bremote[- ]first\b|\bthis (is a|role is|position is|internship is) ([\w-]+ )?remote\b"
    r"|\b(position|role|internship) is (fully )?remote\b"
)
_HYBRID = re.compile(r"(?i)\bhybrid\b")
_REMOTE_WORD = re.compile(r"(?i)\bremote\b")
_HOME_BASED = re.compile(r"(?i)\bhome[- ]based\b")
# "Sanand, GJ, India" or "Aligarh, Uttar Pradesh": a town the city list does not know. A state with none
# of the student's cities ("Andhra Pradesh, India") is just as certain.
_FAR_STATES = (
    "andhra pradesh|kerala|gujarat|rajasthan|west bengal|madhya pradesh|odisha|punjab|bihar|assam|jharkhand"
    "|chhattisgarh|uttarakhand|himachal pradesh|goa"
)
_ELSEWHERE_IN_INDIA = re.compile(
    rf"(?i)^\s*([a-z][a-z .]+?),\s*(?:[A-Z]{{2}},\s*India|(?:{_FAR_STATES}|uttar pradesh|haryana|tamil nadu"
    rf"|karnataka|maharashtra|telangana)\b)|\b({_FAR_STATES})\b"
)
_OFFICE_IN = r"(?i)(location\s*[:\-]\s*|based (out of |in )(our )?)({city})\b|\b({city}) office\b"
_CITY_SPELLINGS = {
    "Bengaluru": "bengaluru|bangalore", "Hyderabad": "hyderabad", "Pune": "pune", "Chennai": "chennai",
    "Mumbai": "mumbai", "Delhi NCR": "delhi ncr|delhi|gurgaon|gurugram|noida",
}  # fmt: skip


def _office_in_description(description: str, cities: list[str]) -> str | None:
    for city in cities:
        spellings = _CITY_SPELLINGS.get(city, city.lower())
        if re.search(_OFFICE_IN.format(city=spellings), description):
            return city
    return None


def _remote_place(job: Mapping[str, Any], country: str | None, description: str) -> Place:
    text = job.get("location") or ""
    where = f'remote, listed as "{text}"' if text else "remote"
    if country == "IN" or _OPEN_REGION.search(text):
        return Place("remote", True, f"Location fits: {where}")
    if country or _CLOSED_REGION.search(text):
        region = country or _CLOSED_REGION.search(text).group()
        return Place("remote_elsewhere", False, f"Remote only within another region ({region}): {where}",
                     f"being based in {region}")  # fmt: skip
    # A time zone limit ("Remote, GMT") is not undone by "work from anywhere" boilerplate.
    match = geo.is_worldwide_remote(text or "Remote") and _REMOTE_ANYWHERE.search(description)
    if match:
        return Place("remote", True, f'Location fits: remote, and the post says "{match.group()}"')
    return Place("remote_unclear", None, f"Remote, but the post does not say from which countries ({where})")


def locate(job: Mapping[str, Any], requirements: Requirements, profile: Mapping[str, Any]) -> Place:
    """Can the student work from where this job is? Any one fitting location is enough."""
    text, description = job.get("location") or "", job.get("description") or ""
    wanted = profile["onsite_cities"]
    cities = [city for piece in _LOCATION_PIECE.split(text) if (city := geo.india_city(piece))]
    for city in cities:
        if city in wanted:
            return Place("profile_city", True, f'Location fits: {city} ("{text}")')

    parsed_country, parsed_remote = geo.parse_location(text)
    country = parsed_country or job.get("country")
    remote = parsed_remote if parsed_remote is not None else job.get("remote")
    hybrid = bool(_HYBRID.search(text)) and not _REMOTE_WORD.search(text)
    if hybrid:
        remote = False
    may_say = not (remote or cities or hybrid) and "remote" in description.lower()
    says_remote = may_say and _SAYS_REMOTE.search(description)
    if _HOME_BASED.search(text) or says_remote:
        remote = True
    if remote and profile.get("open_to_remote", True):
        place = _remote_place(job, country, description)
    elif cities or (country == "IN" and _ELSEWHERE_IN_INDIA.search(text)):
        match = _ELSEWHERE_IN_INDIA.search(text)
        town = cities[0] if cities else (match.group(1) or match.group(2))
        return Place("other_india_city", False, f"On-site in {town}, which is not one of your cities", town)
    elif country == "IN":
        office = _office_in_description(description, wanted)
        if office:
            return Place("profile_city", True, f"Location fits: the description places the job in {office}")
        return Place("india_city_unstated", None, f'The post says "{text or "India"}" but names no city')
    elif not country and _CLOSED_REGION.search(text) and not _OPEN_REGION.search(text):
        place = Place(
            "abroad", False, f'Based in a region outside India ("{text}")', "the right to work there"
        )
    elif country:
        place = Place(
            "abroad",
            False,
            f'On-site or hybrid outside India ("{text or country}")',
            "the right to work there",
        )
    else:
        return Place("unknown", None, f'Cannot tell the country from the location "{text or "not stated"}"')

    if place.ok is False and requirements.visa.value is True:
        return Place(
            "sponsored_abroad", True, cite("Abroad, but the post offers visa sponsorship", requirements.visa)
        )
    return place


def _work_permit_block(place: Place, requirements: Requirements, profile: Mapping[str, Any]) -> Block | None:
    """A remote post can still insist on the right to work in one country."""
    country = requirements.restricted_to.value
    if not country or country in profile["work_authorisation"]:
        return None
    if place.fit == "profile_city" or requirements.visa.value is True:
        return None
    return Block(f"permission to work in {country}",
                 cite(f"Only for people allowed to work in {country}", requirements.restricted_to))  # fmt: skip


# --- Hard blocks ----------------------------------------------------------------------------------


def _experience_block(requirements: Requirements) -> Block | None:
    years, level = requirements.min_years.value, requirements.seniority.value
    if years is not None and years > 1:
        text = f"Asks for {years:g}+ years of experience"
        return Block(f"{years:g}+ years of experience", cite(text, requirements.min_years))
    # These titles are never a first job, whatever years the post lists.
    if level in ("mid", "senior", "lead", "manager"):
        return Block(f"{level}-level experience", cite(f"The title is {level} level", requirements.seniority))
    if requirements.experienced.value and years is None and not requirements.internship.value:
        return Block("work experience", cite("Meant for experienced people", requirements.experienced))
    return None


def hard_blocks(
    place: Place, requirements: Requirements, profile: Mapping[str, Any], me: student.Stage
) -> list[Block]:
    blocks = []
    if place.ok is False:
        blocks.append(Block(place.missing or "a workable location", place.reason))
    else:
        permit = _work_permit_block(place, requirements, profile)
        if permit:
            blocks.append(permit)
    degree = requirements.degree.value
    if degree in student.LEVELS and student.LEVELS.index(degree) > student.LEVELS.index(me.level):
        name = "a PhD" if degree == "phd" else "a Master's degree"
        blocks.append(Block(name, cite(f"Needs {name} (completed or in progress)", requirements.degree)))
    college = requirements.college
    if college.value:
        text = f"Only for students of {college.value}"
        blocks.append(Block(f"being a student of {college.value}", cite(text, college)))
    experience = _experience_block(requirements)
    if experience:
        blocks.append(experience)
    return blocks


# --- Study stage ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Stage:
    eligibility: str
    reason: str
    missing: str | None = None


def _is_full_time_trainee(job: Mapping[str, Any], requirements: Requirements) -> bool:
    """A "Trainee" the board lists as full time, with no word about students, is an entry-level job."""
    title, kind = job["title"].lower(), (job.get("employment_type") or "").lower()
    about_students = (
        requirements.students.value or requirements.study_years.value or requirements.batch_years.value
    )
    return "trainee" in title and "intern" not in title and "full" in kind and not about_students


def _year_of_study_stage(requirements: Requirements, me: student.Stage) -> Stage | None:
    """What the named years of study say about me, or None when they say nothing."""
    named, found = requirements.study_years.value, requirements.study_years
    fit = student.compare(named, me) if named else None
    if fit is None:
        return None
    if fit == "open":
        who = "of any year" if "any" in named.open else None
        text = f"Internship open to students {who}" if who else f"Internship open to {me.name} students"
        return Stage("eligible_now", cite(text, found))
    if me.level != "bachelors":  # "2nd year students" means undergraduates
        return Stage("unclear", cite("Names years of study that may only mean undergraduates", found))
    if fit == "later":
        return Stage("eligible_later", cite("Internship for later-year students", found),
                     "being in a later year of study")  # fmt: skip
    return Stage("not_eligible", cite("Internship for students in earlier years", found),
                 "being in an earlier year of study")  # fmt: skip


_ALSO_GRADUATES = re.compile(r"(?i)\b(recent(ly)?|freshers?|pass(ed)?[- ]?outs?|graduates?)\b")


def _graduate_internship_stage(requirements: Requirements, mine: int, has_text: bool) -> Stage:
    """An internship, for someone who has finished the degree."""
    batches = requirements.batch_years.value
    if batches:
        if mine in batches:
            return Stage("eligible_now", cite(f"Open to your batch ({mine})", requirements.batch_years))
        listed = ", ".join(str(year) for year in batches)
        return Stage("not_eligible", cite(f"Internship for the {listed} batch, not {mine}", requirements.batch_years),
                     f"graduating in {listed}")  # fmt: skip
    if requirements.graduates.value or requirements.students_excluded.value:
        found = requirements.graduates if requirements.graduates.value else requirements.students_excluded
        return Stage("eligible_now", cite("Internship open to graduates", found))
    for found in (requirements.study_years, requirements.students):
        if found.value and _ALSO_GRADUATES.search(found.snippet):
            return Stage(
                "unclear", cite("Internship for students that may also take recent graduates", found)
            )
    studying = next((f for f in (requirements.study_years, requirements.students) if f.value), None)
    if studying or requirements.degree_status == "pursuing":
        return Stage("not_eligible", cite("Internship for people who are still studying", studying or requirements.degree),
                     "being a current student")  # fmt: skip
    if requirements.degree_status == "completed":
        return Stage("eligible_now", cite("Internship that asks for a completed degree", requirements.degree))
    if not has_text:
        return Stage("unclear", "Internship, but there is no description, so who can apply is unknown")
    return Stage("unclear", "Internship, but the post does not say whether graduates can apply")


def _internship_stage(
    requirements: Requirements, profile: Mapping[str, Any], has_text: bool, me: student.Stage
) -> Stage:
    if me.graduated:
        return _graduate_internship_stage(requirements, profile["graduation_year"], has_text)
    if requirements.students_excluded.value:
        text = cite("People still studying may not apply", requirements.students_excluded)
        return Stage("eligible_later", text, "a completed degree")
    batches, mine = requirements.batch_years.value, profile["graduation_year"]
    if requirements.graduates.value and not requirements.students.value and not batches:
        return Stage("eligible_later", cite("For people who have already graduated", requirements.graduates),
                     "a completed degree")  # fmt: skip
    if batches:
        if mine in batches:
            return Stage("eligible_now", cite(f"Open to your batch ({mine})", requirements.batch_years))
        listed = ", ".join(str(year) for year in batches)
        if max(batches) < mine:
            text = f"Internship for the {listed} batch; a later round may open for {mine}"
            return Stage("eligible_later", cite(text, requirements.batch_years), f"graduating in {listed}")
        return Stage("unclear", cite(f"Names batches {listed}, not {mine}", requirements.batch_years))
    if stage := _year_of_study_stage(requirements, me):
        return stage
    if requirements.degree_status == "completed" and not requirements.students.value:
        return Stage(
            "eligible_later", cite("Asks for a completed degree", requirements.degree), "a completed degree"
        )
    if me.level != "bachelors" and requirements.degree.value == "bachelors":
        text = "Internship for Bachelor's students; it does not say whether yours counts"
        return Stage("unclear", cite(text, requirements.degree))
    if requirements.students.value:
        return Stage(
            "eligible_now",
            cite("Internship for current students, no year limit stated", requirements.students),
        )
    if requirements.degree.value == "bachelors" and requirements.degree_status == "pursuing":
        return Stage(
            "eligible_now",
            cite("Internship for Bachelor's students, no year limit stated", requirements.degree),
        )
    if not has_text:
        return Stage("unclear", "Internship, but there is no description, so who can apply is unknown")
    return Stage("unclear", "Internship, but the post does not say which students or year of study can apply")


def _full_time_stage(requirements: Requirements, has_text: bool, me: student.Stage, mine: int) -> Stage:
    batches = requirements.batch_years.value
    if batches and mine in batches and (me.graduated or me.is_final):
        return Stage("eligible_now", cite(f"Job open to your batch ({mine})", requirements.batch_years))
    if batches and me.graduated:
        listed = ", ".join(str(year) for year in batches)
        return Stage("not_eligible", cite(f"Job for the {listed} batch, not {mine}", requirements.batch_years),
                     f"graduating in {listed}")  # fmt: skip
    evidence = None
    if requirements.min_years.value is not None:
        evidence = cite("Full-time role open with a year of experience or less", requirements.min_years)
    elif requirements.seniority.value == "entry":
        evidence = cite("Full-time entry-level role", requirements.seniority)
    elif requirements.graduates.value:
        evidence = cite("Full-time role for recent graduates", requirements.graduates)
    elif requirements.batch_years.value:
        evidence = cite("Full-time role for a graduating batch", requirements.batch_years)
    if evidence and me.graduated:
        return Stage("eligible_now", evidence)
    if evidence:
        return Stage("eligible_later", f"{evidence}. It needs a completed degree", "a completed degree")
    if not has_text:
        return Stage("unclear", "There is no description, so the experience needed is unknown")
    return Stage("unclear", "Full-time role that states no years of experience and has no senior title")


def decide(
    job: Mapping[str, Any], requirements: Requirements, profile: Mapping[str, Any], today: date
) -> Decision:
    """Label one posting for one student. `job` needs title, location, country, remote, description."""
    place = locate(job, requirements, profile)
    me = student.stage(profile, today)
    blocks = hard_blocks(place, requirements, profile, me)
    if blocks:
        reasons = [block.reason for block in blocks]
        if place.ok is not False:
            reasons.append(place.reason)
        missing = blocks[0].short if len(blocks) == 1 else None
        return Decision("not_eligible", reasons, missing, place.fit)

    has_text = bool((job.get("description") or "").strip())
    if requirements.internship.value and _is_full_time_trainee(job, requirements):
        text = "Full-time trainee job with no opening to students stated. It needs a completed degree"
        stage = (
            Stage("eligible_now", text)
            if me.graduated
            else Stage("eligible_later", text, "a completed degree")
        )
    elif requirements.internship.value:
        stage = _internship_stage(requirements, profile, has_text, me)
    else:
        stage = _full_time_stage(requirements, has_text, me, profile["graduation_year"])
    closes = job.get("deadline") or requirements.deadline.value
    if closes and closes < today and stage.eligibility != "unclear":
        stage = Stage("unclear", f"The stated deadline, {closes.isoformat()}, has passed")

    reasons = [stage.reason, place.reason]
    if place.ok is None:
        return Decision("unclear", [place.reason, stage.reason], None, place.fit)
    return Decision(stage.eligibility, reasons, stage.missing, place.fit)
