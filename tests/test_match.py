"""Match score: the weights, what counts as a match, and what gets ranked at all."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from career_buddy import config
from career_buddy.coach import match
from career_buddy.storage import rebuild as rb
from career_buddy.storage.schema import TABLES

TODAY = date(2026, 3, 10)
FETCHED = datetime(2026, 3, 10, 6, 0)


def posting(number, **changes):
    """One made-up posting with its label, as a flat dictionary."""
    company = changes.get("company_id", "acme")
    base = {
        "job_id": f"greenhouse:{company}:{number}", "company_id": company, "company_name": company.title(),
        "source": "greenhouse", "feed_id": company, "source_job_id": str(number),
        "title": f"Data Intern {number}", "location": "Bengaluru", "country": "IN", "remote": False,
        "description": "Made up for a test.", "url": f"https://jobs.test/{company}/{number}",
        "posted_at": FETCHED - timedelta(days=1), "deadline": None, "private_only": False,
        "content_hash": f"h{number}", "fetched_at": FETCHED, "first_seen": FETCHED,
        "role": "data_engineer", "skills_required": ["python"], "skills_nice": [],
        "min_years": None, "degree_required": None, "batch_years": [], "internship": True,
        "eligibility": "eligible_now", "missing_one": None, "location_fit": "profile_city", "reasons": [],
    }  # fmt: skip
    row = base | changes
    row["skills"] = sorted({*row["skills_required"], *row["skills_nice"]})
    return row


def seed(store, rows, day=TODAY):
    """Write postings, their labels and one successful snapshot per feed."""
    for table in ("jobs", "job_labels"):
        columns = TABLES[table].schema.names
        store.upsert(table, day, [{k: row[k] for k in columns if k in row} for row in rows])
    feeds: dict[str, list[str]] = {}
    for row in rows:
        feeds.setdefault(row["feed_id"], []).append(row["job_id"])
    store.upsert("job_snapshots", day, [
        {"date": day, "company_id": feed, "source": "greenhouse", "fetch_ok": True, "open_job_ids": ids,
         "note": None, "fetched_at": datetime.combine(day, datetime.min.time())}
        for feed, ids in feeds.items()
    ])  # fmt: skip


def score(job, label_points=5):
    return match.score_job(job, config.profile(), label_points, TODAY)


def test_weights_sum_to_100_and_a_perfect_job_reaches_it(buddy_home):
    assert sum((match.SKILL_POINTS, match.ROLE_POINTS, match.LOCATION_POINTS,
                match.FRESHNESS_POINTS, match.COMPANY_POINTS)) == 100  # fmt: skip
    assert score(posting(1), label_points=10).total == 100


def test_required_skills_count_double(buddy_home):
    required_python = posting(1, skills_required=["python"], skills_nice=["spark"])
    required_spark = posting(2, skills_required=["spark"], skills_nice=["python"])
    assert score(required_python).parts["skills"] == round(40 * 2 / 3, 1)
    assert score(required_spark).parts["skills"] == round(40 * 1 / 3, 1)


def test_a_skill_being_learned_counts_half(buddy_home):
    result = score(posting(1, skills_required=["sql"]))
    assert result.parts["skills"] == 20
    assert result.matched == ["sql"]
    assert "learning SQL" in result.why


def test_missing_skills_are_listed(buddy_home):
    result = score(posting(1, skills_required=["python", "spark"]))
    assert result.matched == ["python"]
    assert result.missing == ["spark"]


def test_role_points_follow_my_order(buddy_home):
    points = [score(posting(1, role=role)).parts["role"] for role in config.profile()["preferred_roles"]]
    assert points[0] == 20
    assert points == sorted(points, reverse=True) and min(points) > 0
    assert score(posting(1, role="frontend")).parts["role"] == 0


def test_location_points(buddy_home):
    fits = ("remote", "profile_city", "india_city_unstated", "unknown", "abroad")
    points = [score(posting(1, location_fit=fit)).parts["location"] for fit in fits]
    assert points == [15, 15, 8, 5, 0]


def test_freshness_is_capped_without_a_posting_date(buddy_home):
    assert score(posting(1)).parts["freshness"] == 15
    assert score(posting(1, posted_at=FETCHED - timedelta(days=90))).parts["freshness"] == 0
    assert score(posting(1, posted_at=None)).parts["freshness"] == 7.5


def test_post_without_recognised_skills_never_outranks_a_real_match(store):
    vague = posting(1, skills_required=[])
    weak = posting(2, skills_required=["python", "spark", "kafka", "aws"], role="backend",
                   location_fit="unknown", posted_at=FETCHED - timedelta(days=50))  # fmt: skip
    seed(store, [vague, weak])
    with rb.memory_db(store) as db:
        ranked = match.rank(db, TODAY)
    assert score(vague).parts["skills"] == 0
    assert score(vague).total > score(weak).total
    assert [item.job["job_id"] for item in ranked] == [weak["job_id"], vague["job_id"]]


def test_rank_filters_eligibility_non_tech_and_past_deadlines(store):
    seed(store, [
        posting(1),
        posting(2, eligibility="not_eligible"),
        posting(3, role="not_tech"),
        posting(4, deadline=TODAY - timedelta(days=1)),
        posting(5, eligibility="unclear"),
    ])  # fmt: skip
    with rb.memory_db(store) as db:
        assert [item.job["source_job_id"] for item in match.rank(db, TODAY)] == ["1"]
        assert match.rank(db, TODAY)[0].score.parts["company"] == 5  # not on the watchlist
        unclear = match.rank(db, TODAY, eligibility=("unclear",))
        assert [item.job["source_job_id"] for item in unclear] == ["5"]


def test_city_copies_of_one_opening_are_grouped_but_levels_are_not(buddy_home):
    jobs = [
        posting(1, title="Data Intern - Bengaluru", location="Bengaluru"),
        posting(2, title="Data Intern (Pune)", location="Pune"),
        posting(3, title="Data Intern II", location="Pune"),
    ]
    items = [match.ScoredJob(job, score(job)) for job in jobs]
    assert [len(group) for group in match.group_openings(items)] == [2, 1]
