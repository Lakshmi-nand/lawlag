"""Builds a tiny SAMPLE mapping database, used until the team's data/mapping.db exists.

NOT the real mapping database. Every mapping row has an id starting "SAMPLE-". Each row was
compared with NCRB's own correspondence tables on 1 Jan 2027, and status CHANGED means NCRB
marks the new section "(Change)". Table layout is the agreed shared format.

Run:  python -m verifier.sample_db
"""
import sqlite3
from pathlib import Path

NCRB = "https://www.ncrb.mha.gov.in/uploads/SankalanPortal/SectionTable{}.html"
SAMPLE_PATH = Path(__file__).with_name("sample_mapping.db")

MAPPINGS = [  # old act, old section, new act, new section, status
    ("IPC", "420", "BNS", "318(4)", "SAME"),
    ("IPC", "302", "BNS", "103", "CHANGED"),
    ("IPC", "304A", "BNS", "106", "CHANGED"),
    ("IPC", "498A", "BNS", "85", "SAME"),
    ("IPC", "498A", "BNS", "86", "SAME"),      # NCRB lists the 498A Explanation under 86
    ("IPC", "376", "BNS", "64", "SAME"),
    ("IPC", "379", "BNS", "303(2)", "CHANGED"),
    ("IPC", "120B", "BNS", "61(2)", "SAME"),
    ("IPC", "377", "BNS", None, "DELETED"),
    ("CrPC", "154", "BNSS", "173", "CHANGED"),
    ("CrPC", "438", "BNSS", "482", "CHANGED"),
    ("IEA", "65B", "BSA", "63", "CHANGED"),
]

SECTIONS = [  # act, section, title
    ("IPC", "103", "When the right of private defence of property extends to causing death"),
    ("IPC", "120B", "Punishment of criminal conspiracy"),
    ("IPC", "302", "Punishment for murder"),
    ("IPC", "304A", "Causing death by negligence"),
    ("IPC", "318", "Concealment of birth by secret disposal of dead body"),
    ("IPC", "376", "Punishment for rape"),
    ("IPC", "377", "Unnatural Offences"),
    ("IPC", "379", "Punishment for theft"),
    ("IPC", "420", "Cheating and dishonestly inducing delivery of property"),
    ("IPC", "498A", "Husband or relative of husband of a woman subjecting her to cruelty"),
    ("BNS", "61", "Criminal conspiracy"),
    ("BNS", "64", "Punishment for rape"),
    ("BNS", "85", "Husband or relative of husband of a woman subjecting her to cruelty"),
    ("BNS", "86", "Cruelty Defined"),
    ("BNS", "103", "Punishment for murder"),
    ("BNS", "106", "Causing death by negligence"),
    ("BNS", "302", "Uttering words, etc., with deliberate intent to wound religious feelings of any person"),
    ("BNS", "303", "Theft"),
    ("BNS", "316", "Criminal breach of trust"),
    ("BNS", "318", "Cheating"),
    ("CrPC", "154", "Information in cognizable cases"),
    ("CrPC", "438", "Direction for grant of bail to person apprehending arrest"),
    ("CrPC", "482", "Saving of inherent powers of High Court"),
    ("BNSS", "173", "Information in cognizable cases"),
    ("BNSS", "438", "Calling for records to exercise powers of revision"),
    ("BNSS", "482", "Direction for grant of bail to person apprehending arrest"),
    ("IEA", "63", "Secondary evidence"),
    ("IEA", "65B", "Admissibility of electronic records"),
    ("BSA", "63", "Admissibility of electronic records"),
]


def build(path=SAMPLE_PATH) -> Path:
    """Create the sample database. Refuses to overwrite a database that is not a sample."""
    path = Path(path)
    con = sqlite3.connect(path)
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='section_mappings'").fetchone():
            if con.execute("SELECT 1 FROM section_mappings WHERE id NOT LIKE 'SAMPLE-%' LIMIT 1").fetchone():
                raise RuntimeError(f"{path} holds real data; not overwriting it")
        with con:
            con.execute("DROP TABLE IF EXISTS section_mappings")
            con.execute("DROP TABLE IF EXISTS sections")
            con.execute("""CREATE TABLE section_mappings (id TEXT PRIMARY KEY, old_act TEXT, old_section TEXT,
                           new_act TEXT, new_section TEXT, status TEXT, source_url TEXT, verified INTEGER)""")
            con.execute("CREATE TABLE sections (act TEXT, section TEXT, title TEXT)")
            con.executemany("INSERT INTO section_mappings VALUES (?,?,?,?,?,?,?,1)",
                            [(f"SAMPLE-{i:02d}", *row, NCRB.format(row[2])) for i, row in enumerate(MAPPINGS, 1)])
            con.executemany("INSERT INTO sections VALUES (?,?,?)", SECTIONS)
    finally:
        con.close()
    return path


if __name__ == "__main__":
    print("SAMPLE database written to", build())
