# Explain this project

This is for me, so I can defend every part of Career Buddy in an interview. Read it next to the code.

## 1. The one-minute version

Career Buddy collects job postings from companies' own public job boards every day, works out which ones a
second-year student in India can apply for, follows layoffs and headcount for a watchlist, and measures which
skills are asked for more or less often. It stores raw history in Parquet files, rebuilds a DuckDB database from
them, and writes a daily digest and a weekly report. Every claim it shows has a source or a sample size, and when
there is too little data it says so.

The path of the data:

```
public APIs and feeds
      |  sources/*.py       one module per source, all returning the same Job model
      v
ingest.py                   decides what is new, protects history
      v
data/*.parquet              the source of truth, committed to git
      |  storage/rebuild.py  derives current state with SQL
      v
career_buddy.duckdb         a cache that can be deleted at any time
      v
labels, radar, coach  -->  reports/*.md and the Streamlit dashboard
```

## 2. The database design

### Why Parquet plus DuckDB

Parquet is a column-based file format: it compresses well and keeps types. DuckDB is a database that runs inside
the Python process, with no server, and can query Parquet directly. The Parquet files are the truth. The DuckDB
file is only a cache, so it is not in git and `buddy db rebuild` can always recreate it. If I find a bug in how
something is derived, I fix the SQL and rebuild; no data is lost.

### Facts are stored, conclusions are derived

The most important idea in the design is what is **not** stored. The obvious approach is a `jobs` table with
`last_seen` and `closed_at` columns that are updated every day. That has two problems: every open job changes every
day, so git would store megabytes of new data daily, and one buggy run could corrupt history for good.

Instead, two kinds of facts are stored:

- `jobs`: the text of a posting, written once, on the day that version was first downloaded.
- `job_snapshots`: for each company and day, whether the fetch worked and the list of open job ids.

From these, SQL derives `first_seen`, `last_seen`, `closed_at` and `repost_count` on every rebuild. This pattern
is called *event sourcing*: store what happened, compute the current state.

### Tables and keys

| Table | One row is | Key |
|---|---|---|
| `jobs` | one posting (newest version after the rebuild) | `job_id`, which is source, feed and the source's own id joined |
| `job_snapshots` | one company on one day | `date, company_id` |
| `job_labels` | our reading of one version of a posting | `job_id, content_hash` |
| `company_events` | one layoff, funding round, hiring drive and so on | `event_id` |
| `headcount` | one company, quarter and source | `company_id, period_end, source_url` |
| `mentions` | how many posts named a skill or role in a month | `month, source, entity_type, entity` |
| `predictions`, `prediction_outcomes` | one call, and later its result | `id` |
| `runs` | one attempt to use one source | `run_id` |

`content_hash` is a fingerprint of title, location and description. If a company edits a posting, the hash changes,
a new version is stored and it is classified again. If nothing changed, nothing is written.

The key of `headcount` includes the source URL on purpose: when two sources disagree, both rows are kept.

### Files that can never be rewritten

`job_snapshots` and `predictions` are frozen: `storage/store.py` raises `FrozenPartitionError` if code tries to
change a file from an earlier day. A snapshot cannot be downloaded again later, and a prediction that can be edited
proves nothing.

## 3. The five most important SQL queries

All of them are in `src/career_buddy/storage/rebuild.py` or the module named.

### Query 1: when did each job open and close? (`JOBS_SQL`)

This is a "gaps and islands" problem. In plain words: number the successful fetches of each company 1, 2, 3 and so
on; find the last number in which a job appeared; if fetch number *last + 2* exists, the job has been missing twice
in a row, so it is closed.

```sql
WITH versions AS (
    SELECT *, row_number() OVER (PARTITION BY job_id ORDER BY fetched_at DESC, content_hash) AS newest,
           min(fetched_at) OVER (PARTITION BY job_id) AS first_fetched
    FROM raw_jobs
),
```
- `row_number() OVER (PARTITION BY job_id ORDER BY fetched_at DESC)` numbers the versions of each posting, newest
  first. Keeping only `newest = 1` later gives one row per job.
