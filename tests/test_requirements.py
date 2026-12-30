"""What the rules read from a posting, using short invented snippets."""

from datetime import date

import pytest

from career_buddy.classify.requirements import extract, sentences


def read(description="", title="Software Engineer", **extra):
    return extract(title, description, **extra)


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("- 2+ years of experience in Java", 2),
        ("- 3-5 years of professional experience", 3),
        ("You have 3 to 5 years of industry experience.", 3),
        ("- At least two years of software development experience", 2),
        ("- A minimum of 1 year of experience in analytics", 1),
        ("Experience: 0-1 year", 0),
        ("Years of experience: 4", 4),
        ("- 5+ YOE building backend services", 5),
        ("- 6 months of experience with web development", 0.5),
        ("Freshers are welcome to apply.", 0),
        ("No prior experience required.", 0),
        ("- 5+ years of software experience\n- 2+ years of Python experience", 5),
        ("Bachelor's with 4 years of experience or Master's with 2 years of experience.", 2),
        ("- Experience with 3+ years preferred, not needed", None),
        # Traps: none of these say how much experience the applicant needs.
        ("We have over 20 years of history building software.", None),
        ("A 4-year degree in engineering.", None),
        ("We match your 401k after 1 year of service.", None),
        ("Applicants must be at least 18 years of age to work here.", None),
        ("- Research companies targeting people in the age group of 18-30 years for our events", None),
        ("Stock vests over a 4 year schedule for every engineer.", None),
        ("Our founders bring 15 years of experience in the industry.", None),
        ("You will be mentored by engineers with 10+ years of experience.", None),
        ("In the next 5 years we will hire engineers everywhere.", None),
        ("Students with 1 year of study remaining in software engineering.", None),
        ("- 2 years of programming experience, including coursework", None),
        ("About us:\nAcme has spent 12 years developing software.", None),
        ("Nice to have:\n- 3+ years of experience with Kafka", None),
        ("- Experience with Spark is a plus, ideally 2 years of development", None),
        ("Freshers need not apply.", None),
        ("Freshers who joined last quarter already talk to customers.", None),
        ("Strong academic background in computer science, with 4-8 years of work experience.", 4),
        ("6 or more years of B2B sales, including at least 3 years carrying a number.", 6),
        ("Experience: 0 months – 5 years", 0),
        ("Product experience is preferred. 8-10 years of relevant experience.", 8),
        ("Minimum 10 years of experience, a law degree preferred", 10),
        ("Who can apply?\n- 2-5 yrs in inside sales", 2),
        ("Up to two years of experience since graduating.", 0),
        ("- 8+ years in data, with at least 1 year leading a team", 8),
        ("Qualifications\n- 3 - 6 years", 3),
        ("- 12 ± 1 years of overall experience", 11),
        ("We are on a 3-5 year roadmap to rebuild our software.", None),
    ],
)
def test_minimum_years(text, years):
    assert read(text).min_years.value == years


@pytest.mark.parametrize(
    ("text", "degree", "status"),
    [
        ("- Currently pursuing a BS/MS/PhD in Computer Science", "bachelors", "pursuing"),
        ("- Pursuing a Bachelor's or Master's degree", "bachelors", "pursuing"),
        ("- B.Tech/B.E. students in any branch", "bachelors", "pursuing"),
        ("- You must have a Bachelor's degree in CS", "bachelors", "completed"),
        ("- Enrolled in a Master's or PhD programme", "masters", "pursuing"),
        ("- MS/PhD in machine learning", "masters", None),
        ("- Currently pursuing a PhD in statistics", "phd", "pursuing"),
        ("- Completed Master's degree in engineering", "masters", "completed"),
        ("- Bachelor's degree required. A Master's degree is preferred.", "bachelors", None),
        ("- Computer science degree or equivalent practical experience", "bachelors", None),
        ("Proficient in MS Excel and MS SQL.", "none", None),
        ("You will work closely with PhDs from top labs.", "none", None),
        ("Our benefits include tuition reimbursement for a Master's degree.", "none", None),
        ("Act as the Scrum Master for the team.", "none", None),
        ("- Graduate / Post Graduate from a good institute", "bachelors", "completed"),
        ("- B. Tech, MBA or M. Tech", "bachelors", None),
        ("- B-Tech/ Mtech", "bachelors", None),
        ("- Diploma, Degree, or Master's (Pursuing or Graduated) in any field", "bachelors", "pursuing"),
        ("- Preferably a masters degree", "none", None),
        ("- Bachelor's degree (MBA preferred)", "bachelors", None),
    ],
)
def test_degree(text, degree, status):
    found = read(text)
    assert (found.degree.value, found.degree_status) == (degree, status)


