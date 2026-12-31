"""The daily pipeline keeps going when a step breaks, and says so."""

from __future__ import annotations

import inspect
from datetime import date, datetime, timedelta

from career_buddy import clock, pipeline
from career_buddy.runlog import record


def test_a_crashing_step_is_reported_not_raised(store):
    def boom():
        raise ValueError("broken")

    result = pipeline.run_step("Bad", boom, store, clock.utcnow())
    assert result.status == "failed" and "broken" in result.detail


def test_step_status_comes_from_the_run_log(store):
    def mixed():
        with record("one", store) as run:
            run.rows = 5
        with record("two", store):
            raise RuntimeError("HTTP 503")

    result = pipeline.run_step("Mixed", mixed, store, clock.utcnow())
    assert result.status == "partial"
    assert "5 rows from 1 of 2 sources" in result.detail and "two" in result.detail


def test_skipped_step(store):
    def skip():
        with record("adzuna", store) as run:
            run.status, run.error = "skipped", "no key"

    result = pipeline.run_step("Adzuna", skip, store, clock.utcnow())
    assert (result.status, result.detail) == ("skipped", "no key")


def test_daily_runs_every_step_even_if_all_break(store, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(pipeline, "collect_steps", lambda *_: [("Source A", broken), ("Source B", broken)])
    for name in ("classify", "update_predictions", "write_digest"):
        monkeypatch.setattr(pipeline, name, broken)
    results = {step.name: step.status for step in pipeline.daily(store)}
    assert results["Source A"] == results["Source B"] == results["Daily digest"] == "failed"
    assert results["Rebuild database"] == results["Rebuild after digest"] == "ok"


def test_every_collector_is_given_a_date_or_a_time_as_it_asks(store, monkeypatch):
    """A date where a time is needed (or the reverse) only fails on a real run, so check it here."""
    from career_buddy import collect
    from career_buddy.companies import events, headcount
    from career_buddy.sources import (
        adzuna,
        email_alerts,
        gdelt,
        hackernews,
        himalayas,
        hiring_lab,
        hn_jobs,
        news_feeds,
        student_list,
        warn,
    )

    targets = [(collect, "collect_boards"), (collect, "collect_directory"), (events, "build_events")]
    sources = (
        adzuna,
        email_alerts,
        gdelt,
        hackernews,
        himalayas,
        hiring_lab,
        hn_jobs,
        news_feeds,
        student_list,
    )
    targets += [(module, "collect") for module in (*sources, headcount, warn)]
    called = []
    for module, name in targets:
        signature = inspect.signature(getattr(module, name))

        def fake(*args, _signature=signature, _name=module.__name__, **kwargs):
            given = _signature.bind(*args, **kwargs).arguments
            assert ("now" in given) != ("today" in given), _name
            if "now" in given:
                assert isinstance(given["now"], datetime), _name
            else:
                assert type(given["today"]) is date, _name
            called.append(_name)

        monkeypatch.setattr(module, name, fake)
    for _name, action in pipeline.collect_steps(store, client=None, now=clock.utcnow()):
        action()
    assert len(called) == len(targets) + 1  # the directory is read in two steps


def test_steps_after_midnight_utc_still_see_their_run_log(store, monkeypatch):
    started = clock.utcnow() - timedelta(days=1)

    def failing():
        with record("late", store):
            raise RuntimeError("HTTP 503")

    assert pipeline.run_step("Late", failing, store, started).status == "failed"


def test_each_weekly_dataset_is_checked_on_its_own(store):
    with record("indeed_ai_share", store) as run:
        run.rows = 1
    now = clock.utcnow()
    assert pipeline.days_since_success(store, "indeed_ai_share", now) < 1
    assert pipeline.days_since_success(store, "indeed_postings", now) == float("inf")
