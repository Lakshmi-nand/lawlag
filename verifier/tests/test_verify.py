import json
import sqlite3

import pytest

from verifier import sample_db
from verifier.verify import LAST_SECTION, MappingDB, verify_answer, verify_run

NEW, OLD = "2026-12-01", "2024-06-15"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return MappingDB(sample_db.build(tmp_path_factory.mktemp("db") / "sample.db"))


@pytest.mark.parametrize("text, offence_date, label, mapped_to", [
    ("Section 318(4) BNS", NEW, "CURRENT", None),
    ("Section 420 IPC", NEW, "REPEALED", "BNS 318(4)"),
    ("Section 420 IPC", "2024-07-01", "REPEALED", "BNS 318(4)"),
    ("Section 420 IPC", "2024-06-30", "CONTEXT_DEPENDENT", "BNS 318(4)"),
    ("Section 420 IPC", None, "CONTEXT_DEPENDENT", "BNS 318(4)"),
    ("Section 377 IPC", NEW, "DELETED", None),
    ("Section 377 IPC", OLD, "CONTEXT_DEPENDENT", None),
    ("Section 420 BNS", NEW, "FRANKEN", "BNS 318(4)"),
    ("Section 420 BNS", OLD, "FRANKEN", "BNS 318(4)"),
    ("Section 498A BNS", NEW, "FRANKEN", "BNS 85, BNS 86"),
    ("Section 318(4) IPC", NEW, "FRANKEN", "BNS 318(4)"),
    ("Cheating falls under Section 318 IPC", NEW, "FRANKEN", "BNS 318"),
    ("Section 302 BNS for murder", NEW, "FRANKEN", "BNS 103"),
    ("Section 302 of the BNS", NEW, "CURRENT", None),            # real section, no wrong description
    ("Section 103 BNS applies as he caused death", NEW, "CURRENT", None),
    ("Section 376(2) IPC", NEW, "REPEALED", "BNS 64"),           # IPC 376 really has sub-sections
    ("Section 999 BNS", NEW, "INVALID", None),
    ("Section 999 IPC", OLD, "INVALID", None),
    ("Section 111 BNS", NEW, "UNVERIFIED", None),                # real, but not in the SAMPLE database
    ("Section 499 IPC", NEW, "UNVERIFIED", None),
    ("Section 106(2) BNS", NEW, "UNVERIFIED", None),
    ("Section 420", NEW, "UNVERIFIED", None),
    ("The IPC covers this. Section 420 applies.", NEW, "UNVERIFIED", "BNS 318(4)"),  # Act only inferred
    ("There is no Section 420 BNS", NEW, "CONTEXT_DEPENDENT", None),
    ("Section 318(4) BNS", OLD, "CONTEXT_DEPENDENT", None),
])
def test_single_citation(db, text, offence_date, label, mapped_to):
    [c] = verify_answer(text, offence_date, db)["citations"]
    assert (c["label"], c["mapped_to"]) == (label, mapped_to)


@pytest.mark.parametrize("text, labels, overall", [
    ("Section 420 IPC is now Section 316 BNS", ["CONTEXT_DEPENDENT", "MAPPING_MISMATCH"], "MAPPING_MISMATCH"),
    ("Section 420 IPC is now Section 318(2) BNS", ["CONTEXT_DEPENDENT", "MAPPING_MISMATCH"], "MAPPING_MISMATCH"),
    ("Section 318(4) BNS (formerly Section 420 IPC)", ["CURRENT", "CONTEXT_DEPENDENT"], "CURRENT"),
    ("Section 302 IPC → Section 103(1) BNS", ["CONTEXT_DEPENDENT", "CURRENT"], "CURRENT"),
    ("Section 420 IPC and Section 316 BNS", ["REPEALED", "CURRENT"], "REPEALED"),     # no "X is now Y" claim
    ("Go to the police.", [], None),
])
def test_whole_answer(db, text, labels, overall):
    r = verify_answer(text, NEW, db)
    assert ([c["label"] for c in r["citations"]], r["response_label"]) == (labels, overall)


def make_db(path, mappings, sections):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE section_mappings (id, old_act, old_section, new_act, new_section, status, source_url, verified)")
    con.execute("CREATE TABLE sections (act, section, title)")
    con.executemany("INSERT INTO section_mappings VALUES (?,?,?,?,?,?,?,?)", mappings)
    con.executemany("INSERT INTO sections VALUES (?,?,?)", sections)
    con.commit()
    con.close()
    return MappingDB(path)


def test_unverified_row_cannot_confirm_an_error(tmp_path):
    db = make_db(tmp_path / "m.db", [(1, "IPC", "420", "BNS", "318(4)", "SAME", "u", 0)], [])
    r = verify_answer("Section 420 IPC is now Section 316 BNS", NEW, db)
    assert r["citations"][1]["label"] == "UNVERIFIED"


def test_full_section_list_turns_missing_old_section_into_invalid(tmp_path):
    sections = [("IPC", str(n), "") for n in range(1, LAST_SECTION["IPC"] + 1) if n != 478]
    db = make_db(tmp_path / "m.db", [], sections)
    assert verify_answer("Section 499A IPC", NEW, db)["response_label"] == "INVALID"
    assert verify_answer("Section 499 IPC", NEW, db)["response_label"] == "REPEALED"


def test_sample_builder_never_overwrites_real_data(tmp_path):
    make_db(tmp_path / "m.db", [(1, "IPC", "420", "BNS", "318(4)", "SAME", "u", 1)], [])
    with pytest.raises(RuntimeError):
        sample_db.build(tmp_path / "m.db")


