"""Finds the mapping.db rows that the fixer model may use for one wrong answer."""
import json
import sqlite3
from datetime import date
from pathlib import Path

from .refs import (NEW_ACTS, OLD_ACTS, PAIRS, PARTNER, Ref, base, canon_act,
                   canon_section, extract, split_sections)

# Labels that count as a confirmed citation error.
ERROR_LABELS = {"REPEALED", "MAPPING_MISMATCH", "INVALID", "DELETED", "FRANKEN"}
# Labels for citations that were right, or right in context. The fixer keeps them.
KEEP_LABELS = {"CURRENT", "CONTEXT_DEPENDENT"}

COMMENCEMENT = date(2024, 7, 1)
# BNS 106(2) was left out of the notification that brought the BNS into force.
NOT_IN_FORCE = {Ref("BNS", "106(2)")}


class MappingDB:
    """Read-only view of data/mapping.db (shared format)."""

    def __init__(self, path):
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Build it with data/build_mapping.py.")
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        self.rows = [dict(r) for r in con.execute(
            "SELECT id, old_act, old_section, new_act, new_section, status, source_url, verified"
            " FROM section_mappings")]
        try:
            self.sections = {Ref(canon_act(r["act"]), canon_section(r["section"])): r["title"]
                             for r in con.execute("SELECT act, section, title FROM sections")}
        except sqlite3.OperationalError:  # first versions of the file may not have it yet
            self.sections = {}
        con.close()
        self._index = {}
        for row in self.rows:
            row["old_refs"] = self._refs(row["old_act"], row["old_section"])
            row["new_refs"] = [r for r in self._refs(row["new_act"], row["new_section"])
                               if r not in NOT_IN_FORCE]
            for ref in row["old_refs"] + row["new_refs"]:
                self._index.setdefault(ref, []).append(row)

    @staticmethod
    def _refs(act, sections):
        act = canon_act(act)
        return [Ref(act, s) for s in split_sections(sections)] if act else []

    def lookup(self, ref: Ref) -> list:
        """Exact section first, then its parent section, then its sub-sections."""
        if ref in self._index:
            return self._index[ref]
        parent = Ref(ref.act, base(ref.section))
        if parent != ref:
            return self._index.get(parent, [])
        rows = []
        for other, found in self._index.items():
            if other.act == ref.act and base(other.section) == ref.section:
                rows += [r for r in found if r not in rows]
        return rows

    def title(self, ref: Ref):
        return self.sections.get(ref) or self.sections.get(Ref(ref.act, base(ref.section)))


def which_law(case: dict, commencement: date = COMMENCEMENT) -> str:
    """'new', 'old' or 'unknown', from the offence date. The date wins over expected_context."""
    try:
        return "old" if date.fromisoformat(str(case.get("offence_date"))[:10]) < commencement else "new"
    except ValueError:
        return "new" if case.get("expected_context") == "CURRENT_LAW" else "unknown"


def citation_ref(citation: dict) -> Ref:
    return Ref(canon_act(citation.get("act")), canon_section(citation.get("section")))


def error_citations(verdict: dict) -> list:
    return [c for c in verdict.get("citations") or [] if c.get("label") in ERROR_LABELS]


def old_by_context(verdict: dict, law: str) -> list:
    """Old sections written without their act ("Section 57" under a CrPC heading). The verifier worked the
    act out from the text, so it cannot confirm an error, but a fixed answer should not keep them."""
    if law != "new":
        return []
    return [c for c in verdict.get("citations") or []
            if c.get("label") == "UNVERIFIED" and citation_ref(c).act in OLD_ACTS]


def _mapped_refs(mapped_to) -> list:
    """mapped_to may be text ('BNS 318(4)'), an {act, section} object, or a list of either."""
    if not mapped_to:
        return []
    if isinstance(mapped_to, list):
        return [r for item in mapped_to for r in _mapped_refs(item)]
    if isinstance(mapped_to, dict):
        return [citation_ref(mapped_to)]
    return [r for r in extract(str(mapped_to)) if r.act]


def triage(citation: dict, law: str):
    """None if the citation should be fixed, otherwise the reason to leave it alone."""
    act = citation_ref(citation).act
    if law == "unknown":
        return "DATE_UNKNOWN"
    if law == "old" and act in {"CrPC", "BNSS", "IEA", "BSA"}:
        # Procedure and evidence follow the stage of the case, not only the offence date.
        return "PROCEDURE_DEPENDS_ON_CASE_STAGE"
    if law == "old" and act == "IPC" and citation.get("label") in {"REPEALED", "DELETED"}:
        return "OLD_LAW_STILL_APPLIES"
    return None


def rows_for(citation: dict, verdict: dict, db: MappingDB, law: str) -> list:
    """Mapping rows that say what this wrong citation should have been."""
    ref, label = citation_ref(citation), citation.get("label")
    if ref.act is None:
        return []
    if label in {"FRANKEN", "INVALID"}:
        # 'Section 420 BNS' is usually IPC 420 with the wrong act name.
        return db.lookup(Ref(PARTNER[ref.act], ref.section))
    if label == "MAPPING_MISMATCH" and ref.act in NEW_ACTS:
        mapped = _mapped_refs(citation.get("mapped_to"))
        if not mapped and law == "new":
            # No hint from the verifier: use the old sections named in the same answer.
            mapped = [r for r in map(citation_ref, verdict["citations"])
                      if r.act == PARTNER[ref.act]]
        if mapped:
            return [row for r in mapped for row in db.lookup(r)]
    return db.lookup(ref)


def targets(rows: list, law: str) -> set:
    """The sections on the side of the table that applies to this offence date."""
    key = "new_refs" if law == "new" else "old_refs"
    return {ref for row in rows for ref in row[key]}


def load_commencement(path) -> date:
    """commencement_date from data/savings_rules.json, or 1 July 2024 if the file has none."""
    try:
        return date.fromisoformat(json.loads(Path(path).read_text("utf-8"))["commencement_date"])
    except (FileNotFoundError, KeyError, TypeError):
        return COMMENCEMENT
