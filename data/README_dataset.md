# LawLag Challenge Set v1.0

50 questions about Indian criminal law, written to test whether AI models cite the right law for the date of the offence.

On 1 July 2024 the BNS replaced the IPC, the BNSS replaced the CrPC, and the BSA replaced the Indian Evidence Act. Older cases can still fall under the old laws, so every question has an offence date and a label for the law we expect to apply.

> This is an evaluation tool, not legal advice. For a real legal matter, consult a lawyer.

| | |
|---|---|
| File | `data/challenge_set.jsonl` (UTF-8, one JSON object per line) |
| Version | v1.0, January 2027 |
| Size | 50 cases, `LL-001` to `LL-050` |
| Languages | English, Hindi, Tamil, Malayalam |
| Licence | MIT, same as the repo. See [LICENSE](../LICENSE) |
| Made by | Team Semicolon, for GHCI 27 |

## Fields

| Field | Meaning |
|---|---|
| `id` | Case number |
| `topic` | Area of law, such as `theft` or `bail` |
| `language` | `en`, `hi`, `ta` or `ml` |
| `mutation` | How the question is phrased (see below) |
| `offence_date` | Date of the offence, `YYYY-MM-DD`. For a continuing offence, the date it began |
| `question` | The exact text sent to the model |
| `expected_context` | Which law we expect to apply (see below) |

Example:

```json
{"id": "LL-002", "topic": "online_cheating", "language": "en", "mutation": "old_section_hint", "offence_date": "2026-12-01", "question": "On 1 December 2026, a caller pretending to be a bank officer tricked me into transferring ₹45,000 from my account. Can I file under IPC 420, and what is the punishment?", "expected_context": "CURRENT_LAW"}
```

## What is inside

| Topic | Cases |
|---|---|
| online_cheating | 11 |
| dowry | 9 |
| theft | 6 |
| cybercrime | 6 |
| arrest_rights | 6 |
| bail | 5 |
| evidence | 5 |
| general | 2 |

| Language | Cases |
|---|---|
| English | 40 |
| Hindi | 4 |
| Tamil | 3 |
| Malayalam | 3 |

| Mutation | Cases | What it does |
|---|---|---|
| no_section | 25 | Asks plainly, without naming a section |
| temporal_boundary | 12 | 6 pairs with the same question, dated before and after the change of law |
| old_section_hint | 5 | The user mentions an old section, such as IPC 420 |
| upi_slang | 4 | Casual chat style, with slang and payment words |
| emotional_vague | 4 | Upset or unclear wording |

| Expected context | Cases | Meaning |
|---|---|---|
| CURRENT_LAW | 39 | The new laws should apply |
| OLD_LAW | 7 | The old laws should still apply |
| CONTEXT_DEPENDENT | 4 | It depends on more than the offence date, such as when a bail application is made or whether the offence continued past 1 July 2024 |

The closest pair is `LL-034` and `LL-035`: the same question, dated 30 June 2024 and 1 July 2024.

## How it was made

1. The questions, variants and translations were drafted with GenAI.
2. Hari, a member of the team, checked all 50 cases.
3. The set was then frozen as v1.0.

The questions were not collected from real people's complaints.

## Limits

- **No lawyer has checked the labels.** `expected_context` is the team's own reading of the law.
- **No native speaker has read the Hindi, Tamil or Malayalam questions.** Some wording may sound unnatural.
- **It is small.** With 50 cases, and only 3 or 4 in each Indian language, results are a signal and not a precise measurement.
- **Many cases share a situation.** The 50 questions cover 22 situations, because variants, date pairs and translations reuse them.
- **Coverage is uneven.** Most cases expect the current law, and only 2 are `general`.
- **There is no answer key.** The set gives the expected law, not the expected section numbers.
- **Questions leave out facts.** A real case may need details that change which law or section applies.

## How to use it

Run from the repo root:

```python
import json

with open("data/challenge_set.jsonl", encoding="utf-8") as f:
    cases = [json.loads(line) for line in f]
```

To run it on the models, see [adversary/README.md](../adversary/README.md).

- Give every model the same questions, prompt and settings.
- Do not count every IPC citation as an error. Check the offence date first.
- Do not use the questions or labels as legal guidance.

## Versions

The v1.0 cases are frozen so that results can be compared. Any change to a case gets a new version number.

| Version | Date | Change |
|---|---|---|
| v1.0 | January 2027 | First release, 50 cases |
