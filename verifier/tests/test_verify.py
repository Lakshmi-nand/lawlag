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
