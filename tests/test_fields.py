"""Fields of study: every pack is complete, and choosing another one changes what is collected and shown."""

from __future__ import annotations

import pytest
import yaml

from career_buddy import background, config, fields, pipeline
from career_buddy.classify import requirements, roles, skills
from career_buddy.me import profile
from career_buddy.sources import boards, himalayas

PACKS = ("computing", "pharmacy")


@pytest.fixture
def pharmacist(buddy_home):
    """The made-up profile, now of a B.Pharm student."""
    values = profile.studies("B.Pharm", "Pharmacy", "Pharmacology", 4, 2028)
    profile.save(values | {"preferred_roles": ["pharmacovigilance"]})
    return buddy_home


def test_the_packs_are_the_ones_we_know(buddy_home):
    assert tuple(fields.packs()) == PACKS
    assert fields.active() == fields.DEFAULT == "computing"


@pytest.mark.parametrize("pack", PACKS)
def test_a_pack_is_complete_and_its_files_agree(buddy_home, pack):
    about = fields.about(pack)
    known = set(fields.roles(pack))
    suggested = [*about["fields"].values(), *about["specializations"].values()]
    assert suggested and all(set(roles) <= known for roles in suggested)
    assert fields.OUTSIDE not in known
    assert roles._compiled(fields.path("roles", pack))["rules"]

    entries = fields.load("skills", pack)["skills"]
    ids = [entry["id"] for entry in entries]
    assert len(ids) == len(set(ids))
    plans = fields.load("learning", pack)["skills"]
    assert set(plans) <= set(ids)
    assert all(plan["docs_url"].startswith("https://") and plan["status"] == 200 for plan in plans.values())

    companies = fields.companies(pack)
    names = [company["id"] for company in companies]
    assert len(names) == len(set(names))
    adapters = set(boards.adapters())
    for company in companies:
        assert company["coverage"] == ("board" if company.get("board") else "news_only")
        assert not company.get("board") or company["board"]["provider"] in adapters
    news = fields.load("news", pack)
    assert all(feed["url"].startswith("https://") and "in_field" in feed for feed in news["feeds"])
    assert {feed["company"] for feed in news["feeds"] if "company" in feed} <= set(names)


def test_two_packs_do_not_share_a_role_or_a_field(buddy_home):
    first, second = (fields.about(pack) for pack in PACKS)
    assert not set(first["roles"]) & set(second["roles"])
    assert not set(first["fields"]) & set(second["fields"])


def test_only_pharmacy_is_experimental(buddy_home):
    assert [pack for pack in PACKS if fields.is_experimental(pack)] == ["pharmacy"]


def test_my_field_chooses_the_pack(pharmacist):
    assert fields.active() == "pharmacy" and fields.word() == "pharma"
    assert {c["id"] for c in boards.iter_board_companies()} >= {"abbvie", "eurofins", "ergomed"}
    asked = {search["q"] for search in himalayas.searches() if "q" in search}
    assert asked == set(fields.about("pharmacy")["searches"]["himalayas"])
    steps = [name for name, _ in pipeline.collect_steps(None, None, None)]
    assert "Company job boards" in steps and not set(steps) & set(fields.about()["left_out"])


def test_an_unknown_field_gets_the_default(buddy_home):
    assert fields.pack_of("Astrology") == fields.pack_of(None) == "computing"
    assert fields.role_name("pharmacovigilance") == "pharmacovigilance"  # still in data from before a change


@pytest.mark.parametrize(
    ("title", "role"),
    [
        ("Pharmacovigilance Associate", "pharmacovigilance"),
        ("Drug Safety Associate - Fresher", "pharmacovigilance"),
        ("Clinical Research Associate II", "clinical_research"),
        ("Clinical Project Manager", "clinical_research"),
        ("Site Coordinator", "clinical_research"),
        ("Senior Statistical Programmer (R)", "clinical_data"),
        ("Clinical Data Management Trainee", "clinical_data"),
        ("Regulatory Affairs Executive", "regulatory_affairs"),
        ("Medical Writer I", "medical_writing"),
        ("Medical Science Liaison, Oncology", "medical_affairs"),
        ("Medical Coder - Fresher", "medical_coding"),
        ("Pharmacist", "pharmacist"),
        ("Pharmacy Intern", "pharmacist"),
        ("Formulation Scientist", "formulation"),
        ("Market Access Consultant", "market_access"),
        ("Software Engineer, Clinical Trials", fields.OUTSIDE),
        ("Clinical Research Nurse", fields.OUTSIDE),
        ("Quality Assurance Softlines", fields.OUTSIDE),
        ("Site Engineer", fields.OUTSIDE),
        ("Accountant", fields.OUTSIDE),
        ("Talent Acquisition Partner, Clinical", fields.OUTSIDE),
    ],
)  # fmt: skip
def test_pharmacy_titles(pharmacist, title, role):
    assert roles.classify_role(title)[0] == role


