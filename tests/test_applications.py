"""The application tracker keeps history and reminds me."""

from __future__ import annotations

from datetime import timedelta

import pytest
from test_match import TODAY, posting, seed

from career_buddy.coach import applications
from career_buddy.storage import rebuild as rb


def add(store, status="applied", **changes):
    values = {
        "job_id": None, "company": "Acme", "title": "Data Intern", "url": "https://jobs.test/1",
        "status": status, "notes": None, "follow_up_on": None, "today": TODAY,
    } | changes  # fmt: skip
    return applications.add(store, **values)


def listed(store):
    with rb.memory_db(store) as db:
        return applications.list_applications(db)


def due(store, day):
    with rb.memory_db(store) as db:
        return applications.due_follow_ups(db, day)


def test_applying_sets_a_reminder_ten_days_later(store):
    add(store)
    assert listed(store)[0]["follow_up_on"] == TODAY + timedelta(days=10)
    assert due(store, TODAY + timedelta(days=9)) == []
    assert len(due(store, TODAY + timedelta(days=10))) == 1


def test_saved_has_no_reminder_until_applied(store):
    app_id = add(store, status="saved")
    assert listed(store)[0]["follow_up_on"] is None
    row = applications.update(store, app_id, status="applied", today=TODAY + timedelta(days=2))
    assert row["follow_up_on"] == TODAY + timedelta(days=12)


def test_updates_are_appended_never_overwritten(store):
    app_id = add(store)
    applications.update(store, app_id, notes="sent a portfolio", today=TODAY)
    applications.update(store, app_id, status="interview", today=TODAY)
    history = store.read("application_log")
    assert len(history) == 3
    current = listed(store)
    assert len(current) == 1
    assert (current[0]["status"], current[0]["notes"]) == ("interview", "sent a portfolio")


def test_rejected_applications_are_not_chased(store):
    app_id = add(store)
    applications.update(store, app_id, status="rejected", today=TODAY)
    assert due(store, TODAY + timedelta(days=30)) == []


def test_bad_input_is_refused(store):
    add(store)
    with pytest.raises(ValueError, match="already tracked"):
        add(store)
    with pytest.raises(ValueError, match="status"):
        add(store, status="hired", url="https://jobs.test/2")
    with pytest.raises(ValueError, match="http"):
        add(store, url="javascript:alert(1)")
    with pytest.raises(ValueError, match="no application"):
        applications.update(store, "nope", status="offer", today=TODAY)


def test_a_stored_job_id_fills_in_the_details(store):
    job = posting(1)
    seed(store, [job])
    add(store, job_id=job["job_id"], company=None, title=None, url=None)
    row = listed(store)[0]
    assert (row["company_name"], row["title"], row["url"]) == ("Acme", job["title"], job["url"])
