"""Location strings as job boards really write them."""

from __future__ import annotations

import pytest

from career_buddy.geo import india_city, is_worldwide_remote, parse_location


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Bengaluru", ("IN", None)),
        ("Bangalore, KA, IND", ("IN", None)),
        ("Gurgaon (Hybrid)", ("IN", False)),
        ("India - Remote", ("IN", True)),
        ("Kochi, KL, IN", ("IN", None)),
        ("Remote - IN; Remote - MI", ("US", True)),
        ("Remote - TX", ("US", True)),
        ("Zagreb, HRV", ("HR", None)),
        ("Home based - EMEA", (None, True)),
        ("San Francisco, CA; Bengaluru, India", ("IN", None)),
        ("London | Pune | Berlin", ("IN", None)),
        ("Remote - US", ("US", True)),
        ("US-Remote", ("US", True)),
        ("San Francisco, CA", ("US", None)),
        ("Dublin, CA", ("US", None)),
        ("Dublin", ("IE", None)),
        ("Cambridge, MA", ("US", None)),
        ("Toronto, ON, CA", ("CA", None)),
        ("Indianapolis, IN", ("US", None)),
        ("Fishers, Indiana", ("US", None)),
        ("London; New York", ("GB", None)),
        ("Hyderabad, Pakistan", ("PK", None)),
        ("Remote", (None, True)),
        ("Home based - Worldwide", (None, True)),
        ("Remote - EMEA", (None, True)),
        ("Not remote - office in Tokyo", ("JP", False)),
        ("Join us", (None, None)),
        ("2 Locations", (None, None)),
        ("", (None, None)),
        (None, (None, None)),
    ],
)
def test_parse_location(text, expected):
    assert parse_location(text) == expected


@pytest.mark.parametrize(
    ("text", "city"),
    [
        ("Bangalore", "Bengaluru"),
        ("Noida, Uttar Pradesh", "Delhi NCR"),
        ("Gurugram", "Delhi NCR"),
        ("New Delhi", "Delhi NCR"),
        ("Navi Mumbai", "Mumbai"),
        ("Hyderabad / Pune", "Hyderabad"),
        ("Jaipur, Rajasthan", "Jaipur"),
        ("Remote, India", None),
        ("Hyderabad, Sindh, Pakistan", None),
        (None, None),
    ],
)
def test_india_city(text, city):
    assert india_city(text) == city


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Remote", True),
        ("Anywhere in the world", True),
        ("Remote - EMEA", False),
        ("Remote - Americas", False),
        ("Remote - US", False),
        ("Remote, India", False),
        ("Home based - EMEA; Home Based - Worldwide", True),
        ("Remote, Global", True),
        ("London", False),
    ],
)
def test_is_worldwide_remote(text, expected):
    assert is_worldwide_remote(text) is expected
