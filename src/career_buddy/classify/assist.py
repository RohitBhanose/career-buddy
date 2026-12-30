"""Ask the optional AI about jobs the rules left as `unclear`. Does nothing unless it is switched on."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from career_buddy import clock, config, geo, student
from career_buddy.llm import LLM
from career_buddy.models import ELIGIBILITY
from career_buddy.storage.store import Store

_NEEDS = {
    "bachelors": "needs a Master's or PhD, more than",
    "masters": "needs a PhD, more than",
    "phd": "needs more than",
}


def instructions(profile: Mapping[str, Any], today: date) -> str:
    """The question, about the student in the profile. No name, city or contact detail goes into it."""
    me = student.stage(profile, today)
    country = geo.COUNTRIES.get(profile["country"], profile["country"])
    course = " ".join(filter(None, (profile.get("course"), profile.get("field")))) or profile["degree"]
    year = profile["graduation_year"]
    if me.graduated:
        who = f"a {course} graduate in {country}, who graduated in {year},"
        now = "a job or internship open to recent graduates today"
        later = "not used for this person"
        never = f"only for people still studying, {_NEEDS[me.level]}"
    else:
        who = f"a {me.name} {course} student in {country}, graduating in {year},"
        now = "an internship open to them today"
        later = "for final-year students or graduates"
        if me.is_final:
            now, later = f"{now}, or a job for the {year} batch", "for people who have graduated"
        never = _NEEDS[me.level]
    return (
        f"Decide whether {who} can apply for this job. They can only work in {country} or remotely. "
        f"eligible_now: {now}. eligible_later: {later}. not_eligible: {never} one year of experience, a senior "
        f"title, or work outside {country}. unclear: the text does not say. Quote the sentence that decided it."
    )


# `seniority` values a student can hold. In the first full run nearly every other post was a "no".
STUDENT_LEVELS = ("intern", "entry")
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "eligibility": {"type": "string", "enum": list(ELIGIBILITY)},
        "quote": {"type": "string"},
    },
    "required": ["eligibility", "quote"],
    "additionalProperties": False,
}


def apply_answer(
    label: dict[str, Any], answer: dict[str, Any] | None, posting: str, model: str
) -> dict[str, Any]:
    """Accept an answer only if it is a known class and its quote really appears in the posting."""
    if not answer or answer["eligibility"] not in ELIGIBILITY or answer["eligibility"] == "unclear":
        return label
    quote = " ".join(answer["quote"].split())
    if len(quote) < 15 or quote.lower() not in " ".join(posting.split()).lower():
        return label
    return label | {
        "eligibility": answer["eligibility"],
        "reasons": [*(label["reasons"] or []), f'AI suggestion ({model}), based on: "{quote[:200]}"'],
        "method": f"{label['method']}+{model}",
    }


def worth_asking(label: dict[str, Any]) -> bool:
    """Each question uses some of my Claude plan, so ask only about unclear tech posts at student level."""
    return (
        label["eligibility"] == "unclear"
        and label["role"] != "not_tech"
        and bool(label["internship"] or label["seniority"] in STUDENT_LEVELS)
    )


def resolve_unclear(store: Store | None = None, llm: LLM | None = None) -> int:
    """Re-label the jobs that are `worth_asking` about, up to the daily cap. Returns how many changed."""
    llm = llm or LLM()
    if not llm.enabled:
        return 0
    store, changed = store or Store(), 0
    question = instructions(config.profile(), clock.today_local())
    for partition in store.partitions("job_labels"):
        postings = {(row["job_id"], row["content_hash"]): row for row in store.read("jobs", partition)}
        labels = store.read("job_labels", partition)
        for index, label in enumerate(labels):
            posting = postings.get((label["job_id"], label["content_hash"]))
            if not worth_asking(label):
                continue
            if not posting or not posting["description"]:
                continue
            text = f"{posting['title']}\n{posting['location']}\n{posting['description']}"
            updated = apply_answer(label, llm.ask(question, text, SCHEMA), text, llm.model)
            changed += updated is not label
            labels[index] = updated
        store.write("job_labels", partition, labels)
    return changed
