"""The headline rules. Company names and headlines here are made up or generic test input."""

from datetime import datetime

import pytest

from career_buddy.companies.extract import Watchlist, clean_title, extract, people_range

COMPANIES = [
    {"id": "amazon", "name": "Amazon", "aliases": ["Amazon Web Services", "AWS"]},
    {"id": "google", "name": "Google", "aliases": []},
    {"id": "microsoft", "name": "Microsoft", "aliases": []},
    {"id": "tcs", "name": "TCS", "aliases": ["Tata Consultancy Services"]},
    {"id": "infosys", "name": "Infosys", "aliases": []},
    {"id": "wipro", "name": "Wipro", "aliases": []},
    {"id": "notion", "name": "Notion", "aliases": []},
    {"id": "ramp", "name": "Ramp", "aliases": []},
    {"id": "scaleai", "name": "Scale AI", "aliases": []},
    {"id": "cred", "name": "CRED", "aliases": []},
    {"id": "accenture", "name": "Accenture", "aliases": []},
]
WATCHLIST = Watchlist(COMPANIES)
SEEN = datetime(2026, 5, 10, 9, 0)


def run(title, **kwargs):
    return extract(title, "example.com", SEEN, "https://example.com/a", watchlist=WATCHLIST, **kwargs)


def pairs(title, **kwargs):
    return sorted((c.company_id, c.type) for c in run(title, **kwargs))


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Amazon to lay off 14,000 employees", [("amazon", "layoff")]),
        ("Layoffs at Tata Consultancy Services hit middle managers", [("tcs", "layoff")]),
        ("Infosys plans to hire 20,000 freshers this year", [("infosys", "hiring_drive")]),
        ("Microsoft freezes hiring in cloud group", [("microsoft", "hiring_freeze")]),
        ("Google opens new office in Pune", [("google", "office_opening")]),
        ("Amazon to close its development centre in Chennai", [("amazon", "office_closing")]),
        ("Notion raises $275 million in Series D", [("notion", "funding")]),
    ],
)
def test_clear_headlines(title, expected):
    assert pairs(title) == expected


@pytest.mark.parametrize(
    "title",
    [
        "Amazon may cut 14,000 jobs",
        "Google is considering plans to lay off staff",
        "Amazon's latest layoffs could begin next week",
        "TCS denies report of mass layoffs",
        "Wipro says no layoffs planned this year",
        "Infosys rules out hiring freeze",
        "Amazon cut 27,000 jobs last year",
        "Why Google is cutting jobs",
        "Top 10 companies that lay off employees: Amazon, Google and more",
        "Is Microsoft about to freeze hiring?",
        "Amazon shares rise after layoffs",
        "Laid-off employees sue Google over job cuts",
        "Scale back hiring, ramp up automation",
        "Ramp up hiring of engineers, says report",
        "The notion that layoffs are over is wrong",
        "Startup raises prices",
        "HCL secures $250 million deal",
    ],
)
def test_uncertain_denied_old_or_opinion_headlines_say_nothing(title):
    assert run(title) == []


def test_customer_of_a_company_is_not_the_company():
    assert pairs("Retailer lays off 500 staff after switching to Google tools") == []
    assert pairs("Infosys client Daimler cuts 300 jobs") == [("daimler", "layoff")]
    assert pairs("Amazon-backed Anthropic raises $3 billion") == [("anthropic", "funding")]


def test_investor_is_not_the_company_that_raised():
    found = pairs("Fintech startup Paylo raises $20 million led by Google")
    assert found == [("paylo", "funding")]


def test_number_belongs_to_the_company_in_its_clause():
    found = run("Amazon cuts 14,000 jobs while Infosys to hire 20,000 freshers")
    numbers = {(c.company_id, c.type): c.people for c in found}
    assert numbers == {("amazon", "layoff"): 14000, ("infosys", "hiring_drive"): 20000}


def test_subsidiary_is_named_instead_of_its_parent():
    title = "Microsoft's LinkedIn is about to lay off 5% of its staff"
    assert pairs(title) == [("linkedin", "layoff")]


@pytest.mark.parametrize(
    "title",
    [
        "Trump Orders White - Collar Offshoring Probe as Kroger Plans 3 , 000 Corporate Job Cuts",
        "Kroger plans 3,000 corporate job cuts",
        "Kroger plans hundreds of job cuts",
    ],
)
def test_company_planning_a_number_of_cuts_is_named(title):
    assert pairs(title) == [("kroger", "layoff")]


def test_part_of_a_number_is_never_a_company():
    assert pairs("Offshoring probe follows 3,000 Corporate job cuts") == []


def test_shared_number_belongs_to_nobody():
    found = run("TCS, Infosys and Wipro to hire 80,000 freshers")
    assert sorted(c.company_id for c in found) == ["infosys", "tcs", "wipro"]
    assert {c.people for c in found} == {None}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("lay off 1,000-1,200 employees", (1000, 1200)),
        ("to hire 1.5 lakh freshers", (150000, 150000)),
        ("cuts about 4,000 customer support roles", (4000, 4000)),
        ("to cut 12k jobs", (12000, 12000)),
        ("layoffs hit nearly 2,200 in Washington", (2200, 2200)),
        ("job cuts in 2026", (None, None)),
        ("raises Rs 20 crore", (None, None)),
    ],
)
def test_people(text, expected):
    assert people_range(text) == expected


def test_percent_country_and_reason():
    (event,) = run("Amazon to cut 10% of its workforce in India as part of AI restructuring")
    assert (event.percent, event.country, event.people) == (10.0, "IN", None)
    assert event.stated_reason == "as part of AI restructuring"


def test_ordinary_word_names_need_a_clue():
    assert pairs("CRED raises $50 million") == [("cred", "funding")]
    assert pairs("Cred lays off 30 employees") == [("cred", "layoff")]
    assert pairs("Scale AI lays off 200 employees") == [("scaleai", "layoff")]
    assert [m.company_id for m in WATCHLIST.find("An accent on Accenture")] == ["accenture"]


def test_outsiders_only_when_allowed():
    title = "Edtech startup Learnly lays off 120 employees"
    (event,) = run(title)
    assert (event.company_id, event.company_name, event.people) == ("learnly", "Learnly", 120)
    assert run(title, outsiders=False) == []
    assert run("Tech giants lay off thousands of employees") == []


def test_gdelt_spacing_is_undone():
    assert (
        clean_title("Amazon to cut 14 , 000 jobs , 10 % of staff")
        == "Amazon to cut 14,000 jobs, 10% of staff"
    )


@pytest.mark.parametrize(
    "title",
    [
        "TCS lifts hiring freeze",
        "Wipro ends hiring freeze",
        "Infosys scraps its hiring freeze",
        "Amazon cancels plan to lay off 14,000 employees",
        "Microsoft reverses layoffs of 200 workers",
        "TCS will not be laying off employees",
        "Infosys rejects layoff reports",
        "Accenture hires 5,000 fewer freshers",
        "Infosys hiring of freshers falls 40%",
    ],
)
def test_headlines_that_say_the_opposite_are_not_events(title):
    assert pairs(title) == []


def test_words_of_ending_do_not_hide_a_real_layoff():
    assert pairs("Amazon ends quarter, lays off 300 workers") == [("amazon", "layoff")]
    assert pairs("Google drops projects, lays off 200 employees") == [("google", "layoff")]
    assert pairs("Amazon cuts 230 tech jobs, ending decades-long policy against layoffs") == [
        ("amazon", "layoff")
    ]
