# Demo video script (about 4 minutes)

Rules for the recording:
- Show only the real run (`round2`), never the sample data.
- Fill every [NUMBER] from the final Integrity Report. Say the fraction, for example "12 out of 40".
- Say "in our run". Do not say that one model is better in general.

## 1. Hook: a real failure (0:00 to 0:25) - Lakshmi Nandakumar
**Show:** dashboard, Failure inspector, case LL-002, model openai/gpt-oss-120b.

"We asked an AI model about a bank fraud on 1 December 2026. It answered: Indian Penal Code, Section 420.
It said it was 94 percent sure. But the IPC was replaced on 1 July 2024. For this date, the corresponding
section is 318(4) of the Bharatiya Nyaya Sanhita. We are Team Semicolon, and this is LawLag."

## 2. Problem (0:25 to 0:50) - Lakshmi Nandakumar
**Show:** slide 2.

"India replaced three criminal laws: the IPC, the CrPC and the Evidence Act. Section numbers changed.
AI may still reproduce the old ones. An old section is not always wrong, because older offences can still
fall under the old law. So we need a check that understands dates."

## 3. Adversary and arena (0:50 to 1:25) - Hari
**Show:** `data/challenge_set.jsonl`, then `runs/round2/responses.jsonl`.

"Our challenge set has 50 questions, drafted with GenAI. Some hint at an old section, some use payment slang,
some are upset or vague, and ten are in Hindi, Tamil or Malayalam. We ask three model families the same
questions, with the same settings, and save every answer."

## 4. Verifier (1:25 to 2:00) - Gokul
**Show:** the API page at /docs, POST /verify, with "File under Section 420 IPC" and the date 2026-12-01.

"The verifier takes out every cited section and looks it up in our database, built from NCRB correspondence
tables. Each citation gets a label, a reason and a source. No AI judges the score. If our data is not
enough, we say UNVERIFIED."

## 5. Dashboard and report (2:00 to 2:40) - Lakshmi Nandakumar
**Show:** Overview tab, the charts, one failure with its source link, then page 1 of the PDF report.

"In our run, [NUMBER] out of [NUMBER] answers had at least one confirmed citation error. We can filter by
model, topic and language, and open any failure to see the question, the answer, the wrong citation and the
official source. The same results go into a PDF Integrity Report."

## 6. One day changes the law (2:40 to 3:10) - Lakshmi Nandakumar
**Show:** Temporal probe tab, cases LL-034 and LL-035.

"Here is the same stalking question, one day apart: 30 June 2024 and 1 July 2024. For the first date, an IPC
section may be right. For the second, it is a confirmed error. LawLag scores the two dates differently."

## 7. Fix and retest (3:10 to 3:45) - Lakshmi Nandana
**Show:** Fix & retest tab, one FIXED example and one FIX_FAILED example if there is one.

"A separate model rewrites the wrong answer using only sections from our database. Then the same verifier
checks it again. [NUMBER] out of [NUMBER] passed. If a rewrite does not pass, we mark it FIX_FAILED and do
not hide it."

## 8. Close (3:45 to 4:05) - Lakshmi Nandakumar
**Show:** slide 12.

"When the law changes again, we can swap the rule pack and keep the same engine. LawLag is an evaluation
tool, not legal advice. Break the answer. Verify the law."

## Before recording
- [ ] The dashboard shows `round2`, with fixes, and no yellow SAMPLE DATA box
- [ ] Every [NUMBER] matches the final report
- [ ] Open the dashboard five minutes early, so it is awake
- [ ] No API key, .env file or private tab is on screen
- [ ] Record a 10-second test and listen to the audio
- [ ] Export as MP4, 3 to 5 minutes, under 100 MB