def test_description_wins_over_a_phd_title():
    open_to_all = read("Pursuing a Bachelor's or PhD degree.", title="PhD Research Intern")
    assert open_to_all.degree.value == "bachelors"
    assert read("", title="Machine Learning Intern (PhD)").degree.value == "phd"


@pytest.mark.parametrize(
    ("text", "batches"),
    [
        ("Students graduating in 2027.", [2027]),
        ("Open to the Class of 2028.", [2028]),
        ("Hiring the batch of 2027 only.", [2027]),
        ("2026/2027 batch students.", [2026, 2027]),
        ("2025 and 2026 passouts may apply.", [2025, 2026]),
        ("Expected graduation between December 2026 and June 2028.", [2026, 2027, 2028]),
        ("Graduating in 2028 or later.", [2028, 2029, 2030, 2031, 2032, 2033]),
        ("Graduating by 2028.", [2025, 2026, 2027, 2028]),
        ("Join our Summer 2027 internship program if you are graduating in 2028.", [2028]),
        ("Founded in 2021, we are growing.", None),
        ("The internship runs in Summer 2027.", None),
    ],
)
def test_graduation_batches(text, batches):
    assert read(text, title="Software Intern").batch_years.value == batches


def test_batch_in_the_title():
    assert read("", title="SDE Intern - 2027 Batch").batch_years.value == [2027]
    assert read("", title="2027 University Graduate, Software").batch_years.value == [2027]


@pytest.mark.parametrize(
    ("text", "study"),
    [
        ("Open to students of any year of study.", {"any"}),
        ("For 2nd year B.Tech students.", {2}),
        ("Second or third year undergraduate students.", {2, 3}),
        ("We welcome sophomores and juniors studying computer science.", {2, 3}),
        ("You are a penultimate year student.", {"pre-final"}),
        ("Final-year engineering students only.", {"final"}),
        ("Pre-final year students can apply.", {"pre-final"}),
        ("Students in the 3rd or 4th year of their degree.", {3, 4}),
        ("Open to first-year students of any branch of engineering.", {1}),
        ("B.Tech students from 2nd to 4th year can apply.", {2, 3, 4}),
        ("For 3rd year and above engineering students.", {3, 4, 5, "pre-final", "final"}),
        ("Students in their 7th semester.", {4}),
        ("In your first year you will own a service.", None),
    ],
)
def test_year_of_study(text, study):
    named = read(text, title="Software Intern").study_years.value
    assert (named and set(named.open)) == study
    assert not named or not named.closed


def test_years_that_are_turned_away_are_kept_apart():
    named = read("We do not accept second year students. Open to third year students.").study_years.value
    assert (set(named.open), set(named.closed)) == ({3}, {2})


