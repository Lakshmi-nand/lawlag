"""Database side of the LawLag review page. No Streamlit in this file.

The shared table `section_mappings` keeps its agreed columns. The page changes
only its `verified` flag. Notes and the history of who checked what go in a
separate table, `mapping_reviews`, which this file creates.

Reviews are stored against the mapping itself (old act + section, new act +
section, status), not against the row id. Row ids can change when
build_mapping.py rebuilds the database, and a review must never end up attached
to a different mapping.

Command line, for carrying reviews across a rebuild of mapping.db:
    python data/review/review_store.py export  data/mapping.db data/review/reviews.json
    python data/review/review_store.py restore data/mapping.db data/review/reviews.json
"""
import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

KEY = ("old_act", "old_section", "new_act", "new_section", "status")
LOG_COLUMNS = KEY + ("action", "note", "reviewer", "reviewer_role", "reviewed_at")
ROLES = ("Team member", "Lawyer", "Law student")
# "IS" instead of "=" because deleted and new sections have an empty (NULL) side.
KEY_MATCH = " AND ".join(f"{c} IS ?" for c in KEY)

REVIEWS_DDL = """
CREATE TABLE IF NOT EXISTS mapping_reviews (
    id            INTEGER PRIMARY KEY,
    old_act       TEXT,
    old_section   TEXT,
    new_act       TEXT,
    new_section   TEXT,
    status        TEXT,
    action        TEXT NOT NULL CHECK (action IN ('NOTE', 'VERIFIED', 'UNVERIFIED')),
    note          TEXT NOT NULL DEFAULT '',
    reviewer      TEXT NOT NULL,
    reviewer_role TEXT NOT NULL,
    reviewed_at   TEXT NOT NULL
)
"""


class StaleRow(Exception):
    """The mapping changed in the database after the page loaded it."""


