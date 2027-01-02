# reports/ : Model Integrity Report (PDF)

Run from the repo root, after the run has been scored:

    pip install -r reports/requirements.txt
    python reports/make_report.py --run runs/<run_id>
    python reports/make_report.py --run verifier/sample_run      (made-up data, to try it out)

The PDF is written to `reports/<run_id>_integrity_report.pdf`.

## What the report shows

Run details and model names, break rate per model/topic/language/mutation, label breakdown,
sample failures with the wrong citation in red, fix and retest results, sources and limitations.

## What each part of make_report.py does

| Part | What it does |
|---|---|
| 1 Settings | Colours, fonts, label meanings and the limitations text. |
| 2 Loading | Reads the run folder. A broken line stops the report, because skipping it would change the numbers. |
| 3 PDF building blocks | Headings, tables, red citations, and the right font for Hindi, Tamil and Malayalam. |
| 4 Report sections | One function per section. |
| 5 Put it together | Builds the pages in order and saves the PDF. |

## Keeping it honest

- No LLM is called. Counts come from `verifier/score.py`, the same code that scores the run.
- Every rate shows its fraction, e.g. 5/11, so small groups are visible.
- Sample runs are marked SAMPLE DATA on every page.
- If `summary.json` does not match `verdicts.jsonl`, or a model is missing answers, page 1 says so.

Fonts: Noto Sans, SIL Open Font License (`fonts/OFL.txt`).
