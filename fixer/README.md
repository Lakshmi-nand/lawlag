# Fix and retest engine

Takes an AI answer with a confirmed wrong citation, rewrites it using only rows from `data/mapping.db`, and checks it again. If the rewrite does not pass, it is marked `FIX_FAILED` and the original answer stays counted as broken.

LawLag is an evaluation tool. It does not give legal advice.

## Run it

Run from the repo root.

```
pip install -r fixer/requirements.txt
python -m fixer.run --sample                       # practice run, no API key
python -m pytest fixer                             # tests
python -m fixer.run --run-id RUN                   # real run
python -m fixer.run --run-id RUN --case LL-001     # one case, printed only, for the demo
```

`--sample` uses made-up cases, scripted "model" text and a stand-in verifier. Its counts are **not results** and its output says so.

A real run uses the team's fixer model from `adversary/models.py` (it needs `GROQ_API_KEY` in the root `.env`) and Gokul's verifier. Copy the `VERIFIER` line from `fixer/.env.example` into `.env`. The same file shows how to switch to another provider.

It reads the challenge set, `mapping.db`, `savings_rules.json`, and the run's `responses.jsonl` and `verdicts.jsonl`, and changes none of them. It writes to the same run folder:

- `fixes.jsonl`: only `FIXED` and `FIX_FAILED` rows. The dashboard reads `fixed_answer` and `citations`, the re-check of the rewritten answer.
- `fixes_skipped.jsonl`: answers left alone because the old law may apply, and model outages (`ERROR`).
- `fix_summary.json`: before and after counts.

If some rows are `ERROR`, for example because the daily free limit ran out, run the same command again later. Replies already received are remembered and cost nothing.

## How one answer is fixed

1. **Triage.** Only confirmed errors are touched: `REPEALED`, `MAPPING_MISMATCH`, `INVALID`, `DELETED`, `FRANKEN`. An IPC citation for an offence before 1 July 2024 is left alone. So is procedure or evidence law for an old offence, because that depends on the stage of the case.
   Once an answer has a confirmed error, its other old sections are replaced too, even those written without an act name ("Section 57" under a CrPC heading). Mentions of the old number for reference, such as "formerly IPC 420", stay, unless the same section is also a confirmed error elsewhere in the answer. Old sections of an old-law case stay.
2. **Retrieve.** The matching rows are read from `mapping.db`. With no row, the result is `FIX_FAILED` and the model is never asked to guess.
3. **Rewrite.** The fixer model gets the answer, the rows and a list of allowed sections, at low temperature.
4. **Gate.** Plain code, not AI, rejects the rewrite if it cites anything outside the supplied rows, gives a new section without an act, or simply deletes the wrong citation. Sections already in the original answer may stay, such as IT Act 66D, but never one the verifier flagged. Keeping an old number and changing only its act (CrPC 57 to BNSS 57) is rejected as `ACT_SWAPPED`, unless the database has that pairing. So is an old number left without an act (`OLD_NUMBER_LEFT`) and "CrPC Section 47 BNSS" (`MIXED_ACTS`).
5. **Retest.** The same verifier checks the new answer. One retry is allowed, with the reason for the rejection.

| Status | Meaning |
|---|---|
| `FIXED` | Passed the gate and the verifier |
| `FIX_FAILED` | No database row, or both attempts were rejected |
| `LEFT_UNCHANGED` | The old law may be right, or the date is unknown |
| `NOT_NEEDED` | No confirmed error |
| `ERROR` | The fixer model was unreachable. Not counted as a failed fix; run again |

## Call it from the pipeline

```python
from fixer.fix import fix_answer
new_text = fix_answer(question, answer, offence_date, citations)
```

`citations` is the full list from the answer's `verdicts.jsonl` row, including the correct ones. The function returns only text, so run the verifier on it afterwards. If there is nothing to fix, no offence date, or no acceptable fix, it returns the original answer unchanged. A failed fix therefore still fails the verifier. If the model is unreachable it raises `FixerError`, so an outage is never counted as a failed fix.

This function cannot see which models you tested, so the same-family check runs only in `fixer.run`. If you change the fixer model, check that yourself.

## Files

| File | What it does |
|---|---|
| `refs.py` | Writes acts and sections one way, and reads citations from text in English and Indian languages |
| `retrieval.py` | Reads `mapping.db`, applies the offence date, picks the rows |
| `fix.py` | `fix_answer(...)`, the one-call version for the pipeline |
| `engine.py` | The prompt, the gate, the retry, the before and after counts |
| `llm.py` | Calls the team's fixer model, or another provider set in `.env` |
| `verifiers.py` | `lawlag_verifier` calls Gokul's verifier. Also holds the sample stand-in |
| `run.py` | Command line |

Gokul's `/fix` endpoint can call `FixEngine(db, model, verify).fix(case, response, verdict)`.

## Questions judges may ask

**How do you stop the fixer from hallucinating?** We cannot stop a model from making things up, so we do not trust it. Code compares every citation it writes with the database rows it was given, and anything else fails.

**Is an AI marking its own work?** No. The gate and the verifier are code, and the fixer must be from a different model family than the three tested models.

**Could it look better by deleting citations?** No. If the database has a replacement, the rewrite must cite it. Where a section has no replacement in the new law, a fixed answer may cite nothing, so we show the counts as well as the rate.

**Why not replace every IPC section?** Offences before 1 July 2024 can still fall under the IPC (BNS section 358).

**What does `FIXED` not prove?** It proves the citations match our database and pass the verifier. It does not prove the legal reasoning is right, or that the matching section is the same offence. NCRB tables are a reference, and a lawyer should review.

**Are the database rows checked?** `fixed_using_unchecked_rows` counts fixes that used a row nobody has checked by hand yet. Report it with the results.
