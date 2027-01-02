# adversary

Question generation, mutations, multilingual versions and the model arena.

| File | Job |
|---|---|
| models.py | Calls the three target models and the separate generator/fixer model |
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
| Generator and fixer | qwen/qwen3.8-27b | Groq | 100 |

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
