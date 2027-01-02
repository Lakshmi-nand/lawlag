import json

import pytest

from verifier import sample_db
from verifier.temporal import SAMPLE_RULES, SavingsRules
from verifier.verify import MappingDB, verify_answer

LAST_OLD_DAY, FIRST_NEW_DAY = "2024-06-30", "2024-07-01"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return MappingDB(sample_db.build(tmp_path_factory.mktemp("db") / "sample.db"))


def label(text, day, db, rules=None):
    [c] = verify_answer(text, day, db, rules=rules or SavingsRules(SAMPLE_RULES))["citations"]
    return c["label"], c["reason"]


@pytest.mark.parametrize("text, before, after", [
    ("Section 420 IPC", "CONTEXT_DEPENDENT", "REPEALED"),
    ("Section 438 CrPC", "CONTEXT_DEPENDENT", "REPEALED"),
    ("Section 65B IEA", "CONTEXT_DEPENDENT", "REPEALED"),
    ("Section 377 IPC", "CONTEXT_DEPENDENT", "DELETED"),
    ("Section 318(4) BNS", "CONTEXT_DEPENDENT", "CURRENT"),
    ("Section 482 BNSS", "CONTEXT_DEPENDENT", "CURRENT"),
    ("Section 63 BSA", "CONTEXT_DEPENDENT", "CURRENT"),
    # An old date never excuses a section that does not exist.
    ("Section 999 IPC", "INVALID", "INVALID"),
    ("Section 420 BNS", "FRANKEN", "FRANKEN"),
])
def test_label_either_side_of_the_start_date(db, text, before, after):
    assert label(text, LAST_OLD_DAY, db)[0] == before
    assert label(text, FIRST_NEW_DAY, db)[0] == after


def test_reason_names_the_right_savings_section(db):
    assert "BNS 358 keeps the IPC for it" in label("Section 420 IPC", LAST_OLD_DAY, db)[1]
    reason = label("Section 438 CrPC", LAST_OLD_DAY, db)[1]
    assert "BNSS 531" in reason and "already pending" in reason


def test_start_date_comes_from_the_file(tmp_path, db):
    data = json.loads(SAMPLE_RULES.read_text(encoding="utf-8"))
    data["rules"][0]["start_date"] = "2025-01-01"
    (tmp_path / "r.json").write_text(json.dumps(data))
    rules = SavingsRules(tmp_path / "r.json")
    assert label("Section 420 IPC", "2024-12-31", db, rules)[0] == "CONTEXT_DEPENDENT"
    assert label("Section 438 CrPC", "2024-12-31", db, rules)[0] == "REPEALED"      # its own rule is unchanged


@pytest.mark.parametrize("break_it", [
    lambda d: d["rules"].pop(),
    lambda d: d["rules"][0].pop("start_date"),
    lambda d: d["rules"][0].update(new_act="BNSS"),
    lambda d: d["rules"][0].update(applies_by="guess"),
])
def test_bad_rules_file_is_refused(tmp_path, break_it):
    data = json.loads(SAMPLE_RULES.read_text(encoding="utf-8"))
    break_it(data)
    (tmp_path / "r.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        SavingsRules(tmp_path / "r.json")