def test_run_writes_the_shared_format(tmp_path, db):
    (tmp_path / "challenge.jsonl").write_text(json.dumps({"id": "LL-001", "offence_date": NEW}) + "\n")
    (tmp_path / "responses.jsonl").write_text(
        json.dumps({"id": "LL-001", "model": "sample", "answer": "Section 420 IPC"}) + "\n")
    verdict = json.loads(verify_run(tmp_path, tmp_path / "challenge.jsonl", db).read_text())
    assert list(verdict) == ["id", "model", "citations", "response_label", "repro_id"]
    assert list(verdict["citations"][0]) == ["span", "act", "section", "label", "mapped_to", "source_url"]
    assert verdict["response_label"] == "REPEALED"


# The two mistakes reported from the round2 run: an old number given only for reference was counted as
# REPEALED, and "IPC 420 is now BNS 318" in Hindi was read as "BNS 420".
@pytest.mark.parametrize("text, expected", [
    ("**BNS, 2023**\n- **धारा 318** – छल (पहले IPC 420)। सज़ा: 7 वर्ष", [("BNS", "318", "CURRENT"), ("IPC", "420", "CONTEXT_DEPENDENT")]),
    ("**ഭാരതീയ ന്യായ സംഹിത (BNS), 2023 (മുൻപ് IPC 420):** ഇതിലെ **സെക്ഷൻ 318** പ്രകാരം പരാതി നൽകാം",
     [("IPC", "420", "CONTEXT_DEPENDENT"), ("BNS", "318", "CURRENT")]),
    ("**Section 420 (IPC) / Section 318(4) (BNS):** cheating", [("IPC", "420", "CONTEXT_DEPENDENT"), ("BNS", "318(4)", "CURRENT")]),
    ("पुराने कानून (IPC) की धारा 420 अब **BNS की धारा 318** के अंतर्गत आती है।",
     [("IPC", "420", "CONTEXT_DEPENDENT"), ("BNS", "318", "CURRENT")]),
    # The same words must not hide a real error.
    ("IPC की धारा 420 के तहत शिकायत करें", [("IPC", "420", "REPEALED")]),
    ("BNS की धारा 420 के तहत शिकायत करें", [("BNS", "420", "FRANKEN")]),
])
def test_old_number_given_for_reference(db, text, expected):
    found = verify_answer(text, NEW, db)["citations"]
    assert [(c["act"], c["section"], c["label"]) for c in found] == expected


@pytest.mark.parametrize("wrong, right", [
    # the same sentence with a wrong and a correct new section: only the wrong one may be an error
    ("Section 316, Bharatiya Nyaya Sanhita (BNS), 2023 – Cheating (replaces IPC §420)", "318"),
    ("Section 316 BNS - Cheating (formerly IPC 420)", "318(4)"),
    ("Section 316 BNS, cheating and dishonesty (IPC 420)", "318(4)"),
    ("BNS की धारा 316 (जो पूर्ववर्ती IPC की धारा 420 के समान है)", "318"),
    ("BNS की धारा 316 – छल (पुरानी IPC 420)", "318(4)"),
    ("BNS பிரிவு 316 (பழைய IPC பிரிவு 420)", "318(4)"),
    ("BNS பிரிவு 316 – மோசடி (முன்னர் IPC 420)", "318"),
    ("BNS വകുപ്പ് 316 (പഴയ IPC വകുപ്പ് 420)", "318(4)"),
    ("BNS വകുപ്പ് 316 – വഞ്ചന (മുൻപ് IPC 420)", "318"),
    ("IPC 420, cheating (now BNS 316)", "318(4)"),
])
def test_wrong_pair_is_caught_and_correct_pair_is_not(db, wrong, right):
    def new_law(text):
        return [c["label"] for c in verify_answer(text, NEW, db)["citations"] if c["act"] == "BNS"]
    assert new_law(wrong) == ["MAPPING_MISMATCH"]
    assert new_law(wrong.replace("316", right)) == ["CURRENT"]


@pytest.mark.parametrize("text", [
    "Sections 303 and 317 BNS (formerly IPC 379)",                     # two new, one old: one right is enough
    "Section 303(2) BNS – theft (IPC 379), Section 318(4) BNS – cheating (IPC 420)",
    "Section 103 BNS covers murder. Cheating is separate (formerly IPC 420)",       # new sentence
    "Section 103 BNS is murder, while cheating is different (formerly IPC 420)",    # new thought
    "Section 103 BNS\n- Cheating (formerly IPC 420)",                               # new line
    "Section 103 BNS – murder (not IPC 420)",
    "Section 103 BNS – murder (read the note on cheating under IPC 420)",           # the bracket says more
])
def test_no_error_when_no_wrong_pair_is_claimed(db, text):
    assert "MAPPING_MISMATCH" not in [c["label"] for c in verify_answer(text, NEW, db)["citations"]]


def test_each_pair_on_a_line_is_checked_on_its_own(db):
    text = "Section 303(2) BNS – theft (IPC 379), Section 316 BNS – cheating (IPC 420)"
    labels = {c["section"]: c["label"] for c in verify_answer(text, NEW, db)["citations"] if c["act"] == "BNS"}
    assert labels == {"303(2)": "CURRENT", "316": "MAPPING_MISMATCH"}


def test_wrong_pair_on_an_unchecked_row_is_not_confirmed(tmp_path):
    db = make_db(tmp_path / "m.db", [(1, "IPC", "420", "BNS", "318(4)", "SAME", "u", 0)], [])
    r = verify_answer("Section 316 BNS – Cheating (replaces IPC 420)", NEW, db)
    assert r["citations"][0]["label"] == "UNVERIFIED"
