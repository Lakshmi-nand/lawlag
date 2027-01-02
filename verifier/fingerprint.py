"""Failure Fingerprint: test cases where two or more models made the same wrong citation.

  python -m verifier.fingerprint --run runs/<run_id>      (after verifier.score)

"Same wrong citation" means the same Act, the same section, the same error label and the same
correct section, in answers to the same question. Only confirmed errors are compared. It shows
that models fail alike. It does not show why.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from .verify import CONFIRMED_ERRORS

CASE_FIELDS = ("topic", "language", "mutation", "offence_date", "question")


def find_shared(verdicts: list, cases: dict) -> dict:
    answered, groups = defaultdict(set), defaultdict(dict)
    for v in verdicts:
        answered[v["id"]].add(v["model"])
        for c in v["citations"]:
            if c["label"] in CONFIRMED_ERRORS:
                key = (v["id"], c["act"], c["section"], c["label"], c["mapped_to"])
                # one entry per model, even when an answer repeats the same wrong citation
                groups[key].setdefault(v["model"], {"model": v["model"], "span": c["span"], "repro_id": v["repro_id"]})

    shared = []
    for (case_id, act, section, label, mapped), found in groups.items():
        if len(found) >= 2:
            shared.append({"id": case_id, **{k: cases[case_id].get(k) for k in CASE_FIELDS},
                           "act": act, "section": section, "label": label, "mapped_to": mapped,
                           "model_count": len(found), "models_answered": len(answered[case_id]),
                           "models": sorted(found.values(), key=lambda m: m["model"])})
    shared.sort(key=lambda s: (-s["model_count"], s["id"], s["act"], s["section"], s["label"], s["mapped_to"] or ""))

    # The same mistakes again, grouped over the whole run: which wrong citation is shared most often?
    repeated = defaultdict(list)
    for s in shared:
        repeated[(s["act"], s["section"], s["label"], s["mapped_to"])].append(s)
    by_citation = [{"act": a, "section": n, "label": label, "mapped_to": mapped,
                    "cases": [s["id"] for s in group],
                    "models": sorted({m["model"] for s in group for m in s["models"]})}
                   for (a, n, label, mapped), group in repeated.items()]
    by_citation.sort(key=lambda x: (-len(x["cases"]), -len(x["models"]), x["act"], x["section"]))

    return {"cases_compared": sum(len(m) >= 2 for m in answered.values()),   # answered by 2+ models
            "cases_with_shared_error": len({s["id"] for s in shared}),
            "shared_errors": shared, "by_citation": by_citation}


def write_fingerprint(run_dir, verdicts: list, cases: dict, run_id: str, sample: bool) -> Path:
    out = Path(run_dir) / "fingerprint.json"
    data = {"sample": sample, "run_id": run_id, **find_shared(verdicts, cases)}
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return out


def print_fingerprint(f: dict) -> None:
    print(f"Same wrong citation from 2+ models: {f['cases_with_shared_error']} of {f['cases_compared']} compared cases")
    for s in f["shared_errors"]:
        right = f" (database: {s['mapped_to']})" if s["mapped_to"] else ""
        print(f"  {s['id']}  {s['act']} {s['section']}  {s['label']}{right}  {s['model_count']} of "
              f"{s['models_answered']} models: {', '.join(m['model'] for m in s['models'])}")
    if f["sample"]:
        print("SAMPLE DATA. Do not quote these numbers.")


def main() -> None:
    p = argparse.ArgumentParser(description="Show wrong citations that several models share.")
    p.add_argument("--run", required=True, help="run folder that verifier.score has already scored")
    path = Path(p.parse_args().run) / "fingerprint.json"
    if not path.exists():
        sys.exit(f"{path} not found. Run first: python -m verifier.score --run {path.parent.as_posix()}")
    print_fingerprint(json.loads(path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
