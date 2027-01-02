"""Run from the repo root:  python -m pytest data/tests/test_review_and_packs.py"""
import copy
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(DATA / "review"), str(DATA / "packs")]
import make_sample_db  # noqa: E402
import pack_loader  # noqa: E402
import review_store as store  # noqa: E402

DEMO = DATA / "packs" / "income_tax_2025_demo.json"


@pytest.fixture
def db(tmp_path):
    return make_sample_db.build(tmp_path / "s.db")


@pytest.fixture
def con(db):
    with closing(store.connect(db)) as c:
        yield c


def find(con, old):
    return next(r for r in store.list_mappings(con) if r["old_section"] == old)


def test_verify_changes_only_that_row_and_keeps_the_shared_columns(con):
    store.save_review(con, find(con, "420"), "VERIFIED", "Asha", "Team member", "matches")
    rows = store.list_mappings(con)
    assert [r["old_section"] for r in rows if r["verified"]] == ["420"]
    assert find(con, "420")["latest_note"] == "matches"
    columns = [r[1] for r in con.execute("PRAGMA table_info(section_mappings)")]
    assert columns == ["id", "old_act", "old_section", "new_act", "new_section", "status", "source_url", "verified"]


def test_deleted_row_with_empty_side_can_be_verified_and_undone(con):
    store.save_review(con, find(con, "497"), "VERIFIED", "Asha", "Lawyer")
    assert find(con, "497")["verified"] == 1
    store.save_review(con, find(con, "497"), "UNVERIFIED", "Asha", "Lawyer", "recheck")
    assert find(con, "497")["verified"] == 0
    assert [h["action"] for h in store.history(con, find(con, "497"))] == ["UNVERIFIED", "VERIFIED"]


def test_nothing_is_saved_without_a_name_or_when_the_row_changed(con):
    row = find(con, "420")
    with pytest.raises(ValueError):
        store.save_review(con, row, "VERIFIED", "  ", "Lawyer")
    con.execute("UPDATE section_mappings SET new_section = '318(3)' WHERE id = ?", (row["id"],))
    con.commit()
    for action in ("VERIFIED", "NOTE"):
        with pytest.raises(store.StaleRow):
            store.save_review(con, row, action, "Asha", "Lawyer", "x")
    assert store.export_reviews(con) == [] and find(con, "420")["verified"] == 0


def test_reviews_survive_a_rebuild_only_where_the_mapping_is_identical(con, tmp_path):
    for s in ("420", "302"):
        store.save_review(con, find(con, s), "VERIFIED", "Asha", "Lawyer")
    saved = store.export_reviews(con)
    with closing(store.connect(make_sample_db.build(tmp_path / "new.db"))) as new:
        new.execute("UPDATE section_mappings SET id = id + 100")
        new.execute("UPDATE section_mappings SET new_section = '103(1)' WHERE old_section = '302'")
        new.commit()
        unmatched = store.restore_reviews(new, saved)
        assert find(new, "420")["verified"] == 1 and find(new, "302")["verified"] == 0
        assert [m["old_section"] for m in unmatched] == ["302"]
        store.restore_reviews(new, saved)
        assert len(store.export_reviews(new)) == 2  # running it twice adds nothing


def test_missing_database_is_not_created(tmp_path):
    with pytest.raises(FileNotFoundError):
        store.connect(tmp_path / "none.db")
    assert not (tmp_path / "none.db").exists()


def test_page_marks_a_row_verified(db, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("LAWLAG_DB", str(db))
    at = AppTest.from_file(str(DATA / "review" / "review_app.py"), default_timeout=30).run()
    assert not at.exception
    button = lambda label: next(b for b in at.button if b.label == label)
    assert button("Mark verified").disabled
    at.text_input(key="review_name").set_value("Asha")
    at.text_area[0].set_value("checked by hand")
    at.checkbox[0].check().run()
    button("Mark verified").click().run()
    assert not at.exception and not at.error
    assert [m.value for m in at.metric] == ["8", "1", "7"]
    assert not at.checkbox[0].value and at.text_area[0].value in ("", None)  # next row starts clean
    with closing(sqlite3.connect(db)) as c:
        assert c.execute("SELECT old_section FROM section_mappings WHERE verified = 1").fetchall() == [("420",)]
        assert c.execute("SELECT note, reviewer FROM mapping_reviews").fetchall() == [("checked by hand", "Asha")]


def test_demo_pack_switches_on_the_effective_date():
    pack = pack_loader.load_pack(DEMO)
    assert pack["is_demo"]
    assert pack_loader.rules_in_force(pack, "80C", "2026-03-31") == [{"act": "ITA1961", "section": "80C"}]
    assert pack_loader.rules_in_force(pack, "80C", "2026-04-01") == [{"act": "ITA2025", "section": "123"}]
    assert pack_loader.rules_in_force(pack, "999", "2026-04-01") == []


def test_pack_database_opens_in_the_review_store_unverified(tmp_path):
    out = pack_loader.build_db(pack_loader.load_pack(DEMO), tmp_path / "p.db")
    with closing(store.connect(out)) as con:
        rows = store.list_mappings(con)
    assert len(rows) == 3 and not any(r["verified"] for r in rows)
    with pytest.raises(FileExistsError):
        pack_loader.build_db(pack_loader.load_pack(DEMO), out)


@pytest.mark.parametrize("change, message", [
    (lambda p: p["rules"][0].update(effective_date="2026-02-30"), "effective_date"),
    (lambda p: p["rules"][0]["old_rule"].update(section=80), "must be text"),
    (lambda p: p["rules"][0].update(source=""), "source"),
    (lambda p: p["rules"][0].update(status="DELETED"), "must be null"),
    (lambda p: p["rules"].append(copy.deepcopy(p["rules"][0])), "repeats"),
    (lambda p: p.update(name="Income tax"), "DEMO"),
])
def test_bad_packs_are_refused(change, message):
    pack = pack_loader.load_pack(DEMO)
    change(pack)
    assert any(message in line for line in pack_loader.find_problems(pack))
