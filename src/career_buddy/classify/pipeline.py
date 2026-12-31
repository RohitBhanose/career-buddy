"""Label every stored posting and save the labels next to it in `job_labels`."""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Iterable, Mapping
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import date
from functools import partial
from typing import Any

from career_buddy import clock, config, runlog, student
from career_buddy.classify import requirements as reading
from career_buddy.classify import roles, skills
from career_buddy.classify.eligibility import decide
from career_buddy.speed import normal_speed
from career_buddy.storage.store import Store
from career_buddy.text import short_hash

# Change this whenever the rules in code change: every stored label is then worked out again.
RULES_VERSION = "rules-v6"
# Starting processes costs a few seconds, so only a first run or a change of rules uses them. Four leave
# the computer free for other things.
MANY, WORKERS = 1500, 4
# What eligibility reads from my profile. Editing one of these must change the stored labels too.
PROFILE_FIELDS = ("graduation_year", "onsite_cities", "open_to_remote", "work_authorisation")


def method_version(profile: Mapping[str, Any] | None = None, today: date | None = None) -> str:
    """What is stored in `method`. It also changes with `skills.yaml`, `roles.yaml`, my profile and my year of study."""
    profile = config.profile() if profile is None else profile
    me = student.stage(profile, today or clock.today_local())
    mine = short_hash(*(repr(profile.get(name)) for name in PROFILE_FIELDS), repr(me))[:6]
    return f"{RULES_VERSION}:{skills.dictionary_version()[:6]}:{roles.rules_version()[:6]}:{mine}"


def label_job(
    job: Mapping[str, Any], profile: Mapping[str, Any], today: date, method: str | None = None
) -> dict[str, Any]:
    """One `job_labels` row for one version of a posting."""
    title, description = job["title"], job.get("description") or ""
    written = job.get("posted_at") or job.get(
        "fetched_at"
    )  # "apply by 31 January" means the next one after this
    needs = reading.extract(
        title, description, job.get("employment_type"), written.date() if written else today
    )
    decision = decide(job, needs, profile, today)
    role, role_reason = roles.classify_role(title, description, job.get("department"), job.get("company_id"))
    required, nice = skills.split_required(description)
    required = sorted(set(required) | set(skills.find_skills(title)))
    nice = sorted(set(nice) - set(required))
    return {
        "job_id": job["job_id"],
        "content_hash": job["content_hash"],
        "role": role,
        "skills": sorted(set(required) | set(nice)),
        "skills_required": required,
        "skills_nice": nice,
        "min_years": needs.min_years.value,
        "seniority": needs.seniority.value,
        "degree_required": needs.degree.value,
        "batch_years": needs.batch_years.value or [],
        "internship": needs.internship.value,
        "duration_text": needs.duration.value,
        "pay_text": needs.pay.value,
        "deadline": job.get("deadline") or needs.deadline.value,
        "location_fit": decision.location_fit,
        "visa_text": needs.visa.snippet or needs.restricted_to.snippet or None,
        "eligibility": decision.eligibility,
        "missing_one": decision.missing_one,
        "reasons": [*decision.reasons, f"Role {role}: {role_reason}"],
        "method": method or method_version(profile, today),
    }


def _latest_versions(store: Store) -> dict[str, tuple[str, dict[str, Any]]]:
    """job_id -> (partition it was read from, newest version of the posting)."""
    latest: dict[str, tuple[str, dict[str, Any]]] = {}
    for partition in store.partitions("jobs"):
        for row in store.read("jobs", partition):
            known = latest.get(row["job_id"])
            if known is None or row["fetched_at"] >= known[1]["fetched_at"]:
                latest[row["job_id"]] = (partition, row)
    return latest


def _stored_labels(store: Store, today: date) -> dict[tuple[str, str], tuple[str, str]]:
    """(job_id, content_hash) -> (partition, method) for every label already saved.

    A label whose deadline has passed since gets an empty method, so that it is worked out again.
    """
    found = {}
    for partition in store.partitions("job_labels"):
        for row in store.read("job_labels", partition):
            expired = (
                row["deadline"] and row["deadline"] < today and row["eligibility"].startswith("eligible")
            )
            found[(row["job_id"], row["content_hash"])] = (partition, "" if expired else row["method"])
    return found


def _drop_labels(store: Store, moved: dict[str, set[tuple[str, str]]]) -> None:
    """A posting whose text reverted now lives in a newer file; its old label must not stay twice."""
    for partition, keys in moved.items():
        kept = [
            r for r in store.read("job_labels", partition) if (r["job_id"], r["content_hash"]) not in keys
        ]
        store.write("job_labels", partition, kept)


def _label_each(
    jobs: list[dict[str, Any]], profile: Mapping[str, Any], today: date, version: str
) -> Iterable[dict[str, Any]]:
    """One label per job, in the same order. Thousands of them are shared out over a few processes."""
    label = partial(label_job, profile=profile, today=today, method=version)
    if len(jobs) < MANY:
        yield from map(label, jobs)
        return
    workers = max(1, min(WORKERS, (os.cpu_count() or 2) - 1))
    done = 0
    try:
        with ProcessPoolExecutor(workers, initializer=normal_speed) as pool:
            for found in pool.map(label, jobs, chunksize=100):
                yield found
                done += 1
    except BrokenProcessPool:  # a helper was ended from outside, for example when memory ran out
        yield from map(label, jobs[done:])


def classify_all(
    store: Store | None = None, today: date | None = None, only_new: bool = True
) -> dict[str, int]:
    """Label the newest version of each job. With `only_new`, skip those already labelled by these rules.

    Returns how many were labelled, how many were skipped, and the count of each eligibility class
    among the newly labelled.
    """
    store, today = store or Store(), today or clock.today_local()
    counts: Counter[str] = Counter(labelled=0, skipped=0)
    with runlog.record("classify", store) as run:
        profile = config.profile()
        stored = _stored_labels(store, today)
        version = method_version(profile, today)
        rows: dict[str, list[dict[str, Any]]] = {}
        moved: dict[str, set[tuple[str, str]]] = {}
        waiting: list[tuple[str, dict[str, Any]]] = []
        for partition, job in _latest_versions(store).values():
            key = (job["job_id"], job["content_hash"])
            old_partition, method = stored.get(key, (None, ""))
            # "<version>+model" is a current label that the optional AI step has since improved.
            if only_new and old_partition == partition and method.split("+")[0] == version:
                counts["skipped"] += 1
                continue
            if old_partition and old_partition != partition:
                moved.setdefault(old_partition, set()).add(key)
            waiting.append((partition, job))
        labels = _label_each([job for _, job in waiting], profile, today, version)
        for (partition, _), label in zip(waiting, labels, strict=True):
            rows.setdefault(partition, []).append(label)
            counts["labelled"] += 1
            counts[label["eligibility"]] += 1
        _drop_labels(store, moved)
        for partition, found in rows.items():
            store.upsert("job_labels", partition, found)
        run.rows = counts["labelled"]
    return dict(counts)
