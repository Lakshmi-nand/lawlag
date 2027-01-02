#!/usr/bin/env python3
"""LawLag - build the sections table: every section of IPC, BNS, CrPC, BNSS, IEA, BSA.

Run after build_mapping.py:   python data/build_sections.py

Sources: NCRB Sankalan index pages (new Acts) and correspondence tables (old Acts).
NCRB's table omits 26 IPC sections, 21 of them repealed long before 2024; those come
from ipc_gap_sections.csv (UP Police copy of the IPC). Their titles start "[Repealed]"
where that copy marks them repealed.

One row per section: '376AB' has a row, '318(4)' does not. To test whether a cited
section exists, drop the brackets first: '318(4)' -> '318'.
"""
import csv
import re
import sqlite3

from bs4 import BeautifulSoup

from build_mapping import BASE, HERE, NUM, TABLES, cell_lines, fetch, normalise_section

EXPECTED = {"IPC": 511, "BNS": 358, "CrPC": 484, "BNSS": 531, "IEA": 167, "BSA": 170}


def clean(title):
    title = re.sub(r"\(\s*(change|new|new addition)\s*\)", "", title, flags=re.I)
    return re.sub(r"\s+", " ", title).strip(" .–-―") + "."


def titles_from_cells(cells, sub=False):
    """{section: title} from lines starting with a section (or, if sub, subsection) number."""
    out = {}
    for lines in cells:
        for i, line in enumerate(lines):
            m = NUM.match(line)
            if not m or bool(m[3]) != sub:
                continue
            title = line[m.end():].strip()
            if title.startswith((".", "-", "–")):
                title = title[1:].strip()
            if title.startswith("―"):       # IEA 4 is spread over several lines
                title = " ".join([title] + lines[i + 1:]).replace("―", "")
            if re.sub(r"\W", "", title):
                out.setdefault(normalise_section(m[1] + (m[2] or "")), clean(title))
    return out


def main():
    rows = {}
    for old_act, new_act, name in TABLES:
        table = BeautifulSoup(fetch(name, False), "lxml").find(id="example")
        pairs = [[cell_lines(c) for c in tr.find_all(["td", "th"])]
                 for tr in table.find_all("tr")]
        for act, col in ((new_act, 0), (old_act, 1)):
            found = titles_from_cells(p[col] for p in pairs)
            # CrPC 231 and 260 appear only as 231(1) / 260(1): use those words instead.
            for sec, title in titles_from_cells((p[col] for p in pairs), sub=True).items():
                found.setdefault(sec, title)
            for sec, title in found.items():
                title = "[Repealed]" if title == "Repealed." else title
                rows[act, sec] = (title, BASE + name)
        index = f"Index{new_act}.html"
        for tr in BeautifulSoup(fetch(index, False), "lxml").find_all("tr"):
            td = [re.sub(r"\s+", " ", c.get_text(" ")).strip() for c in tr.find_all("td")]
            if len(td) >= 2 and re.fullmatch(r"\d+\.?", td[0]):
                rows[new_act, td[0].rstrip(".")] = (clean(td[1]), BASE + index)
    with open(HERE / "ipc_gap_sections.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.setdefault((r["act"], r["section"]), (r["title"], r["source_url"]))

    con = sqlite3.connect(HERE / "mapping.db")
    # Sections that NCRB maps but gives no plain heading for still have to exist here.
    for act, sec in con.execute("SELECT old_act, old_section FROM section_mappings"
                                " UNION SELECT new_act, new_section FROM section_mappings"):
        if sec and (act, sec.split("(")[0]) not in rows:
            print("no NCRB title:", act, sec)
            rows[act, sec.split("(")[0]] = ("[Title not given in NCRB table]", "")
    for act, last in EXPECTED.items():
        gaps = [n for n in range(1, last + 1) if (act, str(n)) not in rows]
        if gaps:
            raise SystemExit(f"{act}: sections missing {gaps}")
    with con:
        con.execute("DROP TABLE IF EXISTS sections")
        con.execute("CREATE TABLE sections (act TEXT NOT NULL, section TEXT NOT NULL,"
                    " title TEXT, PRIMARY KEY (act, section))")
        order = lambda k: (k[0], int(re.match(r"\d+", k[1])[0]), k[1])
        con.executemany("INSERT INTO sections VALUES (?,?,?)",
                        [(*k, rows[k][0]) for k in sorted(rows, key=order)])
    for r in con.execute("SELECT act, COUNT(*) FROM sections GROUP BY act"):
        print(*r)
    con.close()


if __name__ == "__main__":
    main()
