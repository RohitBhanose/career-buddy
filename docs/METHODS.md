# Methods

Every formula and threshold in plain English, then the known weaknesses. If the code and this page disagree, the code is
right and this page has a bug.

## 1. Which postings are open

- Every successful fetch writes one row per company per day to `job_snapshots`: the list of open job ids.
- `first_seen` is the first snapshot that lists a job, `last_seen` the latest.
- A job is **closed** when it is missing from two successful daily fetches in a row. A failed fetch counts for nothing, and
  a second run on the same day is not a second day of evidence.
- A board that shows zero jobs after having more than ten is treated as a failed fetch until the next day confirms it.
- **Repost:** same company, title and location back within 60 days of closing.
- **Possibly inactive:** open for more than 60 days, or reposted twice. It means "check before you spend an evening on it",
  not that the job is fake.

**Duplicates across sources.** Two postings of one company are the same job when they share title and link, or when all of
these hold: title similarity at least 90 of 100, location similarity at least 60 (a missing location is compatible), and
description similarity at least 70 when both have a description. The company's own board wins over a list that points at it.
Two postings on the *same* board are never merged: a company that lists one title three times may have three openings.

## 2. Role, skills and requirements

**Fields of study.** Everything about one field is a pack in `config/fields/`: roles, skills, employers, study links, news feeds and search
words. My profile names my field, and that chooses the pack. In the pharmacy pack a title that other fields use too, such as "Marketing
Intern", counts only when the post also contains two different pharmacy words, and a title that says nothing, such as "Trainee - Analyst",
is read from the description. At a company marked `own_field`, which only makes or tests medicines, neither is needed. The pharmacy rules were tuned by reading about 1,000 real titles on 31 December 2026. No person has checked
their results on real posts, so the app calls that pack experimental.

- **Role:** ordered patterns in the `roles.yaml` of my field on the title first, then on the description when the title is vague.
- **Skills:** each field has its own `skills.yaml`; the one of computing holds 259 skills with their other spellings. Confusing names (R, C, Go, Spark, Excel) count
  only in a technical context. "Required" and "nice to have" are separated by the headings and wording of the post.
- **Requirements:** minimum years, degree, graduation batch, length, pay, deadline, place, visa and work permit terms. Each
  value keeps the sentence it came from, and that sentence is shown as the reason.

## 3. Eligibility

My year of study is worked out from my graduation year and the length of my course, so it moves up by itself every July
(`student.py`). The same post is read differently for a first-year, a final-year, a graduate or a Master's student.

The rules run in this order and stop at the first that decides:

1. **Place.** On site only in my cities in India, or remote work I can do from India. A job abroad passes only if the post says
   it sponsors visas. If the place cannot be told, the answer is `unclear`.
2. **Hard blocks → `not_eligible`.** A higher degree than mine (for a Bachelor's student, a Master's or PhD), more than one year of experience, a mid-level ("II"), senior, lead or
   manager title whatever years the post states, a work permit I do not have, or students of one named college only.
3. **Internships.** Open to students in general, to my year or to my batch → `eligible_now`. Only for later years or an
   earlier batch, or for people who have finished a degree → `eligible_later`. Only for years I have passed, or for students
   when I have graduated → `not_eligible`. No word on who can apply → `unclear`.
4. **Full-time roles** for freshers, new graduates or 0 to 1 year → `eligible_later`, because they need a finished degree. A
   graduate gets `eligible_now`, and so does a final-year student when the post names their batch.
5. Anything the post does not say → `unclear`. A stated deadline that has passed also gives `unclear`.

The description beats the title: "Intern" can still mean PhD only. The one exception is a mid-level or senior title, which
always blocks. Labels are worked out again when the rules, the dictionaries or my profile change, or a deadline passes.

### How the eligibility rules were checked

These checks were made for a second-year student. The rules for other years have tests with made-up posts, but no hand-labelled
real ones yet.

