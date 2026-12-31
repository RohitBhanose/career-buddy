# Sources

Times are UTC. Every request identifies itself as `career-buddy/0.1 (personal student job tracker; low volume)`.

## First check, 2026-12-26 21:31 to 21:33 UTC

| Source | Request | Status | Note |
|---|---|---|---|
| Greenhouse | `boards/stripe/jobs` | 200 | |
| Lever | `postings/meesho` | 200 | `mistral` returned 404: wrong slug, not an outage |
| Ashby | `job-board/notion` | 200 | |
| SmartRecruiters | `companies/freshworks/postings` | 200 | |
| Recruitee | `hostinger.recruitee.com/api/offers/` | 404 | that company has no board there |
| Workable | `widget/accounts/huggingface` | 200 | |
| Student list | `INTERN_INTL.md`, `NEW_GRAD_INTL.md` | 200 | no licence file, private use only |
| Adzuna | `jobs/in/search/1` without a key | 400 | reachable, but no key was provided, so it is skipped |
| GDELT DOC API | `artlist` query | 429 | rate limited from the very first call; see the failure log |
| US WARN dataset | Hugging Face API | 200 | CC BY 4.0, last updated 2026-08-03 |
| Hacker News (Algolia) | `author_whoishiring` | 200 | |
| Indeed Hiring Lab | postings by sector, US | 200 | CC BY 4.0 |
| Indeed Hiring Lab | AI tracker | 200 | CC BY 4.0 |
| Free Press Journal | headcount article | 200 | |
| Business Today | headcount article | 200 | |

## Failure log

| Time (UTC) | Source | Status | Note |
|---|---|---|---|
| 2026-12-26 21:31 | GDELT | 429 | first call |
| 2026-12-26 21:32 | GDELT | 429 | after waiting 10 seconds |
| 2026-12-26 21:37 | GDELT | 429 | after waiting four more minutes |
| 2026-12-26 22:00 | www.workable.com (5 company names) | 429 | while searching for boards; stopped |
| 2026-12-26 22:09 | www.workable.com | 429 | one retry, then left alone |
| 2026-12-26 21:42 | insights.techmahindra.com fact sheet | 403 | guessed address; the press release was used instead |
| 2026-12-26 21:46 | infosys.com transcripts (4 addresses) | 404 | guessed addresses; the correct ones returned 200 |
| 2026-12-26 21:48 | tcs.com transcript | 404 | wrong file name; the correct one returned 200 |
| 2026-12-26 21:49 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 21:58 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 21:59 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:10 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:11 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:13 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:25 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:28 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:32 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:33 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:35 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:46 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:49 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:50 | GDELT | 429 | backfill search, with waits of up to 10 minutes |
| 2026-12-26 22:56 | GDELT | 429 | backfill search |
| 2026-12-26 22:58 | GDELT | 429 | backfill search, twice |
| 2026-12-26 23:03 | GDELT | 429 | first `buddy daily`: 2 of 2 searches refused |
| 2026-12-26 23:08 | GDELT | 429 | second `buddy daily`: 2 of 3 searches refused |
| 2026-12-26 23:32 | GDELT | 429 | third `buddy daily`: 4 of 6 searches refused |
| 2026-12-27 00:03 | GDELT | 429 | fourth `buddy daily`: 3 of 5 searches refused |
| 2026-12-26 22:46 | himalayas.app job pages (10 links of the digest) | 403 | the website refuses automated visitors; not worked around. All 10 were confirmed open through the official API at 22:50 |
| 2026-12-26 22:53 | pentictonherald.ca article | 429 | one of 175 event links; the other 174 answered 200 |
| 2026-12-26, time not noted | tcs.com and infosys.com newsrooms, allwork.space | 403 | not used |
| 2026-12-26, time not noted | guessed newsroom feeds of Accenture, Infosys, Wipro, TCS, Tech Mahindra | 404 | no public feed found; company statements were added by hand with links |

**GDELT, in short:** 27 searches worked and at least 31 were refused with 429 between 21:31 on 26 December and
00:07 UTC on 27 December. Full coverage is only 12 to
26 December 2026, not the 12 months the plan asked for. News feeds and hand-checked company statements fill part of the gap.
The daily run asks for the last three days only and gives up after two refusals.

## Sources in use