- `content_hash` is added to the ordering so that a tie always resolves the same way. Without it two rebuilds could differ.
- `min(...) OVER` keeps the first download time without collapsing the rows, which a `GROUP BY` would do.

```sql
good AS (
    SELECT company_id AS feed_id, date, open_job_ids,
           row_number() OVER (PARTITION BY company_id ORDER BY date) AS fetch_no
    FROM job_snapshots WHERE fetch_ok
),
```
- `WHERE fetch_ok` removes failed fetches **before** numbering. This one condition is why a failed fetch can never
  close a job: the numbers simply skip that day.

```sql
seen AS (
    SELECT feed_id, date, fetch_no, unnest(open_job_ids) AS job_id FROM good
),
```
- `unnest` turns a list `[a, b, c]` into three rows, so a list column becomes something we can group.

```sql
gaps AS (
    SELECT *, fetch_no - lag(fetch_no) OVER (PARTITION BY job_id ORDER BY fetch_no) - 1 AS missed FROM seen
),
```
- `lag` looks at the previous row of the same job. If it was in fetch 3 and next in fetch 6, then `6 - 3 - 1 = 2`
  fetches were missed, which means it had closed and came back.

```sql
span AS (
    SELECT job_id, any_value(feed_id) AS feed_id, min(date) AS first_day, max(date) AS last_day,
           max(fetch_no) AS last_no, count(*) FILTER (missed >= 2) AS came_back
    FROM gaps GROUP BY job_id
)
```
- One row per job: first day, last day, last fetch number, and how often it returned after closing.
- `FILTER` counts only the rows that match, inside a normal `GROUP BY`.

```sql
FROM versions v
LEFT JOIN span s USING (job_id)
LEFT JOIN good second_miss ON second_miss.feed_id = s.feed_id AND second_miss.fetch_no = s.last_no + 2
WHERE v.newest = 1
```
- The last join asks: is there a second successful fetch after the last time we saw this job? If yes, its date is
  `closed_at`. If no, the `LEFT JOIN` gives `NULL`, meaning still open.

### Query 2: reposts (`REPOSTS_SQL`)

```sql
SELECT later.job_id, count(DISTINCT earlier.closed_at) AS n
FROM jobs later JOIN jobs earlier
  ON  later.company_id = earlier.company_id
  AND norm_title(later.title) = norm_title(earlier.title)
  AND lower(coalesce(later.location, '')) = lower(coalesce(earlier.location, ''))
  AND later.job_id <> earlier.job_id
  AND earlier.closed_at IS NOT NULL
  AND later.first_seen > earlier.first_seen
  AND later.first_seen - earlier.last_seen > INTERVAL 0 DAY
  AND later.first_seen - earlier.closed_at <= to_days(60)
GROUP BY later.job_id
```
- This is a *self-join*: the table is joined to itself to compare postings with each other.
- `norm_title` is a Python function registered in DuckDB, so SQL and Python agree on what "same title" means.
- `coalesce(x, '')` matters because `NULL = NULL` is not true in SQL. Two jobs without a location would never match.
- The time conditions say the new posting appeared after the old one was gone, and within 60 days of it closing.
- `count(DISTINCT earlier.closed_at)` counts closing days, not postings. Two identical openings that closed together and came
  back once are one repost, not two.

### Query 3: the list I choose from (`open_jobs` view)

```sql
SELECT j.*, l.* EXCLUDE (job_id, content_hash, deadline), coalesce(j.deadline, l.deadline) AS apply_by, ...
       (date_diff('day', coalesce(j.posted_at, j.first_seen)::DATE, a.day) > 60
        OR j.repost_count >= 2) AS possibly_inactive
FROM jobs j CROSS JOIN as_of a
LEFT JOIN job_labels l ON l.job_id = j.job_id AND l.content_hash = j.content_hash
LEFT JOIN companies c ON c.id = j.company_id
WHERE j.closed_at IS NULL AND j.job_id NOT IN (SELECT job_id FROM job_duplicates)
```
- Labels are joined on the id **and** the hash, so an old label is never shown for a posting that was edited.
- `LEFT JOIN` keeps a job even if it has no label yet, so nothing disappears silently.
- `as_of` is a view with one row: the newest snapshot date. Using it instead of today's date means the same files
  always give the same answer.
