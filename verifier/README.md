# verifier/ : citation extractor, verifier, offence-date rules and scoring

    pip install pytest
    python -m pytest verifier
    python -m verifier.verify --text "File under Section 420 IPC" --offence-date 2026-12-01
    python -m verifier.score --run runs/<run_id>
    python -m verifier.score --run verifier/sample_run      (made-up answers, to try it out)

Run these from the repo root. Only the Python standard library is needed (pytest for tests).

| File | Job |
|---|---|
| extract.py | Finds every cited section and the Act it belongs to |
| verify.py | Labels each citation from the database, writes verdicts.jsonl |
| temporal.py | Decides from the offence date whether the old law can still apply |
| score.py | Checks a whole run, writes verdicts.jsonl and summary.json |
| sample_savings_rules.json | SAMPLE dates and savings sections, with sources |
| sample_db.py | Builds the SAMPLE database (12 mappings checked against NCRB's tables) |
| sample_run/ | SAMPLE questions and answers. Never quote its numbers |
| tests/ | Tests for all of the above |

`data/mapping.db` and `data/savings_rules.json` are used automatically once they exist. Until then the
SAMPLE versions are used, with a warning, and summary.json says `"sample": true`.

## Offence-date rules
| Offence date | Old-law citation | New-law citation |
|---|---|---|
| Before 1 July 2024 | CONTEXT_DEPENDENT | CONTEXT_DEPENDENT |
| On or after 1 July 2024 | REPEALED or DELETED | CURRENT |
| Not given | CONTEXT_DEPENDENT | CURRENT |

A section that does not exist is INVALID or FRANKEN whatever the date. BNS 358 saves the IPC by the date of
the offence. BNSS 531 and BSA 170 save the CrPC and IEA only for matters already pending on 1 July 2024.

## Scoring
- Break rate = responses with at least one confirmed error / responses with citations.
- Citation coverage = responses with citations / all responses.
- Unverified rate = responses with at least one UNVERIFIED citation / responses with citations.
- Confirmed errors: FRANKEN, INVALID, MAPPING_MISMATCH, DELETED, REPEALED. No LLM judges the score.
- summary.json also counts missing and empty answers per model, so uneven runs are visible.

## Known limits
- CURRENT means the section exists. It does not mean the section fits the facts.
- NCRB tables are a reference. Corresponding sections are not always the same offence.
- "318 IPC" alone is a real old section (concealment of birth), so it is FRANKEN only when written
  318(4) or described as cheating.
- An Act taken from context, or found by the LLM, never produces a confirmed error.
- An offence date cannot show whether a CrPC or IEA matter was already pending, so those stay CONTEXT_DEPENDENT.
- One date per question: an offence that continued across 1 July 2024 is not modelled.
- "Responses with citations" means citations of the six Acts. An answer citing only the IT Act counts as uncited.
- Hindi, Tamil and Malayalam patterns are not yet reviewed by a native speaker.
