# LawLag Arena dashboard

```
pip install -r dashboard/requirements.txt
streamlit run dashboard/app.py
```

With no real run in `runs/`, it opens `dashboard/sample_run/`, which is **fake data**.
Put a real run in `runs/<run_id>/` and it becomes the default. To show a run on the
deployed dashboard, its files must be committed, so check that `.gitignore` allows them.

## What each part of app.py does

| Part | What it does |
|---|---|
| 1 Settings | Lists which verifier labels count as errors. |
| 2 Loading | Joins verdicts, answers and questions on `id` + `model`. Bad lines are skipped and reported. |
| 3 Scoring | Counts labels. No LLM is involved. |
| 4 Display helpers | Highlights citations. Model text is HTML-escaped, so an answer cannot inject code. |
| 5 Views | One function per tab. |
| 6 Page | Run picker, filters, sample warning, and a check that `summary.json` matches the verdicts. |

## Scoring rules

- Errors: REPEALED, DELETED, MAPPING_MISMATCH, INVALID, FRANKEN.
- Not errors: CURRENT, CONTEXT_DEPENDENT, UNVERIFIED.
- Break rate = responses with at least one error / responses with citations.
- Coverage = responses with citations / all responses.
- Unverified rate = responses with at least one UNVERIFIED citation / responses with citations.
- Confidence gap = average self-reported confidence - share of cited answers with no error.

## Proposed formats (not in the shared spec, to be agreed by the team)

**summary.json**: see `sample_run/summary.json`. The dashboard reads `run_id`, `created_at`,
`dataset_version`, `sample`, and `overall.responses / cited / broken`.

**fixes.jsonl**: `{"id","model","status":"FIXED"|"FIX_FAILED","fixed_answer","citations":[same as verdicts]}`

**Temporal pairs**: two cases with the same topic, language and mutation, one with an
offence date in June 2024 and one in August 2024.

**Values the sample assumes**: `expected_context` is `OLD_LAW` for offences before 1 July 2024,
`response_label` is the most serious citation label (UNVERIFIED if nothing is cited),
and `confidence` is 0-1 (0-100 also works).
