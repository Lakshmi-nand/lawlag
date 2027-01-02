"""Scores a run by plain counting. No LLM judges anything.

  python -m verifier.score --run runs/<run_id>

This one command re-checks every answer (writes verdicts.jsonl), records each failure in repro/,
then writes summary.json and fingerprint.json.

Break rate         responses with at least one confirmed citation error / responses with citations
Citation coverage  responses with citations / all responses
Unverified rate    responses with at least one UNVERIFIED citation / responses with citations

Confirmed errors: FRANKEN, INVALID, MAPPING_MISMATCH, DELETED, REPEALED.
CONTEXT_DEPENDENT and UNVERIFIED never count as errors. A rate is null when nothing can be divided.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .fingerprint import print_fingerprint, write_fingerprint
from .temporal import SavingsRules, open_rules
from .verify import CONFIRMED_ERRORS, MappingDB, challenge_cases, latest_responses, open_db, read_jsonl, verify_run

GROUPS = ("model", "topic", "language", "mutation")
REPO = Path(__file__).resolve().parent.parent


def rate(part: int, whole: int) -> Optional[float]:
    return round(part / whole, 4) if whole else None


def score(rows: list) -> dict:
    """rows: one list of citation labels per response."""
    cited = [labels for labels in rows if labels]
    broken = sum(any(x in CONFIRMED_ERRORS for x in labels) for labels in cited)
    unverified = sum("UNVERIFIED" in labels for labels in cited)
    return {"responses": len(rows), "cited": len(cited), "broken": broken, "unverified": unverified,
            "break_rate": rate(broken, len(cited)),
            "citation_coverage": rate(len(cited), len(rows)),
            "unverified_rate": rate(unverified, len(cited))}


def summarise(verdicts: list, cases: dict) -> dict:
    """Overall score, the same score per model/topic/language/mutation, and label counts."""
    rows = []
    for v in verdicts:
        case = cases[v["id"]]
        rows.append({"model": v["model"], "labels": [c["label"] for c in v["citations"]],
                     **{g: case.get(g) or "unknown" for g in GROUPS[1:]}})
    out = {"overall": score([r["labels"] for r in rows])}
    for g in GROUPS:
        out[f"by_{g}"] = {value: score([r["labels"] for r in rows if r[g] == value])
                          for value in sorted({r[g] for r in rows})}
    out["citations"] = sum(len(r["labels"]) for r in rows)
    out["label_counts"] = dict(Counter(x for r in rows for x in r["labels"]).most_common())
    return out


def score_run(run_dir, challenge_path=None, db: Optional[MappingDB] = None,
              rules: Optional[SavingsRules] = None) -> Path:
    """Verify the run, then write summary.json and fingerprint.json next to verdicts.jsonl."""
    run_dir = Path(run_dir)
    if challenge_path is None:          # a run may carry its own copy of the questions
        own = run_dir / "challenge_set.jsonl"
        challenge_path = own if own.exists() else REPO / "data" / "challenge_set.jsonl"
    db, rules = db or open_db(), rules or open_rules()
    cases = challenge_cases(challenge_path)
    verdicts = read_jsonl(verify_run(run_dir, challenge_path, db, rules))
    responses = latest_responses(run_dir / "responses.jsonl")
    models = sorted({r["model"] for r in responses})

    sample = [name for name, used in (("mapping database", db.is_sample), ("savings rules", rules.is_sample),
                                      ("answers", any(m.upper().startswith("SAMPLE") for m in models))) if used]
    answered = Counter(r["model"] for r in responses)
    summary = {
        "sample": bool(sample),
        "sample_parts": sample,
        "run_id": run_dir.resolve().name,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset_version": "sha256:" + hashlib.sha256(Path(challenge_path).read_bytes()).hexdigest()[:12],
        "test_cases": len(cases),
        "models": models,
        **summarise(verdicts, cases),
        # Models are only comparable when they answered the same questions.
        "missing_responses": {m: len(cases) - answered[m] for m in models},
        "empty_answers": {m: sum(r["model"] == m and not (r.get("answer") or "").strip() for r in responses)
                          for m in models},
    }
    out = run_dir / "summary.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_fingerprint(run_dir, verdicts, cases, summary["run_id"], summary["sample"])
    return out


def print_summary(s: dict) -> None:
    def show(name, x):
        pct = ["n/a" if x[k] is None else f"{x[k]:.1%}" for k in ("break_rate", "citation_coverage", "unverified_rate")]
        print(f"{name:<30}{x['broken']:>4}/{x['cited']:<5}{pct[0]:>8}{pct[1]:>10}{pct[2]:>12}")

    print(f"{'':<30}{'broken/cited':>10}{'break':>6}{'coverage':>10}{'unverified':>12}")
    show("OVERALL", s["overall"])
    for g in GROUPS:
        for value, x in s[f"by_{g}"].items():
            show(f"{g}: {value}", x)
    for key, text in (("missing_responses", "no response"), ("empty_answers", "an empty answer")):
        for model, n in s[key].items():
            if n:
                print(f"WARNING: {model} has {text} for {n} case(s)", file=sys.stderr)
    if s["sample"]:
        print(f"SAMPLE DATA ({', '.join(s['sample_parts'])}). Do not quote these numbers.")


def main() -> None:
    p = argparse.ArgumentParser(description="Verify and score one run.")
    p.add_argument("--run", required=True, help="run folder holding responses.jsonl")
    p.add_argument("--challenge", help="default: the run folder's own challenge_set.jsonl, else data/")
    p.add_argument("--db", help="path to mapping.db")
    p.add_argument("--rules", help="path to savings_rules.json")
    args = p.parse_args()
    out = score_run(args.run, args.challenge, open_db(args.db), open_rules(args.rules))
    summary = json.loads(out.read_text(encoding="utf-8"))
    print_summary(summary)
    print()
    print_fingerprint(json.loads((out.parent / "fingerprint.json").read_text(encoding="utf-8")))
    print(f"\nWrote {out}\n{summary['overall']['broken']} failure record(s). Replay them: python -m verifier.repro \"{(out.parent / 'repro').as_posix()}\"")


if __name__ == "__main__":
    main()
