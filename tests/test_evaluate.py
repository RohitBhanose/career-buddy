"""The evaluation itself: sampling ignores predictions, and the arithmetic is right."""

from __future__ import annotations

from career_buddy.classify.evaluate import STRATA, compare, draw_sample, stratum


def posting(number, title="Software Engineer", country="IN", remote=False, company="a"):
    return {
        "job_id": f"j{number:03}",
        "title": title,
        "country": country,
        "remote": remote,
        "company_id": company,
    }


def test_strata_use_only_title_and_place():
    assert stratum(posting(1, "Data Science Intern")) == "starter_near_tech"
    assert stratum(posting(1, "HR Intern")) == "starter_near_other"
    assert stratum(posting(1, "Data Science Intern", country="US")) == "starter_abroad"
    assert stratum(posting(1, "Associate Software Engineer")) == "junior_near"
    assert stratum(posting(1, "Internal Audit Manager", country="US")) == "anything"
    assert abs(sum(STRATA.values()) - 1) < 1e-9


def test_sample_is_repeatable_unique_and_respects_exclusions():
    rows = [posting(n, "Data Intern" if n % 3 else "Accountant", company=f"c{n % 7}") for n in range(300)]
    first = draw_sample(rows, 60, seed=1)
    ids = {row["job_id"] for row in first}
    assert [r["job_id"] for r in first] == [r["job_id"] for r in draw_sample(rows, 60, seed=1)]
    assert len(ids) == 60
    assert not ids & {row["job_id"] for row in draw_sample(rows, 60, seed=2, exclude=ids)}


def test_precision_and_recall():
    truth = ["eligible_now", "eligible_now", "unclear", "not_eligible"]
    guess = ["eligible_now", "unclear", "eligible_now", "not_eligible"]
    rows = [
        {"job_id": str(n), "title": "t", "true_eligibility": t, "true_role": "software"}
        for n, t in enumerate(truth)
    ]
    predicted = {
        str(n): {"eligibility": g, "role": "software" if n else "qa", "reasons": []}
        for n, g in enumerate(guess)
    }
    result = compare(rows, predicted)
    assert result["classes"]["eligible_now"] == {
        "precision": 0.5,
        "recall": 0.5,
        "predicted": 2,
        "actual": 2,
        "correct": 1,
    }
    assert result["eligibility_accuracy"] == 0.5 and result["role_accuracy"] == 0.75
    assert result["classes"]["eligible_later"]["precision"] is None
    assert result["error_types"] == {"eligible_now read as unclear": 1, "unclear read as eligible_now": 1}