@pytest.mark.parametrize(
    ("title", "role"),
    [
        ("Quality Control Analyst", "quality_control"),
        ("QA Executive", "quality_assurance"),
        ("Production Trainee", "production"),
        ("Marketing Intern", "pharma_business"),
        ("Scientist I", "lab_research"),
    ],
)
def test_a_general_title_needs_pharmacy_words_in_the_post(pharmacist, title, role):
    assert roles.classify_role(title, "We make medicines under GMP rules.")[0] == role
    assert roles.classify_role(title, "We build an app for restaurants.")[0] == fields.OUTSIDE


def test_a_vague_title_is_read_from_the_description(pharmacist):
    work = "You test stability samples by HPLC, titration and dissolution."
    assert roles.classify_role("Trainee - Analyst", work)[0] == "quality_control"
    company = "We also sell HPLC equipment."  # one word is not enough
    assert roles.classify_role("Trainee - Analyst", company)[0] == fields.OUTSIDE
    assert roles.classify_role("Head of Partnerships", work)[0] == fields.OUTSIDE


def test_pharmacy_skills_and_confusing_words(pharmacist):
    found = skills.find_skills("HPLC, GCP and eCTD submissions, MedDRA coding, SAS.")
    assert {"hplc", "gcp", "ectd", "meddra", "sas"} <= set(found)
    assert "gcp" not in skills.find_skills("Experience with AWS, Azure or GCP and Kubernetes")


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("Qualification: B.Pharm", "bachelors"),
        ("B. Pharma or equivalent", "bachelors"),
        ("Qualification: M.Pharm in Pharmaceutics", "masters"),
        ("Pharm.D required", "masters"),
    ],
)
def test_pharmacy_degrees_are_read(buddy_home, text, level):
    assert requirements.extract("Trainee", text).degree.value == level


def test_a_pharmacy_degree_brings_its_field_and_roles(buddy_home):
    degrees = profile.degrees()
    assert {degrees[name]["field"] for name in ("B.Pharm", "M.Pharm", "Pharm.D")} == {"Pharmacy"}
    assert "Pharmacology" in profile.specializations("Pharmacy")
    assert "Pharmacology" not in profile.specializations("Computer Science")
    assert profile.suggested_roles("Pharmacy", "Pharmacology")[0] == "pharmacovigilance"


def test_another_field_replaces_roles_it_does_not_know(buddy_home):
    profile.save(profile.studies("B.Pharm", "Pharmacy", None, 4, 2028))
    chosen = config.profile()["preferred_roles"]
    assert chosen and set(chosen) <= set(fields.roles("pharmacy"))


def test_a_new_field_waits_for_the_work_that_is_going_on(buddy_home, monkeypatch):
    monkeypatch.setattr(background.subprocess, "Popen", lambda *_, **__: None)
    assert background.start(background.DAILY)
    assert not background.start(background.FIRST) and background.waits() == background.FIRST
    assert not background.start(background.SORT)
    assert background.waits() == background.FIRST  # reading the new field sorts everything anyway
    began = []
    monkeypatch.setattr(background, "run", lambda kind: background._write({"finished": True, "steps": []}))
    monkeypatch.setattr(background, "start", began.append)
    background.work(background.DAILY)
    assert began == [background.FIRST]


def test_the_word_for_everything_else_is_the_one_in_stored_data(buddy_home):
    for pack in PACKS:
        text = yaml.safe_load(fields.path("roles", pack).read_text(encoding="utf-8"))
        assert any(rule["role"] == fields.OUTSIDE for rule in text["title"])


def test_a_general_title_is_clear_at_a_company_that_only_makes_medicines(pharmacist):
    assert roles.classify_role("Product Manager - CNS")[0] == fields.OUTSIDE
    assert roles.classify_role("Product Manager - CNS", company_id="sun_pharma")[0] == "pharma_business"
    assert roles.classify_role("EXECUTIVE", company_id="biocon")[0] == fields.OUTSIDE
    form = "Company Overview\nRole Purpose\nAcademic Stream\nJob Responsibility and key Decisions"
    assert (
        roles.classify_role("EXECUTIVE", form, company_id="biocon")[0] == fields.OUTSIDE
    )  # nothing to go by
    role, why = roles.classify_role("EXECUTIVE", "Any graduate can apply. " * 10, company_id="biocon")
    assert role == "other_pharma" and "neither" in why  # it says that it does not know
    assert roles.classify_role("Senior Executive - HR", company_id="sun_pharma")[0] == fields.OUTSIDE
    assert roles.classify_role("IT Product Manager", company_id="sun_pharma")[0] == fields.OUTSIDE


@pytest.mark.parametrize(
    ("title", "role"),
    [
        ("Regional Business Manager - Gurgaon", "pharma_sales"),
        ("Team Member - BD&L", "pharma_business"),
        ("Executive - MSTG", "formulation"),
        ("Assistant Manager - IPQA", "quality_assurance"),
        ("Technician - Coating Block A", "production"),
        ("Executive/Sr.Executive- PSUR", "pharmacovigilance"),
    ],
)
def test_the_shorthand_of_indian_drug_makers_is_read(pharmacist, title, role):
    assert roles.classify_role(title, company_id="sun_pharma")[0] == role
