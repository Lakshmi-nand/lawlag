"""Repro bundles: one file per failure, holding everything needed to check it again.

  python -m verifier.repro runs/<run_id>/repro/<repro_id>.json     replay one failure
  python -m verifier.repro runs/<run_id>/repro                     replay every failure in the run

A failure is a response with at least one confirmed citation error. Scoring a run writes the bundles.

Replaying runs the extractor and verifier again on the recorded answer and compares the labels.
It does not ask the AI model again: a model may answer differently each time, the check may not.
The question, model name and settings are in the bundle for anyone who wants to ask it again.

Exit code: 0 all reproduced, 1 something differs, 2 a file could not be read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Optional

from .temporal import SavingsRules, open_rules
from .verify import CONFIRMED_ERRORS, MappingDB, open_db, verify_answer

REPO = Path(__file__).resolve().parent.parent
DB_COLUMNS = ("id", "old_act", "old_section", "new_act", "new_section", "status", "source_url", "verified")
NOT_SETTINGS = ("id", "model", "timestamp", "answer", "confidence")   # the rest (temperature...) are settings
COMPARED = ("span", "act", "section", "label", "mapped_to")


# ---------------------------------------------------------------- fingerprints of the inputs
def _sha(value) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def db_version(db: MappingDB) -> str:
    """Hash of the database contents, so rebuilding the same data gives the same version."""
    rows = sorted(_sha([r[k] for k in DB_COLUMNS]) for r in db.rows)
    return "sha256:" + _sha([rows, sorted([*key, title] for key, title in db.titles.items())])[:12]


def rules_version(rules: SavingsRules) -> str:
    return "sha256:" + _sha({act: vars(rule) for act, rule in rules.by_old_act.items()})[:12]


def _content_hash(bundle: dict) -> str:
    """Identifies the question, model, settings and answer. Any edit to them changes it."""
    return _sha([bundle[k] for k in ("case", "model", "settings", "answer")])[:8]


def _safe(text: str) -> str:
    """Model names such as 'org/model:free' are not valid file names on Windows."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-.")[:40]


# ---------------------------------------------------------------- writing
def make_bundle(response: dict, case: dict, result: dict, db: MappingDB, rules: SavingsRules) -> Optional[dict]:
    """The bundle for one checked answer, or None when it has no confirmed error."""
    if not any(c["label"] in CONFIRMED_ERRORS for c in result["citations"]):
        return None
    rows = {r["id"]: {k: r[k] for k in DB_COLUMNS} for r in db.rows}
    sample = db.is_sample or rules.is_sample or response["model"].upper().startswith("SAMPLE")
    bundle = {
        "repro_id": None,
        "sample": sample,
        "case": case,
        "model": response["model"],
        "settings": {k: v for k, v in response.items() if k not in NOT_SETTINGS},
        "timestamp": response.get("timestamp"),
        "confidence": response.get("confidence"),
        "answer": response.get("answer") or "",
        "response_label": result["response_label"],
        "citations": [{**{k: v for k, v in c.items() if k != "db_row_ids"},
                       "confirmed_error": c["label"] in CONFIRMED_ERRORS,
                       "db_rows": [rows[i] for i in c["db_row_ids"]]} for c in result["citations"]],
        "mapping_db": db_version(db),
        "savings_rules": rules_version(rules),
    }
    name = f"{_safe(response['id'])}-{_safe(response['model'])}-{_content_hash(bundle)}"
    bundle["repro_id"] = ("SAMPLE-" if sample else "") + name
    return bundle


def write_bundles(run_dir, bundles: list) -> Path:
    """Write runs/<run_id>/repro/*.json and remove bundles left over from an earlier scoring."""
    folder = Path(run_dir) / "repro"
    folder.mkdir(exist_ok=True)
    keep = {b["repro_id"] for b in bundles}
    for old in folder.glob("*.json"):
        if old.stem not in keep:
            try:
                ours = json.loads(old.read_text(encoding="utf-8")).get("repro_id") == old.stem
            except (ValueError, AttributeError):
                ours = False
            if ours:                    # never delete a file this module did not write
                old.unlink()
    for b in bundles:
        path = folder / f"{b['repro_id']}.json"
        shown = path.resolve()
        shown = shown.relative_to(REPO) if shown.is_relative_to(REPO) else path
        text = json.dumps({**b, "replay": f'python -m verifier.repro "{shown.as_posix()}"'},
                          indent=2, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8", newline="\n")
    return folder


# ---------------------------------------------------------------- replaying
def replay(bundle: dict, db: MappingDB, rules: SavingsRules) -> dict:
    """Check the recorded answer again. 'same' is True when every label came out as recorded."""
    now = verify_answer(bundle["answer"], bundle["case"].get("offence_date"), db, rules=rules)

    def key(citations):
        return [tuple(c[k] for k in COMPARED) for c in citations]

    notes = []
    edited = not bundle["repro_id"].endswith(_content_hash(bundle))
    if edited:
        notes.append("The question, model, settings or answer in this file was edited after it was written.")
    same_db = bundle["mapping_db"] == db_version(db)
    same_rules = bundle["savings_rules"] == rules_version(rules)
    if not same_db:
        notes.append("The mapping database is not the one this failure was recorded with.")
    if not same_rules:
        notes.append("The savings rules are not the ones this failure was recorded with.")
    labels_match = (key(now["citations"]) == key(bundle["citations"])
                    and now["response_label"] == bundle["response_label"])
    if not labels_match and not edited and same_db and same_rules:
        notes.append("Same inputs, so the extractor or verifier code has changed.")
    return {"same": labels_match and not edited, "notes": notes,
            "citations": now["citations"], "response_label": now["response_label"]}


def print_replay(bundle: dict, result: dict) -> None:
    case = bundle["case"]
    print(f"{bundle['repro_id']}{'   [SAMPLE DATA]' if bundle['sample'] else ''}")
    print(f"  Model     {bundle['model']}  {json.dumps(bundle['settings'])}")
    print(f"  Question  {case.get('question', '')}")
    print(f"  Offence   {case.get('offence_date') or 'date not given'}")
    print(f"  Answer    {bundle['answer']}")
    for title, citations in (("Recorded", bundle["citations"]), ("Now", result["citations"])):
        print(f"  {title}")
        for c in citations:
            where = f" -> {c['mapped_to']}" if c["mapped_to"] else ""
            print(f"    {c['label']:<18} {c['span']}{where}")
            print(f"    {'':<18} {c['reason']}")
    for note in result["notes"]:
        print(f"  Note: {note}")
    print(f"  {'REPRODUCED' if result['same'] else 'DIFFERENT'}\n")


def main() -> int:
    p = argparse.ArgumentParser(description="Replay recorded failures.")
    p.add_argument("path", help="one repro .json file, or a repro folder")
    p.add_argument("--db", help="path to mapping.db")
    p.add_argument("--rules", help="path to savings_rules.json")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):      # Hindi, Tamil and Malayalam on a Windows terminal
        sys.stdout.reconfigure(encoding="utf-8")
    path = Path(args.path)
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    if not files:
        print(f"No failures recorded in {path}")
        return 0
    db, rules = open_db(args.db), open_rules(args.rules)
    same = 0
    for file in files:
        try:
            bundle = json.loads(file.read_text(encoding="utf-8"))
            result = replay(bundle, db, rules)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            print(f"Cannot replay {file}: {type(e).__name__}: {e}", file=sys.stderr)
            return 2
        print_replay(bundle, result)
        same += result["same"]
    print(f"{same} of {len(files)} reproduced")
    return 0 if same == len(files) else 1


if __name__ == "__main__":
    sys.exit(main())
