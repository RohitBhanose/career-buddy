"""Labelling stored postings: every column, idempotence and relabelling. All data is invented."""

from datetime import date, datetime

import pytest

from career_buddy.classify import pipeline
from career_buddy.storage.schema import TABLES

TODAY = date(2026, 12, 27)


def posting(job_id, title="Software Engineering Intern", description="", day=26, **extra):
    row = {
        "job_id": job_id, "company_id": "acme", "company_name": "Acme", "source": "greenhouse",
        "feed_id": "acme", "source_job_id": job_id, "title": title, "location": "Bengaluru",
        "description": description or "Requirements:\n- Pursuing a Bachelor's degree. Python. Go is a plus.",
        "url": "https://example.com/job", "content_hash": f"{job_id}-{day}", "private_only": False,
        "fetched_at": datetime(2026, 12, day, 6),
    }  # fmt: skip
    return row | extra


def labels(store):
    return {row["job_id"]: row for row in store.read("job_labels")}


def test_every_column_is_written_next_to_its_job(store):
    store.write("jobs", "2026-12-26", [posting("a")])

    counts = pipeline.classify_all(store, TODAY)

    assert counts == {"labelled": 1, "skipped": 0, "eligible_now": 1}
    assert store.partitions("job_labels") == ["2026-12-26"]
    row = labels(store)["a"]
    assert set(row) == set(TABLES["job_labels"].schema.names)
    assert (row["method"], row["eligibility"], row["internship"]) == (
        pipeline.method_version(),
        "eligible_now",
        True,
    )
    assert row["degree_required"] == "bachelors"
    assert "python" in row["skills_required"]
    assert "go" in row["skills_nice"]
    assert row["reasons"][-1].startswith("Role software")


def test_a_second_run_changes_nothing(store):
    store.write("jobs", "2026-12-26", [posting("a"), posting("b", title="Senior Engineer")])
    pipeline.classify_all(store, TODAY)
    before = store.read("job_labels")

    assert pipeline.classify_all(store, TODAY) == {"labelled": 0, "skipped": 2}
    assert store.read("job_labels") == before


def test_only_the_latest_version_of_a_job_is_labelled(store):
    store.write("jobs", "2026-12-25", [posting("a", day=25)])
    store.write("jobs", "2026-12-26", [posting("a", title="Senior Engineer")])

    pipeline.classify_all(store, TODAY)

    assert store.partitions("job_labels") == ["2026-12-26"]
    assert labels(store)["a"]["eligibility"] == "not_eligible"


def test_new_rules_version_relabels_everything(store, monkeypatch):
    store.write("jobs", "2026-12-26", [posting("a")])
    pipeline.classify_all(store, TODAY)

    monkeypatch.setattr(pipeline, "RULES_VERSION", "rules-next")

    assert pipeline.classify_all(store, TODAY)["labelled"] == 1
    assert labels(store)["a"]["method"].startswith("rules-next:")
    assert len(store.read("job_labels")) == 1


@pytest.mark.parametrize("name", ["dictionary_version", "rules_version"])
def test_a_changed_dictionary_relabels_everything(store, monkeypatch, name):
    store.write("jobs", "2026-12-26", [posting("a")])
    pipeline.classify_all(store, TODAY)
    module = pipeline.skills if name == "dictionary_version" else pipeline.roles

    monkeypatch.setattr(module, name, lambda: "changed")

    assert pipeline.classify_all(store, TODAY)["labelled"] == 1


def test_an_ai_improved_label_is_left_alone(store):
    store.write("jobs", "2026-12-26", [posting("a")])
    pipeline.classify_all(store, TODAY)
    improved = [row | {"method": f"{row['method']}+model-x"} for row in store.read("job_labels")]
    store.write("job_labels", "2026-12-26", improved)

    assert pipeline.classify_all(store, TODAY)["skipped"] == 1
    assert pipeline.classify_all(store, TODAY, only_new=False)["labelled"] == 1


def test_text_that_reverts_keeps_one_label(store):
    old = posting("a", day=25)
    store.write("jobs", "2026-12-25", [old])
    pipeline.classify_all(store, TODAY)
    store.write("jobs", "2026-12-26", [old | {"fetched_at": datetime(2026, 12, 26, 6)}])

    pipeline.classify_all(store, TODAY)

    assert [row["content_hash"] for row in store.read("job_labels")] == [old["content_hash"]]
    assert store.read("job_labels", "2026-12-25") == []


def test_the_run_is_logged(store):
    store.write("jobs", "2026-12-26", [posting("a")])
    pipeline.classify_all(store, TODAY)

    (run,) = store.read("runs")
    assert (run["source"], run["status"], run["rows"]) == ("classify", "ok", 1)


def test_editing_my_profile_relabels_everything(store, buddy_home):
    store.write("jobs", "2026-12-26", [posting("a", description="For the batch of 2028 only.")])
    pipeline.classify_all(store, TODAY)
    assert labels(store)["a"]["eligibility"] == "eligible_later"

    path = buddy_home / "config" / "profile.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("graduation_year: 2029", "graduation_year: 2028"), encoding="utf-8")

    assert pipeline.classify_all(store, TODAY)["labelled"] == 1
    assert labels(store)["a"]["eligibility"] == "eligible_now"


def test_a_label_is_worked_out_again_once_its_deadline_has_passed(store):
    store.write("jobs", "2026-12-26", [posting("a", deadline=date(2026, 12, 30))])
    pipeline.classify_all(store, TODAY)
    assert labels(store)["a"]["eligibility"] == "eligible_now"

    after = date(2026, 12, 31)
    assert pipeline.classify_all(store, after)["labelled"] == 1
    assert labels(store)["a"]["eligibility"] == "unclear"
    assert pipeline.classify_all(store, after)["skipped"] == 1