- The flag is called "possibly inactive" because age is only a hint. The project never calls a job fake.

### Query 4: openings per company per day (`daily_openings` view)

```sql
SELECT s.date, s.company_id, count(listed.job_id) AS open_total,
       count(listed.job_id) FILTER (roles.role IS NOT NULL AND roles.role <> 'not_tech') AS open_tech
FROM job_snapshots s
LEFT JOIN listed ON listed.date = s.date AND listed.company_id = s.company_id
LEFT JOIN roles ON roles.job_id = listed.job_id
WHERE s.fetch_ok GROUP BY s.date, s.company_id
```
- Starting `FROM job_snapshots` and using `LEFT JOIN` means a company with zero openings gives a row with 0. Starting
  from the jobs would give no row at all, and "zero openings" would look the same as "we did not check".
- `count(listed.job_id)` ignores `NULL`, so an empty day counts 0, while `count(*)` would count 1.
- The company labels take a 7-day median of this. A median ignores one strange day; an average would not.

### Query 5: latest number per company (`companies/headcount.py`)

```sql
SELECT * FROM headcount
QUALIFY period_end = max(period_end) OVER (PARTITION BY company_id)
ORDER BY company_id, source_url
```
- `QUALIFY` filters on a window function, the way `HAVING` filters on an aggregate. Without it I would need a subquery.
- It keeps **all** rows of the newest quarter, not one, so that disagreeing sources stay visible.

## 4. The trend method

**Shares, not counts.** If I add ten companies, every count goes up. So the question is always: out of all postings,
what share mentions this skill?

**Same season.** Hiring has seasons. The latest three complete months are compared with the same three months a year
earlier, so summer is compared with summer.

**Is it more than luck?** A two-proportion z-test compares `x1/n1` with `x2/n2`. Assume first that nothing changed and
pool both periods: `p = (x1 + x2) / (n1 + n2)`. The expected random wobble of the difference is
`sqrt(p(1-p)(1/n1 + 1/n2))`. Divide the real difference by it to get `z`. The p-value is the chance of a difference at
least this large if nothing had changed.

**Many tests need a correction.** Testing 200 skills at p < 0.05 gives about 10 false alarms even if nothing moved.
Benjamini-Hochberg sorts the p-values and multiplies each by (number of tests / its rank), which limits the expected
share of false alarms among the calls. I use corrected p < 0.10: up to about one in ten calls may be wrong.

**Large enough to matter.** With many posts a tiny change can be statistically real and still useless, so the share
must also move by 20% or more, and there must be at least 30 mentions.

**Does it predict?** The backtest replays the rule at each past month using only data that existed then, and scores its
probabilities with the Brier score, the mean of `(probability - what happened)^2`. Lower is better. It is compared with
a simple baseline. The result, good or bad, is in `docs/METHODS.md`.

## 5. Fifteen likely interview questions

**1. Why DuckDB and not PostgreSQL or MySQL?**
One user, one machine, analytical queries. DuckDB needs no server, reads Parquet directly and is fast at scanning
columns. With several people writing at once I would choose PostgreSQL.

**2. Why keep Parquet files in git? Is git not for code?**
It is a trade-off for a small personal project: free history, free hosting, and a scheduled job can commit. It works
because each day adds a small new file and rarely changes old ones. With larger data I would use object storage.

**3. How do you know a job has closed?**
It must be missing from two successful fetches in a row. Failed fetches are removed before counting, so an outage can
never close a job. A board that drops from more than ten jobs to zero is treated as failed until the next day confirms it.

**4. What makes the pipeline idempotent?**
Every table has a key, and writing means merging by key. A job is written only if its content hash or deadline changed. Running the
pipeline twice on one day therefore gives no duplicate rows. `scripts/verify.py` collects every job source a second time into a
copy of the data and counts them.

