# api/ : LawLag as a web service

    pip install -r requirements.txt
    uvicorn api.main:app

Run it from the repo root, then open http://127.0.0.1:8000/docs. Every endpoint there has a "Try it out" button
with an example filled in. The /docs page loads its styling from the internet, so stay online for a demo.

| Endpoint | Send | Get back |
|---|---|---|
| POST /verify | answer, offence_date (optional) | A label, reason and source for every citation |
| POST /evaluate | question, offence_date (optional) | Every model's answer, each one checked |
| POST /fix | question, answer, offence_date (optional) | The rewritten answer, checked again: FIXED, FIX_FAILED or NOT_NEEDED |
| GET /health | | Which parts are ready, and whether SAMPLE data is in use |

| File | Job |
|---|---|
| main.py | The endpoints |
| engines.py | Connects to the model arena and the fix engine |
| schemas.py | Checks what comes in, describes what goes out |
| tests/ | `pip install pytest httpx2`, then `python -m pytest api` |

The API holds no legal logic. Labels come from `verifier/`, so the API and a scored run always agree.

## Connecting the other two engines
Until these files exist, /evaluate and /fix answer 503 and say what is missing. They never make up an answer.
Add the file, restart the API, and the endpoint works.

`adversary/arena.py`

    def ask_models(question: str) -> list[dict]:
        # one dict per model: {"model", "temperature", "timestamp", "answer", "confidence"}
        # if one model fails: {"model": "...", "error": "..."}

`fixer/fix.py`

    def fix_answer(question: str, answer: str, offence_date: str | None, citations: list[dict]) -> str:
        # citations: what /verify returned for the answer. Return only the rewritten text.

## When a fix counts as FIXED
The verifier checks the rewritten answer from scratch. It is FIX_FAILED if it still has a confirmed error, if a
citation it relies on is UNVERIFIED, or if it no longer relies on any section. It is also FIX_FAILED if an old
section kept its number and only changed Act (CrPC 57 to BNSS 57), unless the database has that pairing. NOT_NEEDED means the original
answer had no confirmed error, so the fix engine was not called.

## Security
- Model keys are read from `.env` on the server. They are never accepted from or sent to the caller.
- An engine's own error text goes to the server log only, because it can contain a key.
- Questions are limited to 4,000 characters and answers to 20,000. Unknown fields and bad dates are refused.
- The API saves nothing it is sent. /evaluate sends the question to the model providers.

## Known limits
- There is no login or rate limit. Keep it on your own computer, or anyone could spend your model credit
  through /evaluate and /fix.
- `data/mapping.db` and `data/savings_rules.json` are read once at start. Restart after changing them.
- /verify uses patterns only. The LLM fallback for answers with no section number is not connected.
- FIXED means the citations passed. It does not mean the legal advice is right.
