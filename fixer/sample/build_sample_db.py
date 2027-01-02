"""SAMPLE ONLY. A tiny mapping.db in the shared format, for practice runs and tests.
Every row has verified=0 and a SAMPLE source. The real file comes from data/build_mapping.py."""
import sqlite3
from pathlib import Path

SOURCE = "SAMPLE - not NCRB data"
MAPPINGS = [
    ("IPC", "420", "BNS", "318(4)", "CHANGED"),
    ("IPC", "406", "BNS", "316(2)", "CHANGED"),
    ("IPC", "302", "BNS", "103(1)", "CHANGED"),
    ("IPC", "379", "BNS", "303(2)", "CHANGED"),
    ("IPC", "377", None, None, "DELETED"),
    ("IPC", "304A", "BNS", "106(1)", "CHANGED"),
    ("IPC", "304A", "BNS", "106(2)", "CHANGED"),
    (None, None, "BNS", "304", "NEW"),
    ("CrPC", "438", "BNSS", "482", "CHANGED"),
]
TITLES = {("BNS", "318"): "Cheating", ("BNS", "316"): "Criminal breach of trust",
          ("BNS", "103"): "Punishment for murder", ("BNS", "303"): "Theft", ("BNS", "304"): "Snatching",
          ("BNS", "106"): "Causing death by negligence", ("BNSS", "482"): "Anticipatory bail",
          ("IPC", "420"): "Cheating and dishonestly inducing delivery of property"}


def build(path) -> Path:
    path = Path(path)
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE section_mappings (id INTEGER PRIMARY KEY, old_act TEXT, old_section TEXT,"
                " new_act TEXT, new_section TEXT, status TEXT, source_url TEXT, verified INTEGER DEFAULT 0)")
    con.execute("CREATE TABLE sections (act TEXT, section TEXT, title TEXT)")
    con.executemany("INSERT INTO section_mappings (old_act, old_section, new_act, new_section, status,"
                    " source_url) VALUES (?,?,?,?,?,?)", [(*m, SOURCE) for m in MAPPINGS])
    con.executemany("INSERT INTO sections VALUES (?,?,?)", [(a, s, t) for (a, s), t in TITLES.items()])
    con.commit()
    con.close()
    return path
