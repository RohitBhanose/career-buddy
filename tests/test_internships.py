"""The hand-kept list of internship programmes."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from career_buddy import config, fields, internships
from dashboard import check

TODAY = date(2026, 12, 31)


def test_every_entry_can_be_shown_and_names_its_source(buddy_home):
    listed = config.load_yaml("internships")
    ids = [entry["id"] for part in listed.values() for entry in part]
    assert len(ids) == len(set(ids))
    for entry in [*listed["programmes"], *listed["portals"]]:
        assert entry["url"].startswith("https://") and isinstance(entry["checked_at"], date), entry["id"]
        assert entry["name"] and entry["host"] and entry["who"]
        assert entry["fields"] and set(entry["fields"]) <= set(fields.packs())
    assert all(entry["money"] and entry["when"] for entry in listed["programmes"])  # a fee is never left out


def write(home: Path, *programmes: dict) -> None:
    common = {"name": "Made-up programme", "host": "A made-up lab", "url": "https://lab.example/x", "who": "Anyone",
              "when": "In summer", "money": "You pay a fee.", "fields": ["computing"], "checked_at": TODAY}  # fmt: skip
    listed = {"programmes": [common | entry for entry in programmes], "portals": []}
    (home / "config" / "internships.yaml").write_text(yaml.safe_dump(listed), encoding="utf-8")


def test_a_programme_goes_after_its_last_date_and_the_nearest_comes_first(buddy_home):
    write(
        buddy_home,
        {"id": "always"},
        {"id": "later", "last_date": date(2027, 2, 1)},
        {"id": "today", "last_date": TODAY},
        {"id": "over", "last_date": date(2026, 12, 30)},
        {"id": "other field", "fields": ["pharmacy"]},
    )
    assert [entry["id"] for entry in internships.programmes(TODAY)] == ["today", "later", "always"]
    assert [entry["id"] for entry in internships.programmes(TODAY, "pharmacy")] == ["other field"]


@pytest.mark.parametrize(("read", "old"), [(date(2026, 12, 1), False), (date(2026, 1, 1), True)])
def test_today_shows_the_fee_and_says_when_a_page_was_read_long_ago(buddy_home, read, old):
    write(buddy_home, {"id": "lab", "checked_at": read, "name": "A <b>made-up</b> programme"})
    entry = internships.programmes(TODAY)[0]
    assert internships.is_old(entry, TODAY) is old
    page = check.open_page("views/today.py")
    [row] = [block.value for block in page.markdown if "https://lab.example/x" in block.value]
    assert "You pay a fee." in row and "<b>" not in row
    assert any("may be out of date" in block.value for block in page.caption) is (
        date.today() - read > internships.OLD_AFTER
    )
