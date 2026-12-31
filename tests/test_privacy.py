"""With `PUBLIC_MODE=1` nothing private reaches any page. Markers are planted in every private place."""

from __future__ import annotations

import json

import pytest
import yaml
from made_up_me import ONE_PIXEL
from test_dashboard import (  # noqa: F401
    PAGE,
    fresh_caches,
    job,
    label,
    made_up_jobs,
    row,
    seed,
    shrink_watchlist,
)

from career_buddy import clock, config
from career_buddy.apply import forms
from career_buddy.me import vault
from career_buddy.me.pdf import Printed
from dashboard import check, data

# Each marker must show up somewhere in the private view and nowhere in the public one.
MARKERS = {
    "adzuna title": "Zzadzunatitle Analyst",
    "adzuna company": "Zzadzunaco Labs",
    "adzuna url": "https://zzadzunaurl.example.com/1",
    "student title": "Zzstudenttitle Intern",
    "student company": "Zzstudentco",
    "student url": "https://zzstudenturl.example.com/1",
    "email title": "Zzemailtitle Trainee",
    "email company": "Zzemailco",
    "email url": "https://zzemailurl.example.com/1",
    "private description": "Zzprivatedescription",
    "public description": "Zzpublicdescription",
    "eligibility reason": "Zzreasonquote",
    "profile name": "Zzprofilename",
    "profile skill": "Zzprofileskill",
    "application company": "Zzappliedco",
    "application note": "Zzapplicationnote",
    "digest": "Zzdigesttext",
    "forum title": "Zzforumtitle Engineer",
    "forum company": "Zzforumco",
    "forum url": "https://zzforumurl.example.com/1",
    "private run error": "Zzadzunarunerror",
    "public run error": "Zzpublicrunerror",
    "evaluation file": "Zzevaluationtitle",
    "remote title": "Zzremotetitle Intern",
    "remote company": "Zzremoteco",
    "remote url": "https://zzremoteurl.example.com/1",
    "unlisted source company": "Zzunlistedco",
    "resume name": "Zzresumeperson Testname",
    "resume line": "Zzresumeline built a parser in Python",
    "email address": "zzmyemail@example.com",
    "phone": "+91 98765 00000",
    "kept answer": "Zzkeptanswer, I am a student",
    "repository": "zzrepository",
}
# Kept only in snapshot rows, posting ids and parts of the profile that no page draws.
ID_MARKERS = ("zzremoteslug", "zzunlistedslug", "zzprofilecity", "zzprofiledegree", "zzprofilegraduation")
PRINTED = Printed(b"%PDF-1.4", ONE_PIXEL, 1, 0)  # no browser is needed to look for leaks
FULL_POSTS = ("g0", "a1")  # one public and one private posting whose text the test opens


def private_job(source: str, feed: str, job_id: str, key: str, **over) -> dict:
    return job(
        job_id,
        source,
        feed,
        f"{key}-co",
        MARKERS[f"{key} company"],
        MARKERS[f"{key} title"],
        url=MARKERS[f"{key} url"],
        description=f"{MARKERS['private description']} " * 80,
        deadline=clock.today_local(),
        **over,
    )


def plant_my_files() -> None:
    """A resume, contact details, an answer and a repository, as the My resume page leaves them."""
    vault.write_text(
        data.RESUME,
        f"# {MARKERS['resume name']}\n{MARKERS['email address']} | {MARKERS['phone']}\n\n"
        f"## Projects\n### Parser | Python | 2026\n- {MARKERS['resume line']}\n",
    )
    forms.save_details({"email": MARKERS["email address"], "phone": MARKERS["phone"]})
    forms.remember(forms.Question("k", "Notice period?", "text", True), MARKERS["kept answer"])
    repository = {"name": MARKERS["repository"], "proof": {"python": "90% of the code"}, "mentioned": []}
    repository |= {"url": "https://github.com/zz/zz", "description": "", "pushed_at": "2026-01-01T00:00:00Z"}
    read_at = clock.utcnow().isoformat()
    code = {"user": "zzgithubuser", "read_at": read_at, "own": 1, "forks": 0, "unread": []}
    vault.write_json(data.GITHUB, code | {"repos": [repository]})


