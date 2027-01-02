# verifier/ : citation extractor and verifier (tasks 1 and 2)

    pip install pytest
    python -m pytest verifier
    python -m verifier.verify --text "File under Section 420 IPC" --offence-date 2026-12-01
    python -m verifier.verify --run runs/<run_id> --challenge data/challenge_set.jsonl

Run these from the repo root. Only the Python standard library is needed (pytest for tests).

| File | Job |
|---|---|
| extract.py | Finds every cited section and the Act it belongs to |
| verify.py | Labels each citation from the database, writes verdicts.jsonl |
| sample_db.py | Builds the SAMPLE database (12 mappings checked against NCRB's tables) |
| tests/ | Extractor and verifier tests |

`data/mapping.db` is used automatically once it exists. Until then the SAMPLE is used, with a warning.

## Known limits
- CURRENT means the section exists. It does not mean the section fits the facts.
- NCRB tables are a reference. Corresponding sections are not always the same offence.
- "318 IPC" alone is a real old section (concealment of birth), so it is FRANKEN only when written
  318(4) or described as cheating.
- An Act taken from context, or found by the LLM, never produces a confirmed error.
- savings_rules.json is not used yet (task 3); only the 1 July 2024 cutoff is applied.
- Hindi, Tamil and Malayalam patterns are not yet reviewed by a native speaker.
