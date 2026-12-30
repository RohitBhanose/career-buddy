# Career Buddy

A free tool that helps students find jobs and internships they can really apply for. It runs on your own computer.

1. **Job finder.** Collects internships and fresher roles, decides which ones fit your year, city and skills, and says why.
2. **Resume.** Reads your resume (PDF, Word or text) and your public GitHub, and fits the resume to a job without inventing anything.
3. **Company tracker.** Follows openings, layoffs, hiring news and headcount for about 100 tech companies.
4. **Radar.** Shows which roles and skills are rising or fading, and tests its own past calls in the open.
5. **Coach.** Picks one skill to learn and up to three jobs to apply to each week.

> **Early version.** It covers **Computer Science and IT** jobs for students **in India**, and its rules were written for a
> **second-year undergraduate**. In another year, some internships are sorted wrongly: ones for final-year students are shown as "later",
> for example. Every year of study, Pharmacy and a guided setup come next: see the [roadmap](docs/ROADMAP.md).

## Set up

You need [uv](https://docs.astral.sh/uv/) and git. uv installs the right Python by itself.

```
git clone https://github.com/RohitBhanose/career-buddy.git
cd career-buddy
uv sync
cp config/profile.example.yaml config/profile.yaml
```

Open `config/profile.yaml` and put in your own graduation year, cities, skills and preferred roles. They decide which jobs you see. Then:

```
uv run buddy daily
uv run streamlit run dashboard/app.py
```

The first command collects the jobs. Run it once a day. The second opens the app. On Windows, `uv run buddy app install` adds
Career Buddy to the Start menu. Add your resume on the **My resume** page.

## Your data stays with you

- Your resume, contact details, answers and applications are kept in the `private/` folder on your computer.
- There is no account and no server of ours. The tool contacts the job boards and news sources listed below, and GitHub if you enter
  a user name there.
- Git ignores `private/`, your profile, collected jobs and reports. Keep it that way if you publish your own copy.

## AI is optional, with your own key

Everything above works without AI. If you want Claude to read unclear job posts and suggest clearer resume wording:

1. Run `uv sync --extra ai`.
2. Copy `.env.example` to `.env` and put your own Anthropic API key in it.
3. In `config/settings.yaml`, set `llm.provider` to `anthropic_api`.

Your Anthropic account pays for the calls, at most 10 a day unless you change the limit. Claude gets the text of an unclear post. When
you press the wording button it also gets your resume's summary and bullet points, but not your contact details.

**Known limit:** the question about unclear posts is still written for a second-year computer science student in India who graduates
in 2029. Until that is fixed, leave AI off if that is not you.

## Applying

The app fits your resume to a job and shows every change. After you approve, it opens the form in a browser window and can fill it in.
**You check it and press send.** It never solves robot checks, signs in or creates accounts. On LinkedIn, Naukri, Internshala, Indeed
and Glassdoor you apply by hand.

A setting, `apply.press_send`, lets the helper press send on Greenhouse and Lever forms. It is off, and has not been proven on real
applications.

## Where the jobs and news come from

| Source | Used for | Terms |
|---|---|---|
| Greenhouse, Lever, Ashby, SmartRecruiters and Workable public job-board APIs | Openings of about 80 companies | Public posting APIs; links go to the original post |
| [Himalayas](https://himalayas.app) remote jobs API | Remote roles open to India | Credit and link back; do not pass the data on |
| [speedyapply/2027-AI-College-Jobs](https://github.com/speedyapply/2027-AI-College-Jobs) | International internships and new-grad roles | No licence file; do not pass the data on |
| [Adzuna](https://www.adzuna.in) (optional, needs a free key) | More jobs in India | Private use only |
| [GDELT](https://www.gdeltproject.org/) and public RSS feeds | Layoffs, hiring, funding | Headline and link only |
| [CanaryWhistle/us-warn-layoffs](https://huggingface.co/datasets/CanaryWhistle/us-warn-layoffs) | US layoff notices | CC BY 4.0 |
| [Hacker News](https://news.ycombinator.com/submitted?id=whoishiring) through the [Algolia API](https://hn.algolia.com/api) | Role and skill history | Monthly counts only |
| [Indeed Hiring Lab](https://github.com/hiring-lab) | Job posting trends abroad | CC BY 4.0 |
| Company fact sheets and named news reports | Headcount of five Indian IT companies | Each number links to its page |

LinkedIn, Naukri, Internshala, Indeed and Glassdoor are not scraped.

## Limits

- It sees only companies with a public job-board API, plus the lists above. Most Indian campus hiring happens elsewhere.
- Rules decide who can apply, and they can be wrong. Open the post before you apply. Your year (apart from the graduation year)
  and field of study are not checked yet.
- Company trends need about a month of daily runs.
- The radar describes the present. Its tests did not beat simple guesses about the future, and it says so.

More: [how it works](docs/METHODS.md), [a guided tour of the code](docs/EXPLAIN.md), [every source](docs/SOURCES.md),
[decisions](docs/DECISIONS.md). These started as one student's notes, so they say "I" and mention files that are not in this copy.

## Help out

See [CONTRIBUTING.md](CONTRIBUTING.md). You do not need to code: checking whether jobs were sorted correctly helps a lot.

## Licence

[GNU AGPL, version 3 or later](LICENSE). You may use, change and share Career Buddy. If you pass on a changed version, or let people use
one over a network, you must offer them its source code under the same licence.