def connect(db_path):
    """Open an existing mapping database. Never creates an empty one by mistake."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(f"No database at {db_path}")
    con = sqlite3.connect(db_path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.execute("SELECT 1 FROM section_mappings LIMIT 1")
        with con:
            con.execute(REVIEWS_DDL)
    except sqlite3.Error:
        con.close()
        raise
    return con


def key_of(row):
    return tuple(row[c] for c in KEY)


def list_mappings(con):
    """Every mapping, with section titles and the latest note added."""
    titles = {}
    if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'sections'").fetchone():
        titles = {(r["act"], r["section"]): r["title"]
                  for r in con.execute("SELECT act, section, title FROM sections")}

    def title(act, section):
        # 318(4) has no title of its own, so fall back to the title of 318.
        if not section:
            return ""
        base = section.split("(")[0].strip()
        return titles.get((act, section)) or titles.get((act, base)) or ""

    notes = {key_of(r): r["note"] for r in con.execute(
        "SELECT * FROM mapping_reviews WHERE note <> '' ORDER BY id")}
    # build_mapping.py keeps NCRB's own wording here. Rule packs and samples have none.
    evidence = {}
    if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'mapping_evidence'").fetchone():
        evidence = {r["mapping_id"]: dict(r) for r in con.execute("SELECT * FROM mapping_evidence")}
    rows = []
    for r in con.execute("SELECT * FROM section_mappings ORDER BY id"):
        row = dict(r)
        row["evidence"] = evidence.get(row["id"])
        row["old_title"] = title(row["old_act"], row["old_section"])
        row["new_title"] = title(row["new_act"], row["new_section"])
        row["latest_note"] = notes.get(key_of(row), "")
        rows.append(row)
    return rows


def history(con, row):
    """All reviews of one mapping, newest first."""
    return [dict(r) for r in con.execute(
        f"SELECT * FROM mapping_reviews WHERE {KEY_MATCH} ORDER BY id DESC", key_of(row))]


def save_review(con, row, action, reviewer, reviewer_role, note=""):
    """Record one review. VERIFIED and UNVERIFIED also set the verified flag.

    The flag and the history entry are saved in one transaction, so the
    database can never hold a verified flag from this page without a name.
    """
    reviewer, note = reviewer.strip(), note.strip()
    if not reviewer:
        raise ValueError("Enter the reviewer's name first.")
    if reviewer_role not in ROLES:
        raise ValueError(f"Unknown reviewer role: {reviewer_role}")
    if action not in ("NOTE", "VERIFIED", "UNVERIFIED"):
        raise ValueError(f"Unknown action: {action}")
    if action == "NOTE" and not note:
        raise ValueError("The note is empty.")
    if action == "VERIFIED" and not row["source_url"]:
        raise ValueError("This row has no source link, so it can't be marked verified.")

    with con:
        # The id, mapping and source must all still match what the reviewer saw.
        where = f"id = ? AND {KEY_MATCH} AND source_url IS ?"
        seen = (row["id"], *key_of(row), row["source_url"])
        if action == "NOTE":
            found = con.execute(f"SELECT COUNT(*) FROM section_mappings WHERE {where}", seen).fetchone()[0]
        else:
            found = con.execute(f"UPDATE section_mappings SET verified = ? WHERE {where}",
                                (int(action == "VERIFIED"), *seen)).rowcount
        if found != 1:
            raise StaleRow("This mapping changed in the database. Reload the page and check it again.")
        _insert_log(con, (*key_of(row), action, note, reviewer, reviewer_role,
                          datetime.now(timezone.utc).isoformat(timespec="microseconds")))


def _insert_log(con, values):
    marks = ", ".join("?" * len(LOG_COLUMNS))
    con.execute(f"INSERT INTO mapping_reviews ({', '.join(LOG_COLUMNS)}) VALUES ({marks})", values)


def export_reviews(con):
    """The whole review history, oldest first, ready to save as JSON."""
    return [dict(r) for r in con.execute(
        f"SELECT {', '.join(LOG_COLUMNS)} FROM mapping_reviews ORDER BY id")]


def restore_reviews(con, reviews):
    """Put exported reviews back after a rebuild.

    A verified flag returns only if the identical mapping still exists. If the
    section number or status changed, the mapping needs a fresh check, and it is
    returned in the list of mappings that were not matched.
    """
    with con:
        have = {tuple(r[c] for c in LOG_COLUMNS) for r in export_reviews(con)}
        for review in sorted(reviews, key=lambda r: r["reviewed_at"]):
            values = tuple(review[c] for c in LOG_COLUMNS)
            if values not in have:
                _insert_log(con, values)
                have.add(values)
        latest = {}
        for r in con.execute("SELECT * FROM mapping_reviews WHERE action <> 'NOTE' ORDER BY reviewed_at, id"):
            latest[key_of(r)] = r["action"]
        unmatched = []
        for key, action in latest.items():
            n = con.execute(f"UPDATE section_mappings SET verified = ? WHERE {KEY_MATCH}",
                            (int(action == "VERIFIED"), *key)).rowcount
            if n == 0:
                unmatched.append(dict(zip(KEY, key)))
    return unmatched


def main():
    p = argparse.ArgumentParser(description="Save or restore LawLag mapping reviews.")
    p.add_argument("command", choices=("export", "restore"))
    p.add_argument("db")
    p.add_argument("json_file")
    a = p.parse_args()
    with closing(connect(a.db)) as con:
        if a.command == "export":
            reviews = export_reviews(con)
            Path(a.json_file).write_text(json.dumps(reviews, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"Saved {len(reviews)} review entries to {a.json_file}")
        else:
            unmatched = restore_reviews(con, json.loads(Path(a.json_file).read_text(encoding="utf-8")))
            print(f"Restored reviews. {len(unmatched)} reviewed mappings no longer exist as checked.")
            for m in unmatched:
                print(f"  check again: {m['old_act']} {m['old_section']} -> {m['new_act']} {m['new_section']} ({m['status']})")


if __name__ == "__main__":
    main()
