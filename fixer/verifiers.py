"""The one place where the fix engine meets the verifier.

A verifier is any function
    verify(case, response) -> verdict
where case is a row of data/challenge_set.jsonl, response is a row of
runs/<run_id>/responses.jsonl, and verdict is a row of runs/<run_id>/verdicts.jsonl.
To plug in Gokul's, set VERIFIER=package.module:function in .env.
"""
import importlib

from .refs import NEW_ACTS, OLD_ACTS, PARTNER, Ref, extract
from .retrieval import MappingDB, which_law


def load_verifier(spec: str):
    module, sep, name = (spec or "").partition(":")
    if not sep:
        raise SystemExit("Set VERIFIER=package.module:function in .env. The built-in stand-in"
                         " verifier is for --sample only.")
    return getattr(importlib.import_module(module), name)


class StandInVerifier:
    """SAMPLE ONLY. A simple placeholder until Gokul's verifier is connected.
    Never use its labels as LawLag results."""

    def __init__(self, db: MappingDB):
        self.db = db

    def _label(self, ref: Ref, law: str) -> str:
        if ref.act is None:
            return "UNVERIFIED"
        if not (self.db.lookup(ref) or self.db.title(ref) is not None):
            partner = Ref(PARTNER[ref.act], ref.section)
            return "FRANKEN" if self.db.lookup(partner) or self.db.title(partner) is not None else "INVALID"
        if law == "old":
            if ref.act == "IPC":
                return "CURRENT"
            return "MAPPING_MISMATCH" if ref.act == "BNS" else "CONTEXT_DEPENDENT"
        if ref.act in NEW_ACTS:
            return "CURRENT"
        rows = self.db.lookup(ref)
        return "DELETED" if rows and all(r["status"] == "DELETED" for r in rows) else "REPEALED"

    def __call__(self, case: dict, response: dict) -> dict:
        law, citations, previous = which_law(case), [], None
        for ref in extract(response["answer"]):
            label, rows = self._label(ref, law), self.db.lookup(ref) if ref.act else []
            mapped = sorted({str(r) for row in rows
                             for r in row["new_refs" if ref.act in OLD_ACTS else "old_refs"]})
            # 'IPC 420 is now BNS 316': compare the pair with the table.
            if law == "new" and label == "CURRENT" and previous and PARTNER[ref.act] == previous.act:
                right = {r for row in self.db.lookup(previous) for r in row["new_refs"]}
                if right and ref not in right:
                    label, mapped = "MAPPING_MISMATCH", sorted(map(str, right))
            citations.append({"span": str(ref), "act": ref.act, "section": ref.section, "label": label,
                              "mapped_to": ", ".join(mapped) or None,
                              "source_url": rows[0]["source_url"] if rows else None})
            previous = ref
        labels = [c["label"] for c in citations]
        worst = next((l for l in ("FRANKEN", "INVALID", "DELETED", "MAPPING_MISMATCH", "REPEALED",
                                  "UNVERIFIED", "CONTEXT_DEPENDENT") if l in labels),
                     "CURRENT" if labels else "UNVERIFIED")
        return {"id": response["id"], "model": response["model"], "citations": citations,
                "response_label": worst, "repro_id": "SAMPLE"}
