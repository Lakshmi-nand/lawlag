"""Offence-date rules: can the old law still apply to this offence?

The dates and savings sections come from data/savings_rules.json, so a future law change
is a data edit, not a code edit. Until that file exists the bundled SAMPLE is used.

Two different tests are in the Acts themselves:
  offence_date    BNS 358 keeps the IPC for offences committed before the start date.
  pending_matter  BNSS 531 and BSA 170 keep the CrPC and IEA for matters already pending on the
                  start date. An offence date cannot prove that, so the result is "depends".

Either way: offence on or after the start date means the old law cannot apply; offence before
it means the old law may apply, so citing it is never counted as an error.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from .extract import NEW_TO_OLD, OLD_TO_NEW

SAMPLE_RULES = Path(__file__).with_name("sample_savings_rules.json")
REAL_RULES = Path(__file__).resolve().parent.parent / "data" / "savings_rules.json"
TESTS = ("offence_date", "pending_matter")


@dataclass(frozen=True)
class Rule:
    old_act: str
    new_act: str
    start: date               # first day of the new law
    savings_section: str      # "BNS 358"
    applies_by: str           # offence_date | pending_matter


class SavingsRules:
    def __init__(self, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.is_sample = bool(data.get("sample"))
        self.by_old_act = {}
        for r in data["rules"]:
            try:
                rule = Rule(r["old_act"], r["new_act"], date.fromisoformat(r["start_date"]),
                            r["savings_section"], r["applies_by"])
            except KeyError as e:
                raise ValueError(f"{path}: a rule has no {e}") from None
            if OLD_TO_NEW.get(rule.old_act) != rule.new_act or rule.applies_by not in TESTS:
                raise ValueError(f"{path}: bad rule {r}")
            self.by_old_act[rule.old_act] = rule
        if missing := OLD_TO_NEW.keys() - self.by_old_act.keys():
            raise ValueError(f"{path}: no rule for {sorted(missing)}")

    def rule_for(self, act: str) -> Rule:
        return self.by_old_act[NEW_TO_OLD.get(act, act)]

    def old_law_possible(self, act: str, offence: Optional[date]) -> Optional[bool]:
        """True: old law may still apply. False: it cannot. None: no offence date given."""
        return None if offence is None else offence < self.rule_for(act).start

    def reason(self, act: str) -> str:
        """Plain-English reason used when old_law_possible() is True."""
        r = self.rule_for(act)
        day = f"{r.start.day} {r.start:%B %Y}"
        if r.applies_by == "offence_date":
            return f"Offence before {day}: {r.savings_section} keeps the {r.old_act} for it."
        return (f"Offence before {day}: {r.savings_section} keeps the {r.old_act} only for matters "
                f"already pending then, which the offence date alone does not show.")


def open_rules(path=None) -> SavingsRules:
    """Explicit path, then data/savings_rules.json, then the bundled SAMPLE."""
    if path is None and not REAL_RULES.exists():
        print("WARNING: data/savings_rules.json not found, using the SAMPLE savings rules", file=sys.stderr)
        path = SAMPLE_RULES
    return SavingsRules(path or REAL_RULES)