@pytest.fixture
def planted(store, monkeypatch):
    shrink_watchlist()
    plant_my_files()
    monkeypatch.setattr(data.pdf, "print_first_that_fits", lambda versions: PRINTED)
    jobs, labels = made_up_jobs()
    jobs[0]["description"] = f"{MARKERS['public description']} " * 80
    labels[0]["reasons"] = [f'open: "{MARKERS["eligibility reason"]}"']
    private = [
        private_job("adzuna", "adzuna", "a1", "adzuna", private_only=True),
        private_job("student_list", "student_list_intern", "s1", "student"),
        private_job("email", "email_alerts", "m1", "email"),
        private_job("hackernews_jobs", "hackernews_jobs", "h1", "forum", private_only=True),
        private_job("himalayas", "himalayas_india", ID_MARKERS[0], "remote", private_only=True),
        # A source nobody has listed yet is private as soon as its rows say so.
        job(
            ID_MARKERS[1],
            "newsource",
            "newsource_feed",
            "unlisted-co",
            MARKERS["unlisted source company"],
            "Engineer",
            private_only=True,
        ),
    ]
    seed(store, jobs + private, labels + [label(posting) for posting in private])
    now, today = clock.utcnow(), clock.today_local()

    store.upsert(
        "runs",
        clock.today_utc(),
        [
            row(
                "runs",
                run_id=run_id,
                source=source,
                started_at=now,
                finished_at=now,
                status="failed",
                rows=0,
                error=MARKERS[marker],
            )
            for run_id, source, marker in (
                ("r2", "adzuna", "private run error"),
                ("r3", "news_feeds", "public run error"),
                ("r4", "himalayas", "private run error"),
            )
        ],
    )
    store.write(
        "application_log",
        "applications",
        [
            row(
                "application_log",
                app_id="x1",
                updated_at=now,
                company_name=MARKERS["application company"],
                title="Intern",
                status="applied",
                status_date=today,
                follow_up_on=today,
                notes=MARKERS["application note"],
            )
        ],
    )
    store.write("digest_log", today, [row("digest_log", job_id="g1", shown_on=today, section="top", rank=1)])

    path = config.home() / "config" / "profile.yaml"
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    profile["name"] = MARKERS["profile name"]
    profile["skills_known"] = ["python", MARKERS["profile skill"]]
    profile["onsite_cities"] = ["Bengaluru", ID_MARKERS[2]]
    profile["degree"], profile["expected_graduation"] = ID_MARKERS[3], ID_MARKERS[4]
    profile["defaults_to_confirm"] = []
    path.write_text(yaml.safe_dump(profile), encoding="utf-8")

    report = config.reports_dir() / "daily" / f"{today.isoformat()}.md"
    report.parent.mkdir(parents=True)
    report.write_text(f"# Digest\n\n{MARKERS['digest']}\n", encoding="utf-8")
    evaluation = config.data_dir() / "evaluations" / "eligibility.json"
    evaluation.parent.mkdir(parents=True)
    evaluation.write_text(json.dumps({"worst_miss": MARKERS["evaluation file"]}), encoding="utf-8")
    return store


def everything_private_shows() -> str:
    """All text of all pages in the private view, with two full posts opened."""
    pieces = list(check.page_texts(False).values())
    with check.public_mode(False):
        app = check.open_page(PAGE["Jobs"])
        for job_id in FULL_POSTS:
            pieces.append(check.rendered_text(check.open_job(app, job_id)))
    return "\n".join(pieces)


def test_the_private_view_shows_every_marker(planted):
    shown = everything_private_shows()
    missing = [name for name, text in MARKERS.items() if check.normalise(text) not in shown]
    assert missing == []


def test_public_mode_shows_no_marker_anywhere(planted):
    assert check.leaks([*MARKERS.values(), *ID_MARKERS]) == {}


def test_private_listings_carry_their_credit(planted):
    with check.public_mode(False):
        app = check.open_page(PAGE["Jobs"])
    bodies = "\n".join(element.value for element in app.markdown)
    assert "via [Himalayas](https://himalayas.app)" in bodies
    assert "via [Adzuna](https://www.adzuna.in)" in bodies


def test_public_mode_hides_private_rows_from_counts_filters_and_search(planted):
    with check.public_mode(True):
        app = check.open_page(PAGE["Jobs"])
        options = [option for box in app.multiselect for option in box.options]
        assert "Stripe" in options
        assert not [option for option in options if option.startswith("Zz")]
        # 15 public postings; the three private ones are not even counted.
        assert "15 tech roles in 15 open postings" in check.rendered_text(app)
        app.text_input[0].set_value(MARKERS["public description"]).run()
        assert any("0 postings match" in element.value for element in app.markdown)
        assert not app.toggle


def test_public_mode_explains_what_is_hidden(planted):
    with check.public_mode(True):
        today = check.rendered_text(check.open_page(PAGE["Today"]))
        coach = check.rendered_text(check.open_page(PAGE["Coach"]))
    assert "public view. listings from private sources" in today
    assert "not shown in the public view" in coach


def test_the_scanner_finds_the_real_private_values(planted):
    found = check.private_strings()
    assert any(ID_MARKERS[0] in text for text in found)
    for name in (
        "adzuna title",
        "student company",
        "email url",
        "application note",
        "profile name",
        "email address",
        "resume line",
        "kept answer",
    ):
        assert check.normalise(MARKERS[name]) in found
    assert check.leaks() == {}


def test_the_scanner_would_notice_a_leak(planted, monkeypatch):
    monkeypatch.setattr(data, "_remove_private", lambda connection: None)
    found = check.leaks([MARKERS["adzuna title"], MARKERS["application note"]])
    assert "Jobs" in found and "(public database)" in found
