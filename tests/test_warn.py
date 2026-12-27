"""WARN name matching and grouping. The notices here are made up."""

from datetime import date

import httpx
import pytest

from career_buddy.http import PoliteClient
from career_buddy.sources import warn

COMPANIES = [
    {"id": "amazon", "name": "Amazon", "aliases": []},
    {"id": "notion", "name": "Notion", "aliases": []},
]
EXTRA = {"amazon": ["Amazon Fresh"]}
HEADER = "employer,city,state,employees,notice_date,effective_date,official_filing_url\n"
TODAY = date(2026, 12, 27)


def notice(employer, state="CA", city="X", workers=10, day="2026-03-02", url="https://edd.ca.gov/list"):
    return f'"{employer}",{city},{state},{workers},{day},,{url}\n'


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Amazon.com, Inc.", "amazon.com"),
        ("Amazon (SAN 13)", "amazon"),
        ("Amazon - MAB1", "amazon"),
        ("Amazon LAX10", "amazon"),
        ("Amazon - MAF1 facility", "amazon"),
        ("Notions Marketing", "notions marketing"),
        ("Accelore Group-Amazon Logistics", "accelore group-amazon logistics"),
    ],
)
def test_employer_key(name, key):
    assert warn.employer_key(name) == key


def test_no_substring_matches_old_notices_or_repeats():
    text = HEADER + "".join(
        [
            notice("Amazon (SAN 13)"),
            notice("Amazon (SAN 13)"),  # the same row twice
            notice("Notions Marketing"),
            notice("Accelore Group-Amazon Logistics"),
            notice("Amazon", day="2023-01-01"),
        ]
    )
    (row,) = warn.build_rows(text, COMPANIES, EXTRA, TODAY)
    assert row["people"] == 10


def test_notices_within_14_days_make_one_confirmed_event():
    text = HEADER + "".join(
        [
            notice("Amazon", workers=100, day="2026-03-02"),
            notice(
                "Amazon Fresh",
                state="WA",
                workers=300,
                day="2026-03-10",
                url="https://canarywhistle.com/sources",
            ),
            notice("Amazon", workers=5, day="2026-05-01"),
        ]
    )
    first, second = warn.build_rows(text, COMPANIES, EXTRA, TODAY)
    assert (first["people"], first["date"], first["country"], first["confidence"]) == (
        400, date(2026, 3, 2), "US", "confirmed"
    )  # fmt: skip
    assert first["source_urls"] == ["https://edd.ca.gov/list", warn.DATASET_PAGE]
    assert "WA, CA" in first["headline"]
    assert second["people"] == 5


def test_collect_reads_the_file_name_and_writes_the_warn_partition(store):
    def handler(request):
        if "/api/" in request.url.path:
            return httpx.Response(
                200, json={"siblings": [{"rfilename": "README.md"}, {"rfilename": "data.csv"}]}
            )
        assert request.url.path.endswith("/resolve/main/data.csv")
        return httpx.Response(200, text=HEADER + notice("Amazon"))

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda _: None) as web:
        assert warn.collect(store, web, TODAY) == 1
        assert warn.collect(store, web, TODAY) == 1
    assert [r["company_id"] for r in store.read("company_events", "warn")] == ["amazon"]
