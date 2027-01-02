"""One-call fixer for the pipeline:

    from fixer.fix import fix_answer
    new_text = fix_answer(question, answer, offence_date, citations)

It returns only text. Run the verifier on that text to decide whether the fix worked.
"""
import logging
from functools import lru_cache
from pathlib import Path

from .engine import FixEngine
from .llm import FixerError, load_env, make_model
from .retrieval import MappingDB, load_commencement
from .verifiers import lawlag_verifier

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("lawlag.fixer")


@lru_cache(maxsize=1)
def _engine() -> FixEngine:
    """Built once, on the first call: reads .env, data/mapping.db and data/savings_rules.json."""
    load_env(ROOT / ".env")
    # The caller runs the verifier again. It also runs in here, so the gate sees how each number is read
    # and a rejected rewrite gets its one retry, exactly as in fixer.run.
    return FixEngine(MappingDB(ROOT / "data" / "mapping.db"), make_model(), lawlag_verifier,
                     load_commencement(ROOT / "data" / "savings_rules.json"))


def fix_answer(question: str, answer: str, offence_date, citations: list) -> str:
    """Rewrite the wrong citations in an answer, using only rows from mapping.db.

    offence_date: 'YYYY-MM-DD', or None if unknown.
    citations: the full "citations" list from this answer's verdicts.jsonl row, right ones included.

    Returns the ORIGINAL answer, unchanged, when nothing should be fixed (no confirmed error,
    the old law may still apply, or no offence date) and when no acceptable fix was found. The
    verifier then still sees the error, so a failed fix can never look like a success.
    The reason is logged. Raises FixerError if the model cannot be reached.
    """
    if not all(isinstance(c, dict) and {"act", "section", "label"} <= c.keys() for c in citations):
        raise ValueError("citations must be the verifier's list: each item needs act, section and label")
    offence_date = str(offence_date) if offence_date else None
    case = {"question": question, "offence_date": offence_date}
    result = _engine().fix(case, {"id": "", "model": "", "answer": answer}, {"citations": citations})
    if result["status"] == "ERROR":
        raise FixerError(result["reason"])
    if result["status"] == "FIXED":
        return result["after_answer"]
    log.warning("answer not changed: %s %s", result["status"], result["reason"] or "")
    return answer