- 120 postings were labelled: 60 for tuning and 60 held out. They were drawn by title words, place and source, **without looking
  at the classifier's answer**. Student roles within reach are rare, so they are over-sampled. The scores therefore describe
  this mix and not all postings. (Two further sets of 60 were drawn for extra rounds, but the first round passed, so they
  were not needed.)
- Each posting was read and labelled following `docs/LABELLING.md` before its prediction was seen. The held-out postings
  were read twice, independently, and disagreements were settled by reading the post again.
- Precision of `eligible_now` = of the jobs I am told I can apply for, how many I really can. Recall = of the jobs I could
  apply for, how many were found. Precision matters more: a false promise costs an evening.
- The labels are in `tests/fixtures/labelled_jobs.csv`, and every round, good or bad, is in `data/evaluations/eligibility.json`.

| Result | Postings | Told "apply now" | Right | Precision | Recall |
|---|---|---|---|---|---|
| Tuning set (the rules were adjusted on it) | 60 | 5 | 5 | 100% | 100% |
| **Held-out set** | 60 | 4 | 4 | **100%** | 67% (4 of 6) |
| Every other "apply now" posting, read blind among look-alikes | 46 | 46 | 44 | 96% | not measured |

- Overall, 56 of the 60 held-out postings got the right class. All four errors went to `unclear`: two internships open to
  students, one for graduates and one that asks for long experience.
- Four positives is a small number. The third row is broader but not held out, because some of those postings had been seen while
  the rules were written. Its two errors are internships for psychology and mechanical engineering students. Six more postings
  joined after the last rule change. I read them once, not blind: five are right, one wants a business degree.
- Six of the first held-out postings had been seen by the rule writer. They were replaced before anything was scored.
- The role was right for 73% of the held-out postings, 90% of the tuning set. Most misses are neighbouring roles, such as
  backend read as software.

## 4. Match score, out of 100

Only `eligible_now` jobs are ranked in the top 10. Eligibility decides who is scored; it adds no points.

| Part | Points | How |
|---|---|---|
| Skills | 40 | 40 × (weight of skills I have ÷ weight of all skills asked). Required skills weigh 2, others 1. A skill I am learning counts half. No recognised skill: 0 |
| Role | 20 | First choice 20, each later choice an equal step less, a role not on my list 0 |
| Place | 15 | My city or remote 15; abroad with sponsorship 9; remote with no countries stated 8; India with no city 8; not clear 5 |
| Freshness | 15 | Posted within 3 days 15, 7 days 12, 14 days 9, 30 days 6, 60 days 3, older 0. When only the day we first saw it is known, at most 7.5 |
| Company label | 10 | Growing 10, Steady or Shifting 6, unknown 5, Freezing 2, Shrinking 0 |

A posting in which no skill was recognised ranks below every posting whose skills could be read. City copies of one opening
are shown once. A job already shown in the last 60 days is never shown as new again.

## 5. Company labels

- **Openings** = open tech roles, as the median of the last 7 days. It is compared with the 7-day median from 28 days earlier.
  Each window needs at least 4 successful fetches.
- **Cuts** = a `confirmed` or `reported` layoff in the last 90 days. An `unconfirmed` one is shown but does not change a label.

| Label | Rule |
|---|---|
| Growing | openings up 15% or more, no cuts |
| Steady | between -30% and +15%, no cuts |
| Freezing | down 30% or more, no cuts |
| Shifting | cuts, and openings down less than 10%, flat or up |
| Shrinking | cuts, and openings down 10% or more |
| Not enough data yet | under 28 days of history, or fewer than 10 openings at the start |

With the 4-fetch rule the first labels can appear after 32 days of daily runs. Until then a company with cuts says "Cuts
reported, hiring trend not known yet". Companies without a public job board never get a label based on openings.

## 6. News events

- Articles come from the GDELT news index and from public RSS feeds listed in the `news.yaml` of my field. US layoff notices come from the
  CanaryWhistle WARN dataset.
- Rules read the **headline**: company, type, number, percentage, country. Denials, "may cut", old news and lists of several
  companies are handled separately.
