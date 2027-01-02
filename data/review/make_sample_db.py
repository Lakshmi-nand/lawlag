"""Creates data/review/sample_mapping.db: SAMPLE rows for trying the review page.

This is not the project's mapping database. That is data/mapping.db, built by
data/build_mapping.py. The eight rows were copied from NCRB's IPC-BNS
table on 1 January 2027, and all start as verified = 0.

Run:  python data/review/make_sample_db.py
"""
import sqlite3
from contextlib import closing
from pathlib import Path

OUT = Path(__file__).with_name("sample_mapping.db")
SOURCE = "https://www.ncrb.mha.gov.in/uploads/SankalanPortal/SectionTableBNS.html"

SCHEMA = """
CREATE TABLE section_mappings (
    id INTEGER PRIMARY KEY, old_act TEXT, old_section TEXT, new_act TEXT, new_section TEXT,
    status TEXT CHECK (status IN ('SAME', 'CHANGED', 'DELETED', 'NEW')),
    source_url TEXT, verified INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)));
CREATE TABLE sections (act TEXT, section TEXT, title TEXT);
"""
# (IPC section, BNS section, status)
MAPPINGS = [
    ("420", "318(4)", "CHANGED"), ("302", "103", "CHANGED"), ("379", "303(2)", "CHANGED"),
    ("304B", "80", "SAME"), ("392", "309(4)", "SAME"),
    ("497", None, "DELETED"), (None, "111", "NEW"), (None, "304", "NEW"),
]
SECTIONS = [
    ("IPC", "420", "Cheating and dishonestly inducing delivery of property"),
    ("IPC", "302", "Punishment for murder"), ("IPC", "379", "Punishment for theft"),
    ("IPC", "304B", "Dowry death"), ("IPC", "392", "Punishment for robbery"), ("IPC", "497", "Adultery"),
    ("BNS", "103", "Punishment for murder"), ("BNS", "80", "Dowry death"), ("BNS", "309", "Robbery"),
    ("BNS", "111", "Organised crime"), ("BNS", "304", "Snatching"),
]


def build(out=OUT):
    out = Path(out)
    out.unlink(missing_ok=True)
    with closing(sqlite3.connect(out)) as con, con:
        con.executescript(SCHEMA)
        con.executemany(
            "INSERT INTO section_mappings (old_act, old_section, new_act, new_section, status, source_url)"
            " VALUES ('IPC', ?, 'BNS', ?, ?, ?)", [(*m, SOURCE) for m in MAPPINGS])
        con.executemany("INSERT INTO sections VALUES (?, ?, ?)", SECTIONS)
    return out


if __name__ == "__main__":
    print(f"Wrote SAMPLE database {build()}")
