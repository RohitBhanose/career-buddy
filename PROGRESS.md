# Progress

After any interruption, reread `BUILD_PROMPT.md` and this file first.

| Step | Status | What is verified | Next |
|---|---|---|---|
| 0 Environment | done | Table below; first status code of every source in `docs/SOURCES.md` | |
| 1 Skeleton and data model | done | `buddy db rebuild` creates every table from empty folders; two rebuilds have the same fingerprint (`tests/test_storage.py`) | |
| 2 Company job boards | done | 79 live boards, 102 companies; a second run on the same day adds no duplicate rows | |
| 3 Other job sources | done | Student list: 100% of table rows accepted. Adzuna skipped: no key. Himalayas added (decision 29). Email import written last, experimental | |
| 4 Layoffs, news, headcount | done, with a gap | Over 150 events; 40 of 40 right in the second check by reading; 175 of 176 links answered. **Gap:** GDELT refused most searches, so news covers about two weeks, not 12 months | Daily runs add three days at a time |
| 5 Historical backfill | done | 36 months of Hacker News, two Hiring Lab series | |
| 6 Classification | done | Held-out 60: `eligible_now` precision 4 of 4, recall 4 of 6, accuracy 56 of 60 | Labels should be checked by a person |
| 7 Match score and digest | done | All 10 jobs read by me and open to current students; links confirmed through the Himalayas API | |
| 8 Company labels | done | Every company shows a label or the reason for none; every boundary tested | First labels possible after about 32 daily runs |
| 9 Radar | done | Ranked table with sample sizes; backtest runs and a test proves it never reads future months. It does worse than "no change" | |
| 10 Coach and weekly report | done | One skill, three jobs, sources on every claim | |
| 11 Commands | done | `buddy daily` twice in a row: 14,063 postings both times, 0 duplicate rows in every table. Only GDELT was refused. A run on the next UTC day added a second day of snapshots and still no duplicates | |
| 12 Dashboard | done | 8 pages load in normal and public mode; screenshots looked at in light, dark and phone width; no private value leaks | |
| 13 Daily automation | done locally | YAML parses; the same commands run here in the same order | **Not yet proven on GitHub** |
| 14 Tests, documents, handover | done | Three independent code reviews, 31 findings, all fixed, most with a new test; `scripts/verify.py` passes; `MORNING.md` written | Read `MORNING.md` |

## Environment

| Item | Value |
|---|---|
| Operating system | Windows 11 Home, 10.0.26300 |
| Python | 3.12.14 through uv (3.13.7 also installed) |
| git | 2.56.1, name and email configured |
| uv | 0.13.15 |
| Free disk space | 42 GB |
| Keys in `.env` | none (no `.env` file) |

**Reachable:** Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Himalayas, the student list, the US WARN dataset,
Hacker News, Indeed Hiring Lab, Free Press Journal, Business Today.

**Reachable only some of the time:** GDELT, which answered 429 (rate limited) to about half of the searches.

**Not used:** Adzuna needs a key and none was provided. Recruitee will need a company token from February 2027.
