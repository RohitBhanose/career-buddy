# Decisions made while building

I was asleep during the build, so each choice below was made without me. Newest last.

| # | Decision | Why |
|---|---|---|
| 1 | Python 3.12 through `uv`, pinned in `uv.lock` | `uv` was installed; 3.12 is the oldest version the spec allows, so it runs in most places |
| 2 | `data/jobs/<date>.parquet` stores each version of a posting once, on the day it was fetched | Rewriting every open job daily to update `last_seen` would add megabytes to git each day |
| 3 | `first_seen`, `last_seen`, `closed_at` and `repost_count` are derived from `job_snapshots` when the database is rebuilt | The snapshots are the real history; deriving the rest means it can never disagree with them |
| 4 | "Two successful fetches in a row" means two successful daily snapshots, and a same-day rerun does not count twice | A second run minutes later is not independent evidence that a job closed |
| 5 | Snapshots use the UTC date; report file names use the India date | The spec stores in UTC and shows Asia/Kolkata. At the 01:17 UTC daily run both dates are the same |
| 6 | Files of past dates for snapshots and predictions cannot be rewritten; the storage code refuses | The spec says never overwrite history or edit a past prediction |
| 7 | Prediction outcomes are stored in their own table and joined on rebuild | Lets a prediction be resolved without touching the original row |
| 8 | Extra tables beyond the spec: `articles`, `market_series`, `prediction_outcomes`, `digest_log`, `application_log`, `job_duplicates` | Needed for news evidence, Hiring Lab series, frozen predictions, never repeating a job as new, the tracker, and duplicates |
| 9 | Blank profile fields use the suggested defaults and are listed in `defaults_to_confirm` | Section 1 of the spec |
| 10 | Commits carry no AI co-author line | My global settings ask for that |
| 11 | Two postings with the same title on one company's own board are never merged as duplicates | They are normally two real openings; only copies from a different source are merged |
| 12 | A board that suddenly shows zero jobs after more than ten counts as a failed fetch that day; the next daily run must also see zero before it is believed | Step 2 of the spec, applied per calendar day |
| 13 | The optional AI layer uses the official `anthropic` package as an optional extra (`uv sync --extra ai`), gets no tools, and its answer is used only if it quotes a sentence that really is in the posting | The spec wants no AI by default; the quote check makes a wrong or manipulated answer easy to reject. It was never switched on, so it is tested only with fakes |
| 14 | `buddy daily` exits with an error code if any step failed completely, after finishing all steps | The GitHub workflow still commits what worked and then shows the failure |
| 15 | GitHub actions are pinned to full commit hashes, with the version in a comment | A tag can be moved to different code, a hash cannot |
| 16 | Headcount is curated by hand in `data/curated/headcount.yaml` with a quote and source per number; the company id for Tech Mahindra is `techmahindra` | Company fact sheets are PDFs in five different layouts; a parser would break silently |
| 17 | When a headcount row does not state the net change, it stays empty and a second row (news) supplies it | Keeps each number tied to the page that really says it |
| 18 | "About", "over" or "so far" fresher counts are stored only when the source gives them for the quarter, and the wording is kept in the note | Infosys "18,000 so far" and Wipro "about 1,000 so far" are not quarterly numbers |
| 19 | Student-list rows are given a description only when their apply link is a Greenhouse, Lever, Ashby or SmartRecruiters posting, read from the official API; other links are left without one and are usually `unclear` | Scraping career pages is not allowed by the spec, and guessing would be dishonest |
| 20 | Adzuna calls are counted in `runs` under `adzuna_calls`, written before each request | Two runs on one day must share the 25-call allowance, even after a crash |
| 21 | The 30-mention minimum for a trend counts both compared periods together | A minimum on the larger period would depend on the change itself and distort the correction for many tests |
| 22 | Company labels need at least 4 successful fetches in each 7-day window, so the first label can appear after 32 days, not 28 | Otherwise a gap in our own fetching could be read as a fall in hiring |
| 23 | Trends on our own job boards use new postings and leave out each company's first-day stock, so they need 51 days | The first day contains months of old postings and would look like a burst of hiring |
| 24 | The backtest must beat the better of two baselines (0.5, and the usual rate) and be right more than half the time before the radar may claim to predict | A rule that is steadily wrong can still get a good Brier score |
| 25 | The bare words "AI" and "software" are not counted as skills; a company's own name counts as a skill only in a skill context | Every posting mentions them, so they carry no information |
| 26 | Hacker News comments are cached locally and never committed; only monthly counts are stored | They are other people's words |
| 27 | Hiring Lab data is kept as one point per week and downloaded at most every six days | It is published weekly and a full download is about 60 MB |
| 28 | Duplicate matching compares full links without tracking parameters | Some career sites put the job number in the query string |
| 29 | Added a source the spec did not name: the official Himalayas remote-jobs API (documented, no key, terms allow personal use) | After trying about 600 company names, the job boards held only 2 tech internships a student in India could reach. Himalayas has dozens open to India. Its rows are private, keep its link and carry a credit |
| 30 | The watchlist has 102 companies instead of 50; 79 have a live board | The extra ones came from the search for Indian internships and cost little to follow |
| 31 | Recruitee is not used; Workable is | Recruitee's public endpoint needs a company-issued token from 10 February 2027. Workable documents its public endpoint |
| 32 | Very large employers on SmartRecruiters (Bosch, Nagarro, NielsenIQ, Experian, Western Digital, Arista) are fetched for India only | Their full lists are thousands of postings I could not apply to |
| 33 | Known SmartRecruiters and student-list postings are not downloaded again, so later edits to their text are missed | It needs one request per posting; politeness was worth more than catching rare edits |
| 34 | A posting with no recognised skill scores 0 of 40 for skills and ranks below every posting whose skills could be read | Otherwise an empty post would beat a real match |
| 35 | Copies of one opening for several cities are shown as one entry, and a job counts as already seen if the same company and title was shown in the last 60 days | Reposts would otherwise come back as "new" |
| 36 | At most two of the three weekly picks may come from one company | Spreads the effort |
| 37 | The eligibility labels were made by AI readers working from a written guide (`docs/LABELLING.md`), blind to the classifier; held-out postings were read twice and disagreements ruled on by a third reading | I was asleep, so nobody else could label. `MORNING.md` lists twenty for me to check |
| 38 | Six of the first 60 held-out postings had been seen by the agent that wrote the rules, so they were swapped for unseen ones of the same type before anything was scored | A held-out set the rule writer has seen is not held out |
| 39 | An internship that does not say who can apply is `unclear`, even when it looks open to anyone | A false "you can apply" is worse than a "check this" |
| 40 | The daily top 10 shows at most two openings per company while others are left | One training company filled four of the ten places |
| 41 | Technical programme managers count as not technical | They are project management roles, and the labelling guide says so |
| 42 | A day's list of open jobs holds everything seen open that day, so a second run adds to it and never removes | A posting seen only in the first run would otherwise be in no list and could never be marked closed |
| 43 | A run that passes midnight UTC saves its results under the new day | The old day is frozen, and losing the results would be worse than dating them a few minutes late |
| 44 | When a server asks for a wait of more than two minutes, the request is given up instead of retried early | Asking again sooner would ignore the server; the next daily run tries again |
| 45 | Headlines about ending, cancelling or rejecting layoffs or freezes are not events | They name the event but report the opposite |
| 46 | The dashboard's own look is one static stylesheet (`dashboard/style.css`), loaded with `st.html`; pages still write only escaped Markdown, into containers whose keys the stylesheet selects | Streamlit's own options cannot lay out a list row. Text from posts never meets HTML, and a test checks that the stylesheet is the only HTML on a page. The selectors depend on Streamlit's page structure, so look at the pages after upgrading it |
| 47 | Yellow marks only what can be applied for today, and each posting shows its skills as full, half or empty circles with their names | The two questions that decide whether to open a post are answered in the list, without relying on colour |
