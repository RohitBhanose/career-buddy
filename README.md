# Career Buddy

A free tool that helps students find jobs and internships they can really apply for. It runs on your own computer.

1. **Job finder.** Collects internships and fresher roles, decides which ones fit your year, city and skills, and says why.
2. **Resume.** Reads your resume (PDF, Word or text) and your public GitHub, and fits the resume to a job without inventing anything.
3. **Company tracker.** Follows openings, layoffs, hiring news and headcount: about 150 tech companies or 70 pharma companies, by your field.
4. **Radar.** Shows which roles and skills are rising or fading, and tests its own past calls in the open.
5. **Check a job.** Paste a post you found on LinkedIn, Naukri or a notice board. It gets a match out of 100 and a list of what to improve
   before you apply.
6. **Coach.** Picks one skill to learn and up to three jobs to apply to each week.

> **Early version**, for students and recent graduates **in India**.
>
> - **Computer Science and IT:** the rules for who may apply were checked on real posts only for a **second-year undergraduate**; for other
>   years they are tested with made-up posts.
> - **Pharmacy** (B.Pharm, B.Pharm + MBA in Pharmaceutical Technology, M.Pharm, Pharm.D): **experimental**. No person has checked its
>   results on real posts yet. On 31 December 2026 it found 390 open pharma posts in India, but only 11 for people who have just
>   graduated and none for students. You can help: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Set up

You need [uv](https://docs.astral.sh/uv/) and git. uv installs the right Python by itself.

```
git clone https://github.com/RohitBhanose/career-buddy.git
cd career-buddy
uv sync
uv run buddy app open
```

The app opens and asks for your degree, specialization and graduation year, your college and school marks if you like, your resume, and
the jobs and cities you want. Then it finds your first jobs, which takes a few minutes. You can change every answer later on the
**Preferences** page, or go through the setup again from there.

At the end you choose how new jobs come every day: a small window asks and you press **Start**, it happens by itself, or only when you press
**Find new jobs**. This was tried on Windows only; on macOS and Linux it is untested. `uv run buddy daily` does the same by hand. On Windows, `uv run buddy app install` adds Career Buddy to the Start menu.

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

| Source | Used for | Terms |
|---|---|---|
| Greenhouse, Lever, Ashby, SmartRecruiters and Workable public job-board APIs | Openings of about 110 tech and 25 pharma companies | Public posting APIs; links go to the original post |
| Job feeds on the employers' own career sites | Openings in India at 13 tech employers, among them Wipro, EY, Capgemini and SAP, and 12 pharma employers, among them Sun Pharma, Cipla, Lupin and Biocon | No key; each site's robots.txt is read first; links go to the original post |
| Organisations' own pages, read by hand | Internship programmes for pharmacy and engineering students, with fees and last dates | A link to each page and the date it was read |
| [Himalayas](https://himalayas.app) remote jobs API | Remote roles open to India | Credit and link back; do not pass the data on |
| [speedyapply/2027-AI-College-Jobs](https://github.com/speedyapply/2027-AI-College-Jobs) | International internships and new-grad roles | No licence file; do not pass the data on |
| [Adzuna](https://www.adzuna.in) (optional, needs your own key) | More jobs in India. Adzuna promises a free key for trying it out but may ask you to choose a paid plan; do not pay just for this. Add the key at the end of the setup or on the **Preferences** page | Private use only |
| [GDELT](https://www.gdeltproject.org/) and public RSS feeds | Layoffs, hiring, funding | Headline and link only |
| [CanaryWhistle/us-warn-layoffs](https://huggingface.co/datasets/CanaryWhistle/us-warn-layoffs) | US layoff notices | CC BY 4.0 |
| [Hacker News](https://news.ycombinator.com/submitted?id=whoishiring) through the [Algolia API](https://hn.algolia.com/api) | Role and skill history | Monthly counts only |
| [Indeed Hiring Lab](https://github.com/hiring-lab) | Job posting trends abroad | CC BY 4.0 |
| Company fact sheets and named news reports | Headcount of five Indian IT companies | Each number links to its page |

LinkedIn, Naukri, Internshala, Indeed and Glassdoor are not scraped.

## Limits

- It sees only companies with a public job board or job feed, plus the lists above. Most Indian campus hiring happens elsewhere.
- Rules decide who can apply, and they can be wrong. Open the post before you apply. A post that asks for another field of study
  is not left out.
- Company trends need about a month of daily runs.
- The radar describes the present. Its tests did not beat simple guesses about the future, and it says so.

More: [how it works](docs/METHODS.md), [a guided tour of the code](docs/EXPLAIN.md), [every source](docs/SOURCES.md),
[decisions](docs/DECISIONS.md). These started as one student's notes, so they say "I" and mention files that are not in this copy.

## Help out

See [CONTRIBUTING.md](CONTRIBUTING.md). You do not need to code: checking whether jobs were sorted correctly helps a lot.

## Licence

[GNU AGPL, version 3 or later](LICENSE). You may use, change and share Career Buddy. If you pass on a changed version, or let people use
one over a network, you must offer them its source code under the same licence.
