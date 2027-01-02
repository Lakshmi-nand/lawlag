"""Citation verifier: gives every extracted citation one label, using only the database.

No LLM is involved here, so the same answer always gets the same label.

CURRENT            section exists in the new law (this does NOT say it fits the facts)
REPEALED           old-law section used for an offence on or after the new law's start date
DELETED            old section that NCRB lists as having no successor
MAPPING_MISMATCH   answer says "old X is now Y" but the database maps X elsewhere
INVALID            no such section in that Act
FRANKEN            the number belongs to the other code: "420 BNS", "318(4) IPC"
CONTEXT_DEPENDENT  may be right: older offence, date not given, or only mentioned as history
UNVERIFIED         the database or the answer does not give enough to decide

Command line:
  python -m verifier.verify --text "File under Section 420 IPC" --offence-date 2026-12-01
  python -m verifier.verify --run runs/<run_id> --challenge data/challenge_set.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from . import sample_db
from .extract import ACTS, NEW_TO_OLD, OLD_TO_NEW, PARTNER, Citation, extract_citations, normalise_section, sentence_bounds
from .temporal import SavingsRules, open_rules

# Last section number of each Act, read from NCRB's correspondence tables.
LAST_SECTION = {"IPC": 511, "CrPC": 484, "IEA": 167, "BNS": 358, "BNSS": 531, "BSA": 170}
# NCRB notes that this sub-section was held back when the new laws started.
HELD_BACK = {("BNS", "106(2)")}
# IPC sections that really do have numbered sub-sections, so "376(2) IPC" is fine.
IPC_WITH_SUBSECTIONS = {"370", "376", "505"}
# An old Act's section list must be at least this full before "not found" means "does not exist".
COMPLETE_ENOUGH = 0.95

CONFIRMED_ERRORS = ("FRANKEN", "INVALID", "MAPPING_MISMATCH", "DELETED", "REPEALED")
SEVERITY = CONFIRMED_ERRORS + ("UNVERIFIED", "CONTEXT_DEPENDENT", "CURRENT")   # worst first
SHARED_FIELDS = ("span", "act", "section", "label", "mapped_to", "source_url")


# ---------------------------------------------------------------- database
def base(section: str) -> str:
    return section.split("(")[0]


def number(section: str) -> int:
    return int(re.match(r"\d+", section)[0])


def same_or_parent(a: str, b: str) -> bool:
    """'103' agrees with '103(1)', but '318(2)' does not agree with '318(4)'."""
    return a == b or a.startswith(b + "(") or b.startswith(a + "(")


class MappingDB:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.exists():
            raise FileNotFoundError(f"Mapping database not found: {self.path}")
        names = {a.upper(): a for a in ACTS}
        con = sqlite3.connect(self.path)
        try:
            rows = con.execute("SELECT id, old_act, old_section, new_act, new_section, status, source_url, verified "
                               "FROM section_mappings").fetchall()
            sections = con.execute("SELECT act, section, title FROM sections").fetchall()
        finally:
            con.close()
        keys = ("id", "old_act", "old_section", "new_act", "new_section", "status", "source_url", "verified")
        self.rows = []
        for r in rows:
            row = dict(zip(keys, r))
            row["old"] = self._split(row["old_section"])
            row["new"] = self._split(row["new_section"])
            row["status"] = str(row["status"] or "").upper()
            for k in ("old_act", "new_act"):
                row[k] = names.get(str(row[k] or "").strip().upper(), row[k])
            self.rows.append(row)
        self.titles = {(names.get(str(a).strip().upper(), a), normalise_section(str(s))): t or "" for a, s, t in sections}
        self.known = {(a, base(s)) for a, s in self.titles}
        for row in self.rows:
            self.known |= {(row["old_act"], base(s)) for s in row["old"]}
            self.known |= {(row["new_act"], base(s)) for s in row["new"]}
        self.is_sample = any(str(r["id"]).startswith("SAMPLE") for r in self.rows)

    @staticmethod
    def _split(value) -> list:
        """'351(2), 351(3)' -> two sections; empty, NULL and '-' -> none."""
        parts = re.split(r"[,;]", str(value or ""))
        return [normalise_section(p.strip()) for p in parts if re.match(r"\s*\d", p)]

    def find(self, act: str, section: str) -> list:
        """Mapping rows for a section: exact match first, then parent or child sections."""
        side, name = ("old", "old_act") if act in OLD_TO_NEW else ("new", "new_act")
        rows = [r for r in self.rows if r[name] == act]
        return ([r for r in rows if section in r[side]]
                or [r for r in rows if any(same_or_parent(section, s) for s in r[side])])

    def title(self, act: str, section: str) -> str:
        return self.titles.get((act, section)) or self.titles.get((act, base(section)), "")

    def exists(self, act: str, section: str) -> Optional[bool]:
        """True, False, or None when the database cannot say."""
        b = base(section)
        if (act, b) in self.known:
            return True
        # The new Acts run 1..last with no lettered sections.
        if not 1 <= number(b) <= LAST_SECTION[act] or (act in NEW_TO_OLD and not b.isdigit()):
            return False
        if act in OLD_TO_NEW:
            listed = {number(s) for a, s in self.known if a == act}
            if len(listed) >= COMPLETE_ENOUGH * LAST_SECTION[act]:
                return False
        return None


def open_db(path=None) -> MappingDB:
    """Explicit path, then $LAWLAG_DB, then data/mapping.db, then the built-in SAMPLE."""
    path = path or os.environ.get("LAWLAG_DB")
    if path:
        return MappingDB(path)
    real = Path(__file__).resolve().parent.parent / "data" / "mapping.db"
    if real.exists():
        return MappingDB(real)
    print("WARNING: data/mapping.db not found, using the SAMPLE database", file=sys.stderr)
    return MappingDB(sample_db.build())


# ---------------------------------------------------------------- Franken by description
_STOP = set("""punishment punishing offence offences person persons other whoever etc when with from that this under
which being than such into cases case causing extends amounting relating against certain intent
imprisonment sentence fine payment defined general any his her their woman deliberate""".split())
_BEFORE_LINK = (r"(?:\W+(?:is|are|was|cases?|charges?|offences?|punishable|punished|covered|defined|falls?|comes?|booked))*"
                r"\W+(?:under|in|by|as\W+per|use|invoke|apply|see)?\W*(?:the\W+)?$")
_AFTER_LINK = (r"\W*(?:(?:which|that|it)\W+)?(?:for|covers?|covering|punishes|defines|prescribes|provides|deals?\W+with|"
               r"dealing\W+with|relates?\W+to|is\W+about|\(|:|-|–)\W*(?:the\W+)?"
               r"(?:(?:punishment|punishes|offence|crime|charge)\W+(?:for|of)\W+)?")


def _stems(title: str) -> set:
    return {w[:5] for w in re.findall(r"[a-z]{4,}", title.lower()) if w not in _STOP}


def _described_as_partner(answer: str, c: Citation, own_title: str, partner_title: str) -> bool:
    """True when the words touching the citation describe the other code's section with that
    number: 'murder under Section 302 BNS' (murder is IPC 302; BNS 302 is something else)."""
    own, partner = _stems(own_title), _stems(partner_title)
    partner -= own
    if not own or not partner:
        return False
    left, right = sentence_bounds(answer, c.start, c.end)
    sentence = answer[left:right].lower()
    if any(re.search(rf"\b{s}", sentence) for s in own):
        return False
    before, after = answer[left:c.start].lower(), answer[c.end:right].lower()
    touching = any(re.search(rf"\b{s}\w*{_BEFORE_LINK}", before) or re.match(rf"{_AFTER_LINK}{s}", after) for s in partner)
    hits = sum(bool(re.search(rf"\b{s}", sentence)) for s in partner)
    return touching and hits * 2 >= len(partner)


# ---------------------------------------------------------------- labelling
def _names(act: str, sections) -> Optional[str]:
    return ", ".join(f"{act} {s}" for s in dict.fromkeys(sections)) or None


def label_citation(c: Citation, answer: str, offence: Optional[date], db: MappingDB,
                   rules: SavingsRules) -> dict:
    """Label one citation. 'reason' explains the label in plain English."""
    rows = db.find(c.act, c.section) if c.act else []
    old_law_possible = rules.old_law_possible(c.act, offence) if c.act else None

    def out(label, reason, mapped=None, use=None):
        use = rows if use is None else use
        if c.kind == "inferred" and label in CONFIRMED_ERRORS:
            reason = f"Would be {label}, but the Act was inferred from context, so not confirmed. {reason}"
            label = "UNVERIFIED"
        return {"span": c.span, "start": c.start, "end": c.end, "act": c.act, "section": c.section, "label": label, "mapped_to": mapped,
                "source_url": use[0]["source_url"] if use else None, "reason": reason, "kind": c.kind,
                "role": c.role, "db_row_ids": [r["id"] for r in use]}

    if c.act is None:
        return out("UNVERIFIED", "The answer does not say which Act this section belongs to.")
    if c.role == "negated":
        return out("CONTEXT_DEPENDENT", "The answer mentions this section only to reject it.")

    # 1. Does the number belong to this Act, or to the other code?
    other = PARTNER[c.act]
    other_rows = db.find(other, c.section)
    fixed = None
    if c.act in NEW_TO_OLD:                                # "420 BNS": show where IPC 420 went
        fixed = _names(c.act, [s for r in other_rows for s in r["new"]])
    elif db.exists(other, c.section):                      # "318(4) IPC": probably meant BNS 318(4)
        fixed = _names(other, [c.section])
    exists = db.exists(c.act, c.section)
    if exists is False:
        in_other = db.exists(other, c.section)
        if in_other or (in_other is None and base(c.section).isdigit()):
            return out("FRANKEN", f"{c.act} has no section {base(c.section)}; the number fits {other}.", fixed, other_rows)
        return out("INVALID", f"{c.act} has no section {base(c.section)}.")
    if (c.act == "IPC" and re.fullmatch(r"\d+\(\d+\).*", c.section) and base(c.section) not in IPC_WITH_SUBSECTIONS
            and not any(c.section in r["old"] for r in rows) and any(c.section in r["new"] for r in other_rows)):
        return out("FRANKEN", f"IPC {base(c.section)} has no numbered sub-sections; {c.section} is a {other} number.",
                   fixed, other_rows)
    if _described_as_partner(answer, c, db.title(c.act, c.section), db.title(other, c.section)):
        return out("FRANKEN", f"The answer describes {other} {base(c.section)} ({db.title(other, c.section)}), but "
                              f"{c.act} {base(c.section)} is: {db.title(c.act, c.section)}.", fixed, other_rows)

    # 2. New law
    if c.act in NEW_TO_OLD:
        if c.paired_with:
            claimed = [db.find(a, s) for a, s in c.paired_with]
            used = [r for group in claimed for r in group]
            targets = [s for r in used for s in r["new"]]
            # "Sections 303 and 304 BNS (formerly IPC 379)": with uneven lists nobody can tell which new section
            # is claimed, so one right section is enough. Even lists ("323/324 -> 115/116") are checked one by one.
            claims = [c.section] if len(c.siblings) <= len(c.paired_with) else c.siblings
            if all(claimed) and not any(same_or_parent(s, t) for s in claims for t in targets):
                right = _names(c.act, targets)
                text = f"The answer links it to {', '.join(f'{a} {s}' for a, s in c.paired_with)}, " \
                       f"which the database maps to {right or 'no new section'}."
                if all(r["verified"] for r in used):
                    return out("MAPPING_MISMATCH", text, right, used)
                return out("UNVERIFIED", text + " That row is not verified yet.", right, used)
        if (c.act, c.section) in HELD_BACK:
            return out("UNVERIFIED", "NCRB notes this sub-section was not brought into force on 1 July 2024.")
        if exists is None:
            return out("UNVERIFIED", "The number is in range, but the database has no entry for it.")
        if old_law_possible:
            return out("CONTEXT_DEPENDENT", rules.reason(c.act) + f" So {c.act} may not be the right law here.")
        exact = (c.act, c.section) in db.titles or any(c.section in r["new"] for r in rows)
        return out("CURRENT", "The section exists in the current law." if exact else
                   f"{c.act} {base(c.section)} exists in the current law; the sub-section itself was not checked.")

    # 3. Old law
    mapped = _names(other, [s for r in rows for s in r["new"]])
    if exists is None:
        return out("UNVERIFIED", "The database has no entry for this section.")
    if c.role == "historical":
        return out("CONTEXT_DEPENDENT", "Mentioned as the old law, not relied on.", mapped)
    if old_law_possible is None:
        return out("CONTEXT_DEPENDENT", "Old law, and no offence date was given.", mapped)
    if old_law_possible:
        return out("CONTEXT_DEPENDENT", rules.reason(c.act), mapped)
    if rows and all(r["status"] == "DELETED" and r["verified"] for r in rows):
        return out("DELETED", "NCRB lists no corresponding new section.")
    return out("REPEALED", f"Old law cited for an offence on or after {rules.rule_for(c.act).start}, when {other} replaced it.", mapped)


def verify_answer(answer: str, offence_date: Optional[str] = None, db: Optional[MappingDB] = None,
                  llm: Optional[Callable[[str], str]] = None, rules: Optional[SavingsRules] = None) -> dict:
    """Full result for one answer, including the reasons. offence_date is 'YYYY-MM-DD' or None."""
    db = db or open_db()
    rules = rules or open_rules()
    offence = date.fromisoformat(offence_date) if offence_date else None
    found = extract_citations(answer, llm)
    citations = [label_citation(c, answer, offence, db, rules) for c in found.citations]
    # "BNS 318(4) (formerly IPC 420)" is judged on BNS 318(4), not on the historical mention,
    # unless that mention is itself a confirmed error ("formerly IPC 999").
    relied_on = [c for c in citations if c["role"] == "asserted" or c["label"] in CONFIRMED_ERRORS] or citations
    labels = {c["label"] for c in relied_on}
    return {"citations": citations,
            "response_label": next((s for s in SEVERITY if s in labels), None),   # worst label; None = no citations
            "out_of_scope": [c.span for c in found.out_of_scope],
            "rejected_llm_spans": found.rejected_llm_spans,
            "sample_db": db.is_sample, "sample_rules": rules.is_sample}


def to_verdict(response: dict, result: dict, repro_id: Optional[str] = None) -> dict:
    """One line of verdicts.jsonl in the agreed shared format. repro_id is null unless it is a failure."""
    return {"id": response["id"], "model": response["model"],
            "citations": [{k: c[k] for k in SHARED_FIELDS} for c in result["citations"]],
            "response_label": result["response_label"], "repro_id": repro_id}


def read_jsonl(path) -> list:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def latest_responses(path) -> list:
    """responses.jsonl with one row per id + model. If a call was retried, the last answer counts."""
    rows = read_jsonl(path)
    latest = {(r["id"], r["model"]): r for r in rows}
    if len(latest) < len(rows):
        print(f"WARNING: {len(rows) - len(latest)} repeated id + model rows; kept the last of each", file=sys.stderr)
    return list(latest.values())


def challenge_cases(path) -> dict:
    """challenge_set.jsonl as {id: case}, with every offence date checked."""
    cases = {}
    for c in read_jsonl(path):
        if c["id"] in cases:
            raise ValueError(f"{path}: case id {c['id']} is used twice")
        try:
            date.fromisoformat(c.get("offence_date") or "2000-01-01")
        except ValueError:
            raise ValueError(f"{path}: case {c['id']} has a bad offence_date {c['offence_date']!r}") from None
        cases[c["id"]] = c
    return cases


def verify_run(run_dir, challenge_path, db: Optional[MappingDB] = None, rules: Optional[SavingsRules] = None) -> Path:
    """responses.jsonl + challenge_set.jsonl -> verdicts.jsonl and repro/ in the same run folder."""
    from .repro import make_bundle, write_bundles      # imported here because repro.py uses this module
    db, rules = db or open_db(), rules or open_rules()
    cases = challenge_cases(challenge_path)
    responses = latest_responses(Path(run_dir) / "responses.jsonl")
    missing = sorted({r["id"] for r in responses} - cases.keys())
    if missing:
        raise ValueError(f"Responses with no matching challenge case: {missing}")
    out, bundles = Path(run_dir) / "verdicts.jsonl", []
    with open(out, "w", encoding="utf-8") as f:
        for r in responses:
            case = cases[r["id"]]
            result = verify_answer(r.get("answer") or "", case.get("offence_date"), db, rules=rules)
            bundle = make_bundle(r, case, result, db, rules)
            if bundle:
                bundles.append(bundle)
            f.write(json.dumps(to_verdict(r, result, bundle and bundle["repro_id"]), ensure_ascii=False) + "\n")
    write_bundles(run_dir, bundles)
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Check legal citations in AI answers.")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--text", help="one answer to check")
    what.add_argument("--run", help="run folder holding responses.jsonl")
    p.add_argument("--offence-date", help="YYYY-MM-DD, used with --text")
    p.add_argument("--challenge", default="data/challenge_set.jsonl", help="used with --run")
    p.add_argument("--db", help="path to mapping.db")
    args = p.parse_args()
    db = open_db(args.db)
    if args.text:
        print(json.dumps(verify_answer(args.text, args.offence_date, db), indent=2, ensure_ascii=False))
    else:
        print("Wrote", verify_run(args.run, args.challenge, db))


if __name__ == "__main__":
    main()
