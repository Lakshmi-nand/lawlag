# adversary

Question generation, mutations, multilingual versions and the model arena.
The challenge questions were drafted with GenAI. See [the dataset page](../data/README_dataset.md).

| File | Job |
|---|---|
| models.py | Calls the three target models and the separate fixer model |
| arena.py | Asks all three targets one question; the API's `/evaluate` uses it |
| run_arena.py | Runs the whole challenge set and saves the answers in `runs/<run_id>/` |
| tests/ | `pip install pytest`, then `python -m pytest adversary` (no keys needed) |

## Set up
Run from the repo root, after `pip install -r requirements.txt` and `cp .env.example .env`. Put your keys in `.env`.

    python -m adversary.models --check    # which keys are set; makes no calls
    python -m adversary.models --smoke    # one short question to each model

## Models
Checked on 1 January 2027. Free limits change often, so check them again before a big run.

| Role | Model | Provider | Free requests per day |
|---|---|---|---|
| Target | gemini-3.1-flash-lite | Google | about 500 |
| Target | openai/gpt-oss-120b | Groq | 100 |
| Target | nvidia/nemotron-3-ultra-550b-a55b:free | OpenRouter | 50, shared by all its free models |
| Fixer | qwen/qwen3.8-27b | Groq | 100 |

Every target gets the same system prompt, temperature (0) and token limit. Each can be swapped in `.env`.
Free plans may keep what you send them, so never send real personal details.

## Using it

    from adversary.models import TARGETS, FIXER, ask, ModelCallError
    reply = ask(TARGETS["gemini"], "My phone was stolen. What law applies?")
    reply.answer                     # the text
    reply.to_record("LL-001", 80)    # one line of responses.jsonl

For a fix, call `ask(FIXER, prompt, system="your own instructions")`.

- **Retries:** timeouts, rate limits and server errors are tried up to 4 times. A bad key or a used-up daily limit
  stops at once. A failed call raises `ModelCallError`, whose `kind` says why.
- **Cache:** the same question with the same settings is answered from `.cache/` and uses no quota.
  Pass `use_cache=False` to ask again.
- **Log:** `.cache/calls.jsonl` records model, temperature, time and result. It never holds keys or questions.

## Running the challenge set

    python -m adversary.run_arena --run-id round2              # start or continue
    python -m adversary.run_arena --run-id round2 --status     # what is left; makes no calls
    python -m adversary.run_arena --run-id try1 --limit 2      # small test: first 2 cases only

`--models gemini gpt_oss` calls only those models for now. `--challenge FILE` uses another question file.

| File in `runs/<run_id>/` | What it holds |
|---|---|
| challenge_set.jsonl | The exact questions used, copied when the run starts |
| run.json | The prompt, settings and models used |
| responses.jsonl | One line per answer: id, model, temperature, timestamp, answer, confidence |
| failed_requests.jsonl | One line per failed request: id, model, time and kind of error |

- **Same test for everyone:** each model gets the same questions, prompt, temperature and token limit.
- **Continuing:** each answer is saved at once. Give the same command again and only missing answers are asked for.
  If the questions or settings changed, the runner refuses and asks for a new run id.
- **Failures:** a used-up daily limit or a bad key stops that model only. So do 3 failed questions in a row.
  A cut-off answer counts as failed, because sections may be missing from it.
- **Confidence:** each model ends with `CONFIDENCE: N` (0 to 100). That line is removed from the answer and N is stored.
  It is self-reported, not calibrated. If a model gives no valid number, we store `null`.