@pytest.mark.parametrize(
    ("title", "text", "kind", "intern"),
    [
        ("Software Engineering Intern", "", None, True),
        ("Data Science Trainee", "", None, True),
        ("Apprentice Developer", "", None, True),
        ("Developer", "", "Intern", True),
        ("Developer", "We are looking for a software intern to join us.", None, True),
        ("Internal Tools Engineer", "", None, False),
        ("International Sales Associate", "", None, False),
        ("Internship Program Manager", "", None, False),
        ("Manager, Intern Programs", "", None, False),
        ("Graduate Engineer Trainee", "", None, False),
        ("Software Engineer", "Prior internship experience is welcome.", None, False),
        ("Senior Engineer", "You will mentor, and as an intern buddy you will help.", None, False),
    ],
)
def test_internship(title, text, kind, intern):
    assert read(text, title=title, employment_type=kind).internship.value is intern


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("Software Engineer Intern", "intern"),
        ("Junior Developer", "entry"),
        ("Associate Product Manager", "entry"),
        ("SDE-1", "entry"),
        ("Software Engineer II", "mid"),
        ("SDE 2", "mid"),
        ("Engineer, L4", "mid"),
        ("Software Engineer III", "senior"),
        ("Staff Engineer", "senior"),
        ("Principal Scientist", "senior"),
        ("Sr. Data Analyst", "senior"),
        ("Tech Lead", "lead"),
        ("Lead Generation Specialist", None),
        ("Engineering Manager", "manager"),
        ("Associate Director, Data", "manager"),
        ("Software Engineer", None),
    ],
)
def test_seniority_from_title(title, level):
    assert read(title=title).seniority.value == level


@pytest.mark.parametrize(
    ("title", "text", "pay"),
    [
        ("Data Intern", "This is an unpaid internship.", "unpaid"),
        ("Data Intern (Unpaid)", "", "unpaid"),
        ("Volunteer Developer", "This is a volunteer role.", "unpaid"),
        ("Data Intern", "We offer unpaid leave and a volunteer day.", None),
    ],
)
def test_unpaid(title, text, pay):
    assert read(text, title=title).pay.value == pay


def test_employment_type_loses_to_the_text():
    kind = "Intern / Entry-level"
    assert read("", title="Analyst", employment_type=kind).internship.value is True
    full = read("This is a full-time position.", title="Analyst", employment_type=kind)
    assert full.internship.value is False


def test_duration_and_pay():
    found = read("This is a 6 month internship.\nStipend: INR 30,000 per month.", title="Data Intern")
    assert found.duration.value == "6 month"
    assert found.pay.value == "INR 30,000 per month"
    assert read("We raised $40M last year.").pay.value is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Apply by 31 January 2027.", date(2027, 1, 31)),
        ("Application deadline: January 15th, 2027", date(2027, 1, 15)),
        ("Last date to apply: 05/02/2027", date(2027, 2, 5)),
        ("Applications close on 2027-03-01.", date(2027, 3, 1)),
        ("Apply before 10 Feb.", date(2027, 2, 10)),
        ("Our office opened on 3 March 2020.", None),
    ],
)
def test_deadline(text, expected):
    assert read(text, today=date(2026, 12, 27)).deadline.value == expected


@pytest.mark.parametrize(
    ("text", "sponsors"),
    [
        ("We do sponsor visas! However, we can't sponsor visas for every role and candidate.", True),
        ("Visa sponsorship is available for this role.", True),
        ("We are unable to sponsor visas.", False),
        ("Candidates must work without sponsorship of a visa.", False),
        ("We sponsor local tech events.", None),
    ],
)
def test_visa(text, sponsors):
    assert read(text).visa.value is sponsors


@pytest.mark.parametrize(
    ("text", "country"),
    [
        ("You must be authorized to work in the United States.", "US"),
        ("You need the right to work in the UK.", "GB"),
        ("US citizenship is required.", "US"),
        ("This role requires a security clearance.", "US"),
        ("Authorisation to work in India is needed.", None),
    ],
)
def test_right_to_work(text, country):
    assert read(text).restricted_to.value == country


def test_sections_and_snippets():
    parts = sentences("About us\nWe build.\nRequirements:\n- Python\nPreferred qualifications\n- Go")
    assert [(p.text, p.section) for p in parts] == [
        ("We build.", "about"),
        ("Python", "main"),
        ("Go", "nice"),
    ]
    long_line = "word " * 60 + "you need 3+ years of experience " + "word " * 60
    found = read(long_line).min_years
    assert "3+ years" in found.snippet and len(found.snippet) <= 130
