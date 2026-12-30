# Contributing

Thank you for helping students find work.

## Never put these in an issue or pull request

- Your resume, contact details, applications, API keys or `config/profile.yaml`.
- Files from `data/` or `reports/`. Some sources do not allow passing their data on. Link to a job post instead of copying it.

## Report a wrong result

Open an issue with the link to the post, what the app said and what is right. Say your degree and year only if they matter.

## Check pharmacy jobs

The pharmacy rules need a person who knows the field. Open the **Jobs** page, read a post, and report every job with the wrong role or the wrong
answer to "can I apply?". 120 checked posts end the experimental stage.

## Add a field of study

Copy `config/fields/pharmacy/` to a new folder and change its files. `field.yaml` names the studies, roles and search words. Add a job board
only after a live answer showed postings that clearly belong to the company, and a study link only after you opened it. Set
`experimental: true`. `tests/test_fields.py` checks that the files agree.

## Change the code

```
uv sync
uv run pytest
uv run ruff check
```

Tests never use the network and use made-up data only. The rules below hold for every change:

- **Honest:** no invented data in the app. With too little data it says "Not enough data yet". Every layoff, headcount and trend claim
  has a source and a date. Never weaken a test or threshold to make it pass.
- **Polite:** official APIs, open datasets and public feeds only, through `career_buddy.http.PoliteClient`. No scraping of LinkedIn,
  Naukri, Internshala, Indeed or Glassdoor, no fake browser identity and no way around robot checks.
- **Safe:** job posts and news are untrusted text. Escape them before showing them, and never give a model that reads them any tools.
- **Private:** personal files are read and written only through `me/vault.py`. Keys are read with `config.secret` and never printed.
- **In the user's hands:** nothing is sent to an employer without the user's approval of that exact application.

Ask in an issue before adding a library or a new job source. Contributions are shared under the project's licence, the AGPL.
