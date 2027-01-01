# LawLag

**Break the Answer. Verify the Law.**

LawLag is a red-teaming tool that tests whether AI models cite India's current criminal laws correctly.

On 1 July 2024, India replaced the IPC with the BNS, the CrPC with the BNSS, and the Indian Evidence Act with the BSA. AI models may still reproduce outdated sections. LawLag generates realistic legal questions, runs them against several models, and checks every cited section against official correspondence tables.

> LawLag is an evaluation tool. It does not give legal advice. For a real legal matter, consult a lawyer.

## How it works

1. **Adversary**: GenAI writes legal questions, tricky mutations and Indian-language versions.
2. **Arena**: the questions run against three AI model families.
3. **Verifier**: every cited section is extracted and checked against the mapping database.
4. **Temporal logic**: the offence date decides which law can apply.
5. **Score**: break rate per model, topic and language, with reproducible failure records.
6. **Fix and retest**: wrong answers are rewritten using only database sections, then checked again.

## Folders

| Folder | Contents |
|---|---|
| `data/` | Challenge set and mapping database |
| `adversary/` | Question generation, mutations and model arena |
| `verifier/` | Citation extractor, verifier and scoring |
| `fixer/` | Fix and retest engine |
| `api/` | FastAPI service |
| `dashboard/` | LawLag Arena dashboard (Streamlit) |
| `reports/` | Model Integrity Report (PDF) |
| `docs/` | Architecture diagram, demo script and deck |
| `runs/` | Output of each evaluation run |

## Setup

```
git clone https://github.com/Lakshmi-nand/lawlag.git
cd lawlag
pip install -r requirements.txt
cp .env.example .env
```

Put your API keys in `.env`. Never commit that file.

## Scoring

Break rate = responses with at least one confirmed citation error / responses containing citations. Citation coverage and unverified rate are reported alongside it. No LLM judges the score.

## Results

To be added from our own runs.

## Limitations

- Not every IPC citation is wrong. Older cases can still fall under the old laws.
- A corresponding section is not always the same offence. The correspondence tables are a reference.

## Team Semicolon

Gokul, Hari, Lakshmi Nandana, Lakshmi Nandakumar

## Licence

MIT. See [LICENSE](LICENSE).