- Articles are one event when company and type match, dates are within 14 days, and numbers are similar (people within a
  factor of 1.25, percentages within 2 points). Different numbers are kept as a range and never averaged.
- **confirmed:** the company, a filing or a government notice. **reported:** at least two independent news domains; copies of
  one wire story, or near-identical headlines, count once. **unconfirmed:** one source.
- Hand corrections, each with a source, are in `data/curated/events.yaml` and are applied last.

| How well the rules read headlines | Company right | Type right |
|---|---|---|
| Random 40, first round | 39 of 40 | 40 of 40 |
| Fresh random 40, after fixing a number read as a company | 40 of 40 | 40 of 40 |
| All 128 stored news events, read by a second reader | 128 | 128 |

Both readers were AI agents and saw headlines only. Numbers, countries and missed events were not scored. Details:
`data/evaluations/events.json`.

## 7. Radar: rising, steady, fading

- The number is always a **share of postings**, never a count. Three more postings in a month with twice as many posts is a fall.
- Hacker News: the latest 3 complete months against the same 3 months a year earlier, which removes seasonal effects. The
  previous 3 months are shown for information.
- **Test:** a two-proportion z-test asks how surprising the difference would be if nothing had changed. Testing hundreds of
  skills produces false alarms, so p-values get a **Benjamini-Hochberg correction**: at 0.10, about one call in ten may be
  a false alarm.
- **Rising:** share up 20% or more *and* corrected p below 0.10. **Fading:** the same downwards. **Steady:** everything else.
  **Too little data:** under 30 mentions in the two periods together.
- **Our own job boards** get a separate panel: new postings in 28 days against the 28 days before, only for companies fetched
  successfully on at least 80% of days in both periods. Each company's first-day stock is left out, so this needs 51 days.
- **Open to freshers:** the share of a role's open postings that are `eligible_now` or `eligible_later` for me. A role can be rising
  and closed to beginners. Lists that are not a fair picture of the market (the student list, Himalayas searches, Adzuna,
  job alerts, Hacker News posts and pasted posts) are left out because they would distort it.
- **Indeed Hiring Lab** series are shown as published, in their own panel.
- Sources are never merged into one score.

### Predictions and the backtest

- Each Rising or Fading call is logged with a probability and a 90-day horizon, and is checked automatically when due. Past
  predictions cannot be rewritten: the storage code refuses.
- **Probability** = (earlier correct calls + 1) ÷ (earlier calls + 2), in the same direction.
- **Backtest:** the rule is replayed month by month on the Hacker News history. At each month it is handed only the rows up to that
  month. `tests/test_backtest.py` changes the future and checks that no earlier decision moves.
- **Brier score** = average of (probability − outcome)², where the outcome is 1 or 0. Lower is better; always saying 50% gives 0.250.

| Backtest result, 26 December 2026 | Value |
|---|---|
| Calls checked | 148, about 44 different roles and skills, over 17 months |
| Right | 45% |
| Brier score of the rule | 0.289 |
| Brier score of "no change" (50%) | 0.250 |
| Brier score of the usual rate | 0.261 |

**The rule is worse than the baseline, so the radar describes the present and does not predict.** Most changes over a year partly
reverse in the next three months. The full record is `data/evaluations/backtest.json`.

### The trained growth model

- **Question:** will a role's or skill's share of Hacker News postings be at least 20% higher (months M+2 to M+4 against M-2 to M)?
  For Indeed: will the software or data postings index of a country be at least 5% higher in three months?
- **Model:** a strongly regularised logistic regression on recent changes, size and the state of the whole market
  (`radar/forecast.py`). At each past month it is trained only on examples whose outcome was already known.
- **Baselines:** nothing grows; the usual rate; the gap to a smoothed level; pure counting noise around an unchanging share
  (*steady*); and the last two together (*bounce back*). The model must beat all of them, and a 90% interval for the gain over the
  best one must lie above zero.

