"""Command line.

    python -m fixer.run --sample               practice run on labelled sample data, no API key
    python -m fixer.run --run-id RUN           real run: writes runs/RUN/fixes.jsonl, fixes_skipped.jsonl
                                               and fix_summary.json
    python -m fixer.run --run-id RUN --case LL-001   one case, printed only (for the demo video)
"""
import argparse
import json
import os
import sys
from pathlib import Path

from .engine import FixEngine, summarise
from .llm import ScriptedModel, families, load_env, make_model
from .retrieval import MappingDB, error_citations, load_commencement
from .verifiers import StandInVerifier, load_verifier

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = Path(__file__).resolve().parent / "sample"
BANNER = "SAMPLE DATA. NOT A RESULT. Do not quote these counts."


def read_jsonl(path) -> list:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def check_separate(fixer: str, tested: set):
    """The fixer must come from a different family than every tested model."""
    for model in sorted(tested):
        if fixer == model or families(fixer) & families(model):
            raise SystemExit(f"FIXER_MODEL '{fixer}' is the same family as tested model '{model}'."
                             " Choose a separate fixer.")


def show(result: dict):
    print(f"\n=== {result['id']} | {result['model']} | {result['status']}"
          f"{' | ' + result['reason'] if result['reason'] else ''}")
    print("BEFORE:", result["before_answer"])
    print("  wrong:", ", ".join(f"{c['act']} {c['section']} ({c['label']})"
                                for c in error_citations(result["before_verdict"])) or "none")
    for i, a in enumerate(result["attempts"], 1):
        print(f"ATTEMPT {i}:", a["answer"])
        print("  check:", a["rejected_because"] or "passed")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run-id")
    p.add_argument("--sample", action="store_true")
    p.add_argument("--case", help="only this case id; prints, does not write")
    args = p.parse_args(argv)
    if args.sample == bool(args.run_id):
        p.error("give either --sample or --run-id")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # Hindi, Tamil and Malayalam on Windows

    if args.sample:
        from .sample.build_sample_db import build
        out = SAMPLE / "out"
        out.mkdir(exist_ok=True)
        db = MappingDB(build(out / "sample_mapping.db"))
        cases = read_jsonl(SAMPLE / "challenge_set.sample.jsonl")
        responses = read_jsonl(SAMPLE / "responses.sample.jsonl")
        verify = StandInVerifier(db)
        by_id = {c["id"]: c for c in cases}
        verdicts = [verify(by_id[r["id"]], r) for r in responses]
        model = ScriptedModel(json.loads((SAMPLE / "scripted_fixes.sample.json").read_text("utf-8")))
        engine = FixEngine(db, model, verify)
    else:
        load_env(ROOT / ".env")
        out = ROOT / "runs" / args.run_id
        db = MappingDB(ROOT / "data" / "mapping.db")
        cases = read_jsonl(ROOT / "data" / "challenge_set.jsonl")
        responses, verdicts = read_jsonl(out / "responses.jsonl"), read_jsonl(out / "verdicts.jsonl")
        sys.path.insert(0, str(ROOT))
        verify, model = load_verifier(os.environ.get("VERIFIER") or "fixer.verifiers:lawlag_verifier"), make_model()
        check_separate(model.model, {r["model"] for r in responses})
        engine = FixEngine(db, model, verify, load_commencement(ROOT / "data" / "savings_rules.json"))

    case_by_id = {c["id"]: c for c in cases}
    verdict_by_key = {(v["id"], v["model"]): v for v in verdicts}
    # If a call was repeated, the last answer counts, as in the verifier.
    responses = [r for r in {(r["id"], r["model"]): r for r in responses}.values()
                 if args.case in (None, r["id"])]
    missing = [r["id"] for r in responses
               if r["id"] not in case_by_id or (r["id"], r["model"]) not in verdict_by_key]
    if missing or not responses:
        raise SystemExit(f"No matching case or verdict for: {sorted(set(missing)) or args.case}")

    if args.sample:
        print(BANNER)
    results = []
    for r in responses:
        results.append(engine.fix(case_by_id[r["id"]], r, verdict_by_key[(r["id"], r["model"])]))
        if args.case or args.sample:
            show(results[-1])
        else:
            print(r["id"], r["model"], results[-1]["status"], results[-1]["reason"] or "")
    if args.case:
        return
    summary = {"sample": args.sample, **({"warning": BANNER} if args.sample else {}),
               "fixer_model": model.model, **summarise(results)}
    # The dashboard counts every row of fixes.jsonl that is not FIXED as a failure, so only real
    # attempts go there. Old-law answers left alone and model outages go to fixes_skipped.jsonl.
    with open(out / "fixes.jsonl", "w", encoding="utf-8") as fixes, \
            open(out / "fixes_skipped.jsonl", "w", encoding="utf-8") as skipped:
        for r in results:
            if r["status"] in ("FIXED", "FIX_FAILED"):
                row = {"fixed_answer": r["after_answer"] or "",
                       "citations": (r["after_verdict"] or {}).get("citations", [])}
                fixes.write(json.dumps({"sample": args.sample, **r, **row}, ensure_ascii=False) + "\n")
            elif r["status"] != "NOT_NEEDED":
                skipped.write(json.dumps({"sample": args.sample, **r}, ensure_ascii=False) + "\n")
    (out / "fix_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), "utf-8")
    print("\n" + json.dumps({k: v for k, v in summary.items() if k != "by_model"}, indent=2))
    print("Saved to", out)


if __name__ == "__main__":
    main()