**5. How do you find duplicates across sources?**
Only postings of the same company from different sources are compared. The normalised titles must be at least 90%
similar, the location must be compatible, and if both have descriptions those must be similar too. Two postings with
the same title on one company's own board are kept: those are usually two openings.

**6. Why rules instead of a machine learning model for eligibility?**
I had no labelled data, I need a reason for every decision, and mistakes must be easy to fix. Rules give all three. The
labels I create while checking could later train a model, and then the rules are the baseline it has to beat.

**7. How did you measure the classifier?**
Real postings were labelled before anyone looked at the classifier's answer. One half was used to tune, the other half
only to measure. When rules changed, a fresh held-out sample was drawn, because a test set you tune on stops being a test.

**8. Why do you report precision for `eligible_now`?**
Precision asks: of the jobs shown to me, how many can I really apply for? A false positive wastes my time on every
digest. Recall matters too, which is why unclear jobs are listed separately and not hidden.

**9. What is wrong with multiple testing, and what did you do?**
Each test has a chance of a false alarm, so many tests give many false alarms. I used Benjamini-Hochberg, which controls
the false discovery rate and is less strict than Bonferroni, which would hide most real changes.

**10. What is look-ahead bias and how did you prevent it?**
Using information in a backtest that was not available at the time. The rule receives a slice of the data that ends at
the decision month. A test changes every later month and checks that the calls stay identical.

**11. How do you handle an API that fails or limits you?**
Three attempts with growing waits, `Retry-After` is respected, and each host has a minimum time between requests. After
that the failure is written to `runs`, the other sources continue, and the digest lists the problem.

**12. Job text comes from the internet. What can go wrong?**
It can contain HTML or scripts, so everything is escaped before display and only http(s) links are allowed. It can also
contain instructions aimed at an AI. Claude reads the internships and entry-level tech posts that the rules leave as `unclear`; it gets no tools and its answer is
accepted only if it quotes a sentence that is really in the posting.

**13. Why are sources never combined into one score?**
Each has a different bias. Hacker News leans towards US startups, the Hiring Lab data has no India, and my watchlist is
hand-picked. An average of three biased numbers looks precise and means nothing.

**14. How would you scale this to 10,000 companies?**
Asynchronous fetching with a queue, object storage instead of git, incremental updates instead of a full rebuild, and
monitoring per provider. The adapter interface and the snapshot design would stay.

**15. What is the weakest part?**
The history is short: company trends need 32 days, and until then the project only shows facts. The watchlist is not a
random sample of employers. And the eligibility rules read English text, so unusual wording ends up as `unclear`.

## 6. Five exercises

Each changes real code. Write the test first. Hints only, no solutions.

1. **Add a new skill.** Pick a tool that is missing from `config/fields/computing/skills.yaml` and has a confusing short name.
   *Hint:* look at how `go` and `r` use context rules, and add one sentence that must match and one that must not to
   `tests/test_skills.py`.

2. **Say when pay is not stated.** The digest shows `pay: ...` only when a post names it, so silence is easy to miss.
   *Hint:* `common.requirements` in `reports/common.py` builds that line. The text came from the internet, so which helper does
   it go through, and does your own fixed text need it?

3. **Warn about slow sources.** Make `buddy doctor` report a source whose last run took three times as long as usual.
   *Hint:* `runs` has `started_at` and `finished_at`. Copy the shape of the falling-rows check in `doctor.py`, including
   its rule for too little history.

4. **Change when a job counts as closed.** Require three missed fetches instead of two, and make the number a setting.
   *Hint:* two places in `JOBS_SQL` depend on it, not one. Which tests in `tests/test_storage.py` should fail first?

5. **Add a job board provider.** Pick one with a documented public API.
   *Hint:* copy the smallest adapter in `sources/`, register it in `sources/boards.py`, and test what happens when the
   answer is an error page instead of JSON. It must be a failed fetch, never "zero jobs".