| Source | Address | Terms and limits |
|---|---|---|
| Greenhouse, Lever, Ashby, SmartRecruiters, Workable | see `companies.yaml` in `config/fields/*/` | Public posting APIs. Lever at most one request a second, Workable one every six seconds |
| Employers' own job feeds (`jobfeed`) | `https://<careers site>/sitemal.xml` | No key. A feed for Google's job search on sites that run on SAP SuccessFactors. robots.txt is read before each visit |
| Internship programmes | `config/internships.yaml` | Kept by hand from each organisation's own page, with the date of reading. Nothing is fetched by the app |
| Himalayas | `https://himalayas.app/jobs/api/search` | Documented API without a key. Credit, unchanged link, no passing on. Private |
| Student list | `speedyapply/2027-AI-College-Jobs`: `INTERN_INTL.md`, `NEW_GRAD_INTL.md` | No licence file. Private |
| Adzuna | `https://api.adzuna.com/v1/api/jobs/in/search/{page}` | Skipped: no key was provided. At most 25 calls a day. Private |
| GDELT DOC API | `https://api.gdeltproject.org/api/v2/doc/doc` | At least 6 seconds between calls |
| News and company feeds | `news.yaml` in `config/fields/*/` | Public RSS or Atom; robots.txt is checked before each fetch; headline and link only |
| US layoff notices | `CanaryWhistle/us-warn-layoffs` on Hugging Face | CC BY 4.0. US only, some states missing. The data ended on 3 July 2026 when read |
| Hacker News | `https://hn.algolia.com/api/v1/` | Monthly counts only are stored |
| Indeed Hiring Lab | `hiring-lab/job_postings_tracker`, `hiring-lab/ai-tracker` | CC BY 4.0. India is not included |
| Headcount | `data/curated/headcount.yaml` | Company fact sheets first, named news reports second, one link per number |

**Pharmacy, checked on 31 December 2026.** About 550 names were tried on the public Greenhouse, Lever, Ashby and SmartRecruiters APIs. 23
boards belong to a pharma employer and are used; 13 of them had a posting in India. Then about 130 addresses of careers sites were tried
for a job feed. Nine are used: Sun Pharma, Cipla, Lupin, Biocon, Novo Nordisk, Apotex, Indegene, Lambda and Indoco, with 602 open posts in
India, of which 145 at Biocon were empty forms. careers.haleon.com refuses programs in its robots.txt and careers.syngeneintl.com turned the
request down, so both are left alone. While searching, about 35 requests went to an RSS address under `/services/` before I had read that
these sites' robots.txt closes that folder. It is not used. Other employers are followed in the news only. Fierce Pharma, Fierce Biotech and Endpoints refuse unknown clients and are not used.

**More companies, checked on 31 December 2026.** About 890 addresses of careers sites (computing and pharmacy) were tried for a job feed, and 767
more names on the public Greenhouse, Lever, Ashby and SmartRecruiters APIs. 150 boards answered and 72 had a posting in India. 34 are used. The
rest had few or no tech posts there, and about a dozen were dead or held only test posts. Sites whose robots.txt closes the feed are left
alone, among them Ericsson, Infineon, Micron, Qualcomm, NVIDIA and Autodesk. HCLTech is left out for its size (decision 91).

Not used: LinkedIn, Naukri, Internshala, Indeed and Glassdoor (their terms), PharmaTutor, PharmaBharat, Biotecnika and Workday sites (their terms, read
on 31 December 2026), the Science Academies' and the Indian Pharmacopoeia Commission's pages (they refused the request), Recruitee (needs a company token from February 2027),
The Register (its robots.txt refuses unknown clients).

## AI services

Read on 31 December 2026. Each address refused a made-up key as expected. **No real key was tried.**

| Service | Address | Documentation |
|---|---|---|
| Google Gemini | `generativelanguage.googleapis.com/v1beta/openai` | [OpenAI format](https://ai.google.dev/gemini-api/docs/openai), [prices](https://ai.google.dev/gemini-api/docs/pricing), [terms](https://ai.google.dev/gemini-api/terms) |
| OpenAI | `api.openai.com/v1` | [Models](https://developers.openai.com/api/docs/models), [fixed answers](https://developers.openai.com/api/docs/guides/structured-outputs) |
| Groq | `api.groq.com/openai/v1` | [OpenAI format](https://console.groq.com/docs/openai), [fixed answers](https://console.groq.com/docs/structured-outputs) |
| OpenRouter | `openrouter.ai/api/v1` | [Overview](https://openrouter.ai/docs/api/reference/overview), [fixed answers](https://openrouter.ai/docs/guides/features/structured-outputs) |
| Mistral | `api.mistral.ai/v1` | [API](https://docs.mistral.ai/api) |
| DeepSeek | `api.deepseek.com` | [Start](https://api-docs.deepseek.com/), [JSON answers](https://api-docs.deepseek.com/guides/json_mode) |
| Ollama, on this computer | `localhost:11434/v1` | [OpenAI format](https://docs.ollama.com/api/openai-compatibility) |
