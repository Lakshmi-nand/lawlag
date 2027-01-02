"""LawLag review page: a person checks each mapping against its source.

Run from the repo root:   streamlit run data/review/review_app.py
Inside the dashboard:     from review_app import render; render()

Set LAWLAG_DB to open a different database file.
"""
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review_store as store  # noqa: E402

DATA = HERE.parent
MAIN_DB = DATA / "mapping.db"
SAMPLE_DB = HERE / "sample_mapping.db"


def available_databases():
    """The main database first, then built rule packs, then the sample."""
    found = {}
    if os.environ.get("LAWLAG_DB"):
        found["LAWLAG_DB file"] = Path(os.environ["LAWLAG_DB"])
    if MAIN_DB.is_file():
        found["Main mapping database"] = MAIN_DB
    for db in sorted((DATA / "packs" / "build").glob("*.db")):
        found[f"Rule pack: {db.stem}"] = db
    if SAMPLE_DB.is_file():
        found["SAMPLE data"] = SAMPLE_DB
    return found


def side(act, section):
    return f"{act} {section}" if section else f"no {act} section"


def name_of(row):
    return f"{side(row['old_act'], row['old_section'])} → {side(row['new_act'], row['new_section'])}"


def render():
    """Draw the page. Called by this file and, if wanted, by the team dashboard."""
    st.title("Mapping review")
    st.caption("Check each mapping against its official source. LawLag is an evaluation tool and gives "
               "no legal advice. Correspondence tables are a reference: matching sections are not "
               "always the same offence.")

    databases = available_databases()
    if not databases:
        st.error("No database found. Run `python data/build_mapping.py`, or "
                 "`python data/review/make_sample_db.py` for sample rows.")
        return
    with st.sidebar:
        choice = st.selectbox("Database", list(databases), key="review_db")
        reviewer = st.text_input("Your name", key="review_name")
        role = st.selectbox("You are a", store.ROLES, key="review_role")
    if choice == "SAMPLE data":
        st.warning("SAMPLE DATA. These few rows are for trying the page and are not the project's results.")
    try:
        con = store.connect(databases[choice])
    except (FileNotFoundError, sqlite3.Error) as error:
        st.error(f"Could not open the database: {error}")
        return
    with closing(con):
        _show_demo_label(con)
        _review(con, reviewer, role)


def _show_demo_label(con):
    """Rule packs store their own label in pack_meta. Always show it."""
    if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'pack_meta'").fetchone():
        meta = dict(con.execute("SELECT key, value FROM pack_meta").fetchall())
        if meta.get("is_demo") == "1":
            st.warning(f"DEMO RULE PACK: {meta['name']}. {meta['disclaimer']}")


def _review(con, reviewer, role):
    saved = st.session_state.pop("review_saved", None)
    if saved:
        st.success(saved)

    rows = store.list_mappings(con)
    done = sum(r["verified"] for r in rows)
    a, b, c = st.columns(3)
    a.metric("Mappings", len(rows))
    b.metric("Verified", done)
    c.metric("Still to check", len(rows) - done)

    f1, f2, f3 = st.columns(3)
    flag = f1.selectbox("Show", ("Still to check", "Verified", "All"), key="review_flag")
    status = f2.selectbox("Status", ("All", "SAME", "CHANGED", "DELETED", "NEW"), key="review_status")
    query = f3.text_input("Search section, title or note", key="review_query").strip().lower()

    shown = [r for r in rows
             if (flag == "All" or bool(r["verified"]) == (flag == "Verified"))
             and (status == "All" or r["status"] == status)
             and query in f"{name_of(r)} {r['old_title']} {r['new_title']} {r['latest_note']} "
             f"{(r['evidence'] or {}).get('ncrb_old_text') or ''} "
             f"{(r['evidence'] or {}).get('ncrb_new_text') or ''}".lower()]
    if not shown:
        st.info("No mappings match these filters.")
    else:
        st.dataframe(
            [{"Old": side(r["old_act"], r["old_section"]), "Old title": r["old_title"],
              "New": side(r["new_act"], r["new_section"]), "New title": r["new_title"],
              "Status": r["status"], "Verified": bool(r["verified"]), "Latest note": r["latest_note"]}
             for r in shown],
            hide_index=True, width="stretch", height=min(38 + 35 * len(shown), 320))
        by_id = {r["id"]: r for r in shown}
        row_id = st.selectbox("Mapping to check", list(by_id), key="review_row",
                              format_func=lambda i: f"{name_of(by_id[i])}  ({by_id[i]['status']})")
        _review_one(con, by_id[row_id], reviewer, role)

    st.divider()
    st.download_button("Download review history (JSON)",
                       json.dumps(store.export_reviews(con), indent=2, ensure_ascii=False),
                       file_name="reviews.json", mime="application/json")


def _review_one(con, row, reviewer, role):
    # Keyed by the mapping, so a note or tick never carries over to the next one.
    k = json.dumps(store.key_of(row))
    st.subheader(name_of(row))
    # st.text, not markdown: titles come from a scraped page.
    st.text(f"Old: {row['old_title'] or '(no title)'}\nNew: {row['new_title'] or '(no title)'}\n"
            f"Status: {row['status']}    Verified: {'yes' if row['verified'] else 'no'}")
    if row["evidence"]:
        e = row["evidence"]
        st.text(f"NCRB table row {e['ncrb_row']}, as scraped\n  Old: {e['ncrb_old_text'] or '-'}\n"
                f"  New: {e['ncrb_new_text'] or '-'}" + (f"\n  Parser note: {e['note']}" if e["note"] else ""))
    source = row["source_url"] or ""
    if source.startswith(("https://", "http://")):
        st.link_button("Open the official source", source)
    else:
        st.warning("This row has no usable source link.")

    note = st.text_area("Note", key=f"note {k}", placeholder="For example: the punishment changed.")
    if row["verified"]:
        if st.button("Remove verified mark", key=f"undo {k}"):
            _save(con, row, "UNVERIFIED", reviewer, role, note)
    else:
        checked = st.checkbox("I opened the source, and both section numbers and the status match it.",
                              key=f"checked {k}")
        if st.button("Mark verified", type="primary", disabled=not checked, key=f"verify {k}"):
            _save(con, row, "VERIFIED", reviewer, role, note)
    if st.button("Save note only", key=f"save {k}"):
        _save(con, row, "NOTE", reviewer, role, note)

    past = store.history(con, row)
    if past:
        with st.expander(f"History ({len(past)})", expanded=True):
            for h in past:
                st.text(f"{h['reviewed_at'][:16].replace('T', ' ')} UTC  {h['action']}  "
                        f"{h['reviewer']} ({h['reviewer_role']})  {h['note']}")


def _save(con, row, action, reviewer, role, note):
    try:
        store.save_review(con, row, action, reviewer, role, note)
    except (ValueError, store.StaleRow, sqlite3.Error) as error:
        st.error(str(error))
        return
    done = {"VERIFIED": "marked verified", "UNVERIFIED": "verified mark removed", "NOTE": "note saved"}
    st.session_state["review_saved"] = f"{name_of(row)}: {done[action]}."
    # Clear this row's note and tick so they are not saved twice.
    k = json.dumps(store.key_of(row))
    for widget in (f"note {k}", f"checked {k}"):
        st.session_state.pop(widget, None)
    st.rerun()


if __name__ == "__main__":
    st.set_page_config(page_title="LawLag mapping review", layout="wide")
    render()
