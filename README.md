# Career Buddy

A personal career tool for a computer science student in India. It runs once a day and does four jobs:

1. **Job finder.** Collects internships and fresher roles, decides which ones I can really apply for, and says why.
2. **Company tracker.** Follows openings, layoffs, hiring news and headcount for a watchlist of about 100 tech companies.
3. **Radar.** Shows which roles and skills are rising, steady or fading, with sample sizes and a public check of its own
   past calls.
4. **Coach.** Compares my skills with real postings, then picks one skill to work on and three jobs to apply to each week.

It uses official APIs, open datasets and public feeds only, works without any AI calls, and prints "Not enough data yet"
instead of guessing.

> **This public copy has the code only.** Some sources may not be republished (the student list, Himalayas, Adzuna), so the
> collected data, the reports, the labelled job postings, my profile, some working notes and the daily GitHub workflow are left
> out. The documents still mention them. If you store your own data in a copy of this project, keep that copy private.

## Set up

Needs [uv](https://docs.astral.sh/uv/) and git. uv installs the right Python by itself. The commands are the same on Windows, macOS
and Linux.

```
uv sync
cp config/profile.example.yaml config/profile.yaml
uv run buddy db rebuild
uv run streamlit run dashboard/app.py
```

The example profile is a made-up student. Put your own details in `config/profile.yaml`: graduation year, cities, skills and
preferred roles decide everything else. The dashboard starts empty; `uv run buddy daily` collects the first data.

With the example profile, every test passes except one, which checks headcount figures that are left out of this copy. Some
tests depend on the profile, so expect more failures after you change it.

**Keys are optional.** Copy `.env.example` to `.env` and fill in what you have. `.env` is ignored by git.
Free Adzuna keys come from [developer.adzuna.com](https://developer.adzuna.com/).

## Commands

| Command | What it does |
|---|---|
| `uv run buddy daily` | The whole daily pipeline. Ends with a table of what worked and what failed |
| `uv run buddy digest` | Writes `reports/daily/<date>.md`: jobs I can apply for, deadlines, company news |
| `uv run buddy weekly` | Writes `reports/weekly/<week>.md`: trends, companies, one skill, three jobs |
| `uv run buddy company TCS` | One company: label, evidence, openings, headcount, news |
| `uv run buddy radar` | Rising, steady and fading roles and skills |
| `uv run buddy gaps` | Skills that suitable jobs ask for and I do not have |
| `uv run buddy apply add <job_id>` | Track an application; `apply update` and `apply list` too. It never contacts anyone |
| `uv run buddy doctor` | Warns about stale sources, falling row counts and changed formats |
| `uv run buddy collect`, `classify`, `db rebuild` | Single steps of the pipeline |
| `uv run pytest` | Offline tests; the network is blocked |
| `uv run python scripts/verify.py` | The final checks, one line each |

## How it works

```
sources ──> Parquet files in data/ ──> DuckDB cache ──> rules ──> reports, dashboard
            (the truth, in git)        (rebuilt)
```

- **Storage.** Each posting version and each day's list of open jobs is written once and never changed. When a job opened, closed
  or came back is worked out from those lists.
- **Rules, not a black box.** Every eligibility decision keeps the sentence from the posting that caused it.
- **Automation.** `.github/workflows/daily.yml` runs the pipeline at 01:17 UTC (06:47 in India) and commits `data/` and `reports/`.

More detail: [docs/METHODS.md](docs/METHODS.md) (formulas, thresholds, weaknesses), [docs/EXPLAIN.md](docs/EXPLAIN.md) (a guided tour with
interview questions), [docs/SOURCES.md](docs/SOURCES.md) (every source, its terms and its failures),
[docs/DECISIONS.md](docs/DECISIONS.md).

## Dashboard

Eight pages: Today, Jobs, Companies, Layoffs and hiring, Radar, Coach, Applications, Data health. Setting `PUBLIC_MODE=1` hides private
sources, the profile, applications and full job descriptions:

```
# Windows PowerShell
$env:PUBLIC_MODE = "1"; uv run streamlit run dashboard/app.py

# macOS and Linux
PUBLIC_MODE=1 uv run streamlit run dashboard/app.py
```

`PUBLIC_MODE` protects what the dashboard shows. It does not make the files in `data/` safe to publish.

## Data sources and credits

| Source | Used for | Terms |
|---|---|---|
| Greenhouse, Lever, Ashby, SmartRecruiters and Workable public job-board APIs | Openings of watchlist companies | Public posting APIs; links go to the original post |
| [Himalayas](https://himalayas.app) remote jobs API | Remote roles open to India | Credit and link back; private use |
| [speedyapply/2027-AI-College-Jobs](https://github.com/speedyapply/2027-AI-College-Jobs) | International internships and new-grad roles | No licence file found, so private use only and never republished |
| [Adzuna](https://www.adzuna.in) (optional key) | More jobs in India | Private use only, labelled |
| [GDELT](https://www.gdeltproject.org/) and public RSS feeds of news sites and company newsrooms | Layoffs, hiring, funding | Headline and link only |
| [CanaryWhistle/us-warn-layoffs](https://huggingface.co/datasets/CanaryWhistle/us-warn-layoffs) | US layoff notices | CC BY 4.0 |
| [Hacker News "Who is hiring?"](https://news.ycombinator.com/submitted?id=whoishiring) through the [Algolia API](https://hn.algolia.com/api) | Role and skill history | Monthly counts only |
| [Indeed Hiring Lab](https://github.com/hiring-lab) | Job posting trends abroad | CC BY 4.0 |
| Company fact sheets and named news reports | Headcount of five Indian IT companies | Each number links to its page |

LinkedIn, Naukri, Internshala, Indeed and Glassdoor are not scraped, directly or through anyone else.

## Limits

- It sees only companies with a public job-board API, plus the lists above. Most Indian campus hiring happens elsewhere.
- Eligibility is decided by rules that read English wording. Open the post before applying.
- Company labels need about a month of daily runs before the first one appears.
- The radar describes the present. Its backtest did worse than assuming nothing changes, and it says so.
- Job-alert email import is experimental: it was written without a real sample.
- The GitHub workflow has been run locally command by command, but is **not yet proven on GitHub**.
