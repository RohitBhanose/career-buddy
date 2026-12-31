<div align="center">

<h1>
<picture>
<source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.png">
<img src="docs/images/logo-light.png" alt="Career Buddy" width="420">
</picture>
</h1>

**Find jobs and internships you can really apply for, and see what to improve before you do.**

Free and open source, for students and recent graduates in India. It runs on your own computer.

[![Tests](https://github.com/RohitBhanose/career-buddy/actions/workflows/tests.yml/badge.svg)](https://github.com/RohitBhanose/career-buddy/actions/workflows/tests.yml)
[![Licence: AGPL v3](https://img.shields.io/badge/licence-AGPL--3.0-0b6b50)](LICENSE)
![Python 3.12 or newer](https://img.shields.io/badge/python-3.12%2B-0b6b50)

[Set up](#set-up) · [What it does](#what-it-does) · [Who it is for](#who-it-is-for) · [Your data](#your-data-stays-with-you) · [Help out](#help-out)

</div>

![The page Check a job: a match of 66 out of 100, the skills the student has and lacks, and a list of what to improve](docs/images/check-a-job.png)

<sub>The student and the job at Example Foods are made up.</sub>

## What it does

- **Finds jobs and internships.** It reads the job boards of 126 tech or 37 pharma employers, decides which posts fit your year, city and
  skills, and says why.
- **Checks any job you found.** Paste a post from LinkedIn, Naukri, Internshala or a college notice. You get a match out of 100 and a list of
  what to improve before you apply, with the biggest gain first.
- **Fits your resume to each job.** It reads your resume (PDF, Word or text) and your public GitHub, and never adds a claim they do not show.
- **Lists internship programmes** that no job board carries, with fees and last dates.
- **Keeps track** of what you applied for and when to follow up.
- **Coaches you.** One skill to learn and up to three jobs to apply for each week.
- **Watches the market.** Layoffs, hiring news and headcount, and which roles and skills are rising or fading.

![The page Jobs: a list of openings with scores, and the chosen one beside it](docs/images/jobs.png)

<sub>Openings collected on 31 December 2026 from public job boards, scored for a made-up student.</sub>

## Who it is for

| Your field | How far it is |
|---|---|
| Computer Science and IT | **Works best.** Who may apply was checked on real posts only for a second-year undergraduate. For other years it was tested with made-up posts |
| Pharmacy: B.Pharm, B.Pharm + MBA (Pharmaceutical Technology), M.Pharm, Pharm.D | **Experimental.** No person has checked the results on real posts yet. On 31 December 2026 it found 412 open pharma posts in India: 12 for a new graduate and none that clearly took a student |
| Other degrees | Not yet. A new field needs [only a folder of settings](CONTRIBUTING.md#add-a-field-of-study), no code |

This is an early version. Windows is where it was used most. On macOS and Linux the automatic tests pass, but no person has tried the app.

## Set up

You need two free programs, [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs the right Python by itself. On Windows, open **PowerShell** and
run this, then close PowerShell and open it again:

```
winget install Git.Git astral-sh.uv
```

Then, on any system:

```
git clone https://github.com/RohitBhanose/career-buddy.git
cd career-buddy
uv sync
uv run buddy app open
```

The app asks for your degree and graduation year, your resume, and the jobs and cities you want. Then it finds your first jobs. **This takes several
minutes**, because it reads every employer's job board. You need no account and no key.

| Later | How |
|---|---|
| Open the app again | `uv run buddy app open` in the same folder. On Windows, `uv run buddy app install` adds it to the Start menu |
| Get new jobs every day | Choose in the setup or under **Preferences**: by itself, a small window that asks first, or only when you press **Find new jobs**. Tried on Windows only |
| Change your answers | The **Preferences** page |
| Get the newest version | `git pull`, then `uv sync` |

Something does not work? [Open an issue](https://github.com/RohitBhanose/career-buddy/issues) and say what you did and what you saw. Leave out your resume and keys.

## Your data stays with you

- Your resume, contact details, answers and applications are kept in the `private/` folder on your computer.
- There is no account and no server of ours. The tool contacts the job boards and news sources listed below, and GitHub if you enter
  a user name there.
- Git ignores `private/`, your profile, collected jobs and reports. Keep it that way if you publish your own copy.

## AI is optional, with your own key

Everything above works without AI. If you want an AI to read unclear job posts and suggest clearer resume wording, add your own key in the setup or on
the **Preferences** page, where you can also remove it. Anthropic (Claude), Google Gemini, OpenAI, Groq, OpenRouter, Mistral and DeepSeek are in the list.
Any other service that accepts the OpenAI request format works too, and so does a program on your own computer such as Ollama. The key is tested first and
saved in the file `.env` on your computer. These services were tested with a stand-in, not yet with real keys: please report what does not work.

Your own account pays for the calls, at most 10 a day unless you change the limit. The **Preferences** page shows how many questions and
tokens were used, and for Claude an estimate of the cost. The service gets the text of an unclear
post, with your degree, year of study, graduation year and country. When you press the wording button it also gets your resume's summary and
bullet points, but not your contact details. Read the service's own terms: on Google's free level, for example, what you send may be used to improve its products.

## Applying

The app fits your resume to a job and shows every change. After you approve, it opens the form in a browser window and can fill it in.
**You check it and press send.** It never solves robot checks, signs in or creates accounts. On LinkedIn, Naukri, Internshala, Indeed
and Glassdoor you apply by hand.

A setting, `apply.press_send`, lets the helper press send on Greenhouse and Lever forms. It is off, and has not been proven on real
applications.

## Where the jobs and news come from

Only from sources that let programs in: public job-board APIs, employers' own job feeds and open datasets.
**LinkedIn, Naukri, Internshala, Indeed and Glassdoor are not scraped.** For a job you find there, use **Check a job**.

<details>
<summary><b>Every source and its terms</b></summary>

| Source | Used for | Terms |
|---|---|---|
| Greenhouse, Lever, Ashby, SmartRecruiters and Workable public job-board APIs | Openings of about 110 tech and 25 pharma companies | Public posting APIs; links go to the original post |
| Job feeds on the employers' own career sites | Openings in India at 13 tech employers, among them Wipro, EY, Capgemini and SAP, and 12 pharma employers, among them Sun Pharma, Cipla, Lupin and Biocon | No key; each site's robots.txt is read first; links go to the original post |
| Boards of other employers with posts in India, found through the [StoreSignal ATS job boards directory](https://github.com/storesignalhq/ats-job-boards) | More openings in India | Directory: CC BY 4.0. Jobs: the public posting APIs above |
| Careers pages on Keka | Openings at Indian startups | No key; robots.txt is read first; links go to the original post |
| Your own mailbox (optional) | Job alerts from Internshala, Unstop, LinkedIn, Naukri, Indeed and others. Connect it on the **Preferences** page | Opened read-only with an app password that stays on your computer |
| Organisations' own pages, read by hand | Internship programmes for pharmacy and engineering students, with fees and last dates | A link to each page and the date it was read |
| [Himalayas](https://himalayas.app) remote jobs API | Remote roles open to India | Credit and link back; do not pass the data on |
| [speedyapply/2027-AI-College-Jobs](https://github.com/speedyapply/2027-AI-College-Jobs) | International internships and new-grad roles | No licence file; do not pass the data on |
| [Adzuna](https://www.adzuna.in) (optional, needs your own key) | More jobs in India. Adzuna promises a free key for trying it out but may ask you to choose a paid plan; do not pay just for this. Add the key at the end of the setup or on the **Preferences** page | Private use only |
| [GDELT](https://www.gdeltproject.org/) and public RSS feeds | Layoffs, hiring, funding | Headline and link only |
| [CanaryWhistle/us-warn-layoffs](https://huggingface.co/datasets/CanaryWhistle/us-warn-layoffs) | US layoff notices | CC BY 4.0 |
| [Hacker News](https://news.ycombinator.com/submitted?id=whoishiring) through the [Algolia API](https://hn.algolia.com/api) | Role and skill history, and job posts open to India | Monthly counts; the posts are for private use only |
| [Indeed Hiring Lab](https://github.com/hiring-lab) | Job posting trends abroad | CC BY 4.0 |
| Company fact sheets and named news reports | Headcount of five Indian IT companies | Each number links to its page |

</details>

## Limits

- It sees only companies with a public job board or job feed, plus the lists above. Most Indian campus hiring happens elsewhere.
- Rules decide who can apply, and they can be wrong. Open the post before you apply. A post that asks for another field of study
  is not left out.
- Company trends need about a month of daily runs.
- The radar describes the present. Its tests did not beat simple guesses about the future, and it says so.

## Help out

You do not need to code. Checking whether jobs were sorted correctly helps a lot, above all in pharmacy. See [CONTRIBUTING.md](CONTRIBUTING.md) and the
[roadmap](docs/ROADMAP.md).

To read more: [how it works](docs/METHODS.md), [a guided tour of the code](docs/EXPLAIN.md), [every source](docs/SOURCES.md) and [decisions](docs/DECISIONS.md).
These started as one student's notes, so they say "I" and mention files that are not in this copy.

## Licence

[GNU AGPL, version 3 or later](LICENSE). You may use, change and share Career Buddy. If you pass on a changed version, or let people use
one over a network, you must offer them its source code under the same licence.