| Result with data to November 2026 | Hacker News | Indeed |
|---|---|---|
| Past forecasts checked | 1,190 over 17 months | 530 over 53 months |
| Brier score of the model | 0.147 | 0.109 |
| Best baseline | 0.148, bounce back | 0.077, nothing grows |
| 90% interval of the gain | -0.0005 to 0.0019 | -0.068 to -0.003 |

**Neither passes, so no forecast is shown.** Most apparent growth on Hacker News is a small count bouncing back from a chance dip.

**How the test itself was checked:** on made-up data without a predictable trend it passed 2 of 24 times (0 of 8 with constant
shares, 2 of 16 with random drift). With real momentum built in it passed 3 of 6 times, so it can miss a weak trend. The noise
baselines were added after the first results were seen. They only make passing harder.

## 8. Skill gap

`score = share of suitable postings asking for the skill × distance × boost`

- Suitable postings: `eligible_now` or `eligible_later`, in my preferred roles, naming at least one skill. One title at one company
  counts once.
- Distance: know it 0, learning it 0.5, missing 1. Boost: 1.1 when the radar says Rising, otherwise 1.
- Under 10 suitable postings the page says "Not enough data yet". Broad words such as "agile" or "data science" are left out,
  because nobody can learn them in a week.
- The weekly skill is the biggest gap that has a study plan in the `learning.yaml` of my field whose documentation link answered when it was
  checked. The three weekly jobs are the best scores not yet applied to, at most two from one company.

## 9. My skills and the fitted resume

**Where a skill is looked for.** Jobs, projects and skill lists on the resume; and for up to 20 of my own public repositories
(no forks): languages, imports, dependency files and files such as `Dockerfile`. A repository's description counts as a mention.

**Level.** *Have* = at least two places, one of which is a job, a project or code. *Learning* = anything less. A skill found nowhere keeps
the level my profile gave it. My own choice overrules all of this.

**Where I stand.** For each preferred role, the eight skills its open postings ask for most, counted once per company and title, from at least
5 postings I can apply to now or later. Fewer than that: "Not enough data yet".

**Fitting the resume.** Projects, bullets and skills that match the post move up. A project from GitHub is added only when its code shows a
skill the post asks for, at most two. When the text does not fit one page, the least relevant lines go first. Nothing is reworded unless I ask.

**Weak points.** The reader follows headings and layout, so an unusual resume needs correcting on the *Resume text* tab. Using a library is not
the same as knowing it well: the level says that there is evidence, not how good I am.

## 10. Known weaknesses

**Eligibility**
- The labels were made by AI readers following a written guide, not by me. That is why `MORNING.md` lists twenty to check by hand.
- About 60 postings per held-out set, of which only a handful are `eligible_now`: the precision figure has a wide margin.
- The field of study is not checked, so an internship for psychology students can look open to me.
- Rules read English wording. An unusual sentence lands in `unclear`, or occasionally in the wrong class.
- Some companies write "visa sponsorship" in every post as a general statement. Such jobs abroad can look reachable.

**Coverage**
- Only companies with a public job-board API, plus two lists. Most Indian employers, all five large IT companies included,
  hire through portals this project does not read.
- Remote internships from small unknown firms are common in Himalayas. The tool does not vet employers.
- Changes to an already stored SmartRecruiters or student-list posting are missed, because its text is not downloaded again.
- A change of country or remote flag alone does not create a new version of a posting.

**News**
- Headlines only. A number that appears only in the article body is missed.
- English-language, large-company and funding news are over-represented. Silence is not evidence that nothing happened.
- The WARN data covers the US only, not every state, and can lag by months.

**Radar**
- Hacker News "Who is hiring?" leans towards US startups and says little about hiring in India. About 250 posts a month
  is small, and the same companies post every month, so the tests look more certain than they are.
- Hiring Lab does not cover India.
- "Share of postings that mention X" follows fashion in job adverts as well as real demand.
- No source shows how many people apply, so nothing here says how hard a job is to get.

**Company labels**
- Open roles are adverts. A company can hire without advertising, and advertise without hiring.
- 28 days is short. A yearly campus season can look like growth.
