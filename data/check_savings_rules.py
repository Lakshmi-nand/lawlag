"""Reads savings_rules.json and answers: which act applies?

Gokul can import applicable_act() and not_in_force(), or copy the logic.
Run `python data/check_savings_rules.py` to test the rules.
"""
import json
from datetime import date
from pathlib import Path

RULES = json.loads(Path(__file__).with_name("savings_rules.json").read_text(encoding="utf-8"))
START = date.fromisoformat(RULES["commencement_date"])


def applicable_act(act, offence_date=None, proceeding_pending=None):
    """Return (act that applies, rule id, reason). The act is None when the facts are not enough."""
    rule = next((r for r in RULES["rules"] if act in (r["old_act"], r["new_act"])), None)
    if rule is None:
        raise ValueError(f"No savings rule for act {act!r}")
    facts = {"proceeding_pending": proceeding_pending, "offence_date": None}
    if offence_date:
        early = date.fromisoformat(offence_date) < START
        facts["offence_date"] = "before_commencement" if early else "on_or_after_commencement"
    for case in rule["cases"]:  # first match wins
        if all(facts[key] == value for key, value in case["when"].items()):
            result = {"OLD": rule["old_act"], "NEW": rule["new_act"], "DEPENDS": None}[case["result"]]
            return result, rule["id"], case["why"]


def not_in_force(act, section):
    """Return the exception entry if this section is enacted but not in force, else None."""
    wanted = section.replace(" ", "")
    return next((e for e in RULES["not_in_force"] if e["act"] == act and e["section"] == wanted), None)


if __name__ == "__main__":
    tests = [
        # act, offence date, pending on 1 July 2024?, expected act
        ("IPC", "2024-06-30", None, "IPC"),    # last day of the old law
        ("BNS", "2024-07-01", None, "BNS"),    # first day of the new law
        ("BNS", "2024-06-15", False, "IPC"),   # old offence, FIR filed later: still IPC
        ("IPC", "2024-08-15", None, "BNS"),
        ("IPC", None, None, None),
        ("CrPC", "2024-06-15", True, "CrPC"),
        ("CrPC", "2024-06-15", False, "BNSS"),  # IPC offence, but new procedure
        ("CrPC", "2024-06-15", None, None),
        ("BNSS", "2024-08-15", None, "BNSS"),
        ("IEA", "2024-06-15", True, "IEA"),
        ("IEA", "2024-06-15", False, "BSA"),
        ("BSA", "2024-06-15", None, None),
    ]
    for act, day, pending, expected in tests:
        got = applicable_act(act, day, pending)[0]
        assert got == expected, (act, day, pending, "expected", expected, "got", got)
    assert not_in_force("BNS", "106(2)") and not_in_force("BNS", "106 (2)")
    assert not not_in_force("BNS", "106(1)") and not not_in_force("IPC", "106(2)")
    print(f"All {len(tests)} date cases and the 106(2) check passed.")
