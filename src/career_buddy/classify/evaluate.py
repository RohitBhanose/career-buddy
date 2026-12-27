"""Measure the classifier against postings that were read and labelled blind.

1. `draw_sample` picks postings by title words, location and source only. It never looks at the
   classifier's answer, so the sample cannot favour it.
2. Each posting is read and labelled in `tests/fixtures/labelled_jobs.csv` before its prediction is seen.
3. `evaluate` compares. The `tune` part may be studied while improving rules; `heldout_N` parts may not.
"""

from __future__ import annotations

import csv
import json
import random
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from career_buddy import clock, config
from career_buddy.models import ELIGIBILITY
from career_buddy.storage.store import Store

FIELDS = (
    "split", "job_id", "content_hash", "source", "company", "title", "location", "url",
    "true_eligibility", "true_role", "snippet", "note",
)  # fmt: skip
STARTER = re.compile(
    r"\b(intern(ship)?s?|trainee|apprentice|graduate|fresher|campus|student|new grad|working student|co-?op)\b",
    re.I,
)
JUNIOR = re.compile(r"\b(junior|jr|associate|entry|early career|analyst|engineer i|sde ?-?1|sde i)\b", re.I)
TECH = re.compile(
    r"\b(software|engineer|developer|data|machine learning|ml|ai|research|security|devops|sre|cloud|qa|test|"
    r"android|ios|frontend|backend|full.?stack|platform|embedded|firmware|analytics|scientist)\b",
    re.I,
)

# Share of the sample taken from each group. Starter roles in reach are rare but matter most, so they
# are over-sampled; the reported precision and recall are therefore for this mix, not for all postings.
STRATA = {
    "starter_near_tech": 0.30,
    "starter_near_other": 0.08,
    "starter_abroad": 0.12,
    "junior_near": 0.15,
    "tech_india": 0.15,
    "tech_abroad": 0.12,
    "anything": 0.08,
}


def latest_versions(store: Store) -> list[dict[str, Any]]:
    """Newest stored text of every posting."""
    newest: dict[str, dict[str, Any]] = {}
    for row in store.read("jobs"):
        if row["job_id"] not in newest or row["fetched_at"] >= newest[row["job_id"]]["fetched_at"]:
            newest[row["job_id"]] = row
    return [newest[key] for key in sorted(newest)]


def stratum(row: dict[str, Any]) -> str:
    """Group a posting using only its title and place."""
    near = row["country"] == "IN" or (row["remote"] and row["country"] is None)
    tech = bool(TECH.search(row["title"]))
    if STARTER.search(row["title"]):
        if near:
            return "starter_near_tech" if tech else "starter_near_other"
        return "starter_abroad"
    if near and JUNIOR.search(row["title"]):
        return "junior_near"
    if tech:
        return "tech_india" if near else "tech_abroad"
    return "anything"


def draw_sample(
    rows: list[dict[str, Any]], size: int, seed: int, exclude: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """Random sample per stratum, spread over companies. Unfilled places go to the next groups."""
    skip, chooser = set(exclude), random.Random(seed)
    groups: dict[str, list[dict[str, Any]]] = {name: [] for name in STRATA}
    for row in rows:
        if row["job_id"] not in skip:
            groups[stratum(row)].append(row)
    picked: list[dict[str, Any]] = []
    for name, share in STRATA.items():
        chooser.shuffle(groups[name])
        # Take one per company first, then second ones, so that one large employer cannot dominate.
        turn: Counter[str] = Counter()
        ordered = []
        for row in groups[name]:
            ordered.append((turn[row["company_id"]], len(ordered), row))
            turn[row["company_id"]] += 1
        groups[name] = [row for _, _, row in sorted(ordered, key=lambda item: item[:2])]
        want = round(size * share)
        picked += groups[name][:want]
        groups[name] = groups[name][want:]
    spare = [row for name in STRATA for row in groups[name]]
    picked += spare[: max(0, size - len(picked))]
    return picked[:size]


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def compare(rows: list[dict[str, str]], predicted: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Precision and recall per eligibility class, plus role accuracy, for one split."""
    pairs = [(row["true_eligibility"], predicted[row["job_id"]]["eligibility"], row) for row in rows]
    classes = {}
    for name in ELIGIBILITY:
        said = sum(guess == name for _, guess, _ in pairs)
        true = sum(truth == name for truth, _, _ in pairs)
        both = sum(truth == guess == name for truth, guess, _ in pairs)
        classes[name] = {
            "precision": _ratio(both, said), "recall": _ratio(both, true),
            "predicted": said, "actual": true, "correct": both,
        }  # fmt: skip
    errors = [
        {"job_id": row["job_id"], "title": row["title"], "true": truth, "predicted": guess,
         "reasons": list(predicted[row["job_id"]]["reasons"] or [])[:3]}
        for truth, guess, row in pairs
        if truth != guess
    ]  # fmt: skip
    role_rows = [row for row in rows if row["true_role"]]
    role_hits = sum(predicted[row["job_id"]]["role"] == row["true_role"] for row in role_rows)
    return {
        "size": len(rows),
        "eligibility_accuracy": _ratio(sum(t == g for t, g, _ in pairs), len(pairs)),
        "role_accuracy": _ratio(role_hits, len(role_rows)),
        "classes": classes,
        "error_types": dict(Counter(f"{e['true']} read as {e['predicted']}" for e in errors).most_common()),
        "errors": errors,
    }


def labels_path() -> Path:
    return Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "labelled_jobs.csv"


def read_labels(path: Path | None = None) -> list[dict[str, str]]:
    with (path or labels_path()).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def predict(rows: list[dict[str, str]], store: Store) -> dict[str, dict[str, Any]]:
    """Run today's rules on the exact text version that was labelled."""
    from career_buddy.classify.pipeline import label_job

    wanted = {(row["job_id"], row["content_hash"]) for row in rows}
    found = {}
    for job in store.read("jobs"):
        if (job["job_id"], job["content_hash"]) in wanted:
            found[job["job_id"]] = label_job(job, config.profile(), job["fetched_at"].date())
    missing = {job_id for job_id, _ in wanted} - set(found)
    if missing:
        raise LookupError(
            f"{len(missing)} labelled postings are no longer stored, for example {min(missing)}"
        )
    return found


def evaluate(split: str, store: Store | None = None) -> dict[str, Any]:
    rows = [row for row in read_labels() if row["split"] == split]
    return compare(rows, predict(rows, store or Store()))


def save(result: dict[str, Any], split: str, rules_version: str, store: Store | None = None) -> Path:
    """Append this measurement to the saved history; earlier rounds are kept, good or bad."""
    path = (store or Store()).root / "evaluations" / "eligibility.json"
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"rounds": []}
    saved["rounds"].append(
        {"evaluated_at": clock.utcnow().isoformat(), "split": split, "rules": rules_version, **result}
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return path
