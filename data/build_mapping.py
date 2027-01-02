#!/usr/bin/env python3
"""LawLag - build the section_mappings table in data/mapping.db from NCRB Sankalan.

Usage:
    pip install beautifulsoup4 lxml
    python data/build_mapping.py              # download (or reuse cache) and build
    python data/build_mapping.py --refresh    # force a fresh download

Rules:
  * Every row comes from an NCRB table row. Nothing is typed in from memory.
  * status: CHANGED = NCRB marks the section "(Change)" (on the row, on the heading of
            the same new section, or on its index page); SAME = no such mark. SAME does NOT
            promise identical wording or punishment.
            DELETED = no new section; NEW = no old section.
  * One-to-many and many-to-one links become one row per pair.
  * verified is 0 for every new row. Rows already marked 1 keep the mark on rebuild.
"""
import argparse
import re
import sqlite3
import urllib.request
from pathlib import Path

from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
BASE = "https://www.ncrb.mha.gov.in/uploads/SankalanPortal/"
TABLES = [("IPC", "BNS", "SectionTableBNS.html"),
          ("CrPC", "BNSS", "SectionTableBNSS.html"),
          ("IEA", "BSA", "SectionTableBSA.html")]

SCHEMA = """
CREATE TABLE IF NOT EXISTS section_mappings (
    id INTEGER PRIMARY KEY,
    old_act TEXT, old_section TEXT,
    new_act TEXT, new_section TEXT,
    status TEXT CHECK (status IN ('SAME','CHANGED','DELETED','NEW')),
    source_url TEXT NOT NULL,
    verified INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0,1))
);
CREATE INDEX IF NOT EXISTS ix_old ON section_mappings(old_act, old_section);
CREATE INDEX IF NOT EXISTS ix_new ON section_mappings(new_act, new_section);
-- Audit trail: the exact NCRB words behind each mapping row.
CREATE TABLE IF NOT EXISTS mapping_evidence (
    mapping_id INTEGER PRIMARY KEY REFERENCES section_mappings(id),
    ncrb_row INTEGER, ncrb_old_text TEXT, ncrb_new_text TEXT, note TEXT
);
"""

# Section number at the start of a line: 420 / 171-I / 318 (4) / 173(1)(ii) / 65B 5 (b)
NUM = re.compile(r"^(\d{1,3})\s?(-?[A-Z]{1,2}(?![A-Za-z]))?\.?"
                 r"((?:\s*\(\s*(?:\d{1,2}|[a-z]{1,4})\s*\))*)")
GROUP = re.compile(r"\(\s*(\w+)\s*\)")


def normalise_section(text):
    """'318 (4)' -> '318(4)', '171-I' -> '171I'. Use this before every DB lookup."""
    return re.sub(r"[\s\-.]", "", text)


def cell_lines(cell):
    for br in cell.find_all("br"):
        br.replace_with("\n")
    parts = [p.get_text("") for p in (cell.find_all("p") or [cell])]
    lines = (re.sub(r"\s+", " ", p).strip() for p in parts)
    return [x for x in lines if x]


def refs(line):
    """All section references that a line begins with (usually one)."""
    found = []
    rest = re.sub(r"^(\d+[A-Z]) (\d) ?(?=\()", r"\1(\2)", line)    # NCRB: "65B 5 (b)"
    while True:
        m = NUM.match(rest)
        if not m:
            return found
        base = normalise_section(m[1] + (m[2] or ""))
        groups = GROUP.findall(m[3])
        if len(groups) > 1 and all(g.isdigit() for g in groups):
            found += [f"{base}({g})" for g in groups]      # 309 (1)(2)(3)
        else:
            found.append(base + "".join(f"({g})" for g in groups))
        tail = rest[m.end():]
        rng = re.match(r"\s*[–-]\s*(\d+)\((\d+)\)", tail)   # 396(1) – 396(6)
        if rng and rng[1] == base and groups and groups[0].isdigit():
            found += [f"{base}({n})" for n in range(int(groups[0]) + 1, int(rng[2]) + 1)]
            return found
        nxt = re.match(r"[\s,]+(?=\d{1,3}\s?\()", tail)     # 35(3), 35(4) 35(5)
        if not (nxt and groups):
            return found
        rest = tail[nxt.end():]


def base_of(section):
    return section.split("(")[0]


def old_refs(lines):
    out = []
    for line in lines:
        m = re.match(r"Explanation to (?:S\. )?(\d+[A-Z]*)", line)
        # "Explanation of S. 90" under section 81 only points at 90's explanation,
        # so lines that start "Explanation of" are not mappings.
        out += [m[1]] if m else refs(line)
    return list(dict.fromkeys(out))


def new_refs(lines):
    """Pick the most specific section a new-law cell names."""
    found = [r for line in lines for r in refs(line)]
    subs = [r for r in found if "(" in r]
    if not subs:
        return list(dict.fromkeys(found)), ""
    heads = [r for r in found if "(" not in r]
    if heads:
        first = subs[0][len(base_of(subs[0])):]
        if first not in ("(1)", "(a)"):
            # Heading plus the places where NCRB saw a change, e.g. 479 / 479(2) / 479(3)
            return heads[:1], "NCRB also names " + ", ".join(subs)
    return list(dict.fromkeys(subs)), ""


def index_changes(html):
    """New sections marked "(Change)" on NCRB's index page (it sometimes disagrees
    with the correspondence table, so we count a mark in either place)."""
    out = set()
    for tr in BeautifulSoup(html, "lxml").find_all("tr"):
        text = re.sub(r"\s+", " ", tr.get_text(" ")).strip()
        m = re.match(r"(\d+)\.", text)
        if m and "(change" in text.lower():
            out.add(m[1])
    return out


def parse(html, index_html, old_act, new_act, url):
    soup = BeautifulSoup(html, "lxml")
    table = soup.find(id="example")
    if table is None:
        raise SystemExit(f"NCRB page layout changed: no table in {url}")
    raw = []
    for n, tr in enumerate(table.find_all("tr")):
        cells = tr.find_all(["td", "th"], recursive=False)
        if len(cells) != 2:
            raise SystemExit(f"{url} row {n}: expected 2 cells, got {len(cells)}")
        raw.append((n, cell_lines(cells[0]), cell_lines(cells[1])))

    changed_heads = set()           # new sections whose heading carries "(Change)"
    on_index = index_changes(index_html)
    bases_used = {}                 # new section -> rows that name it
    for n, new, _ in raw:
        for i, line in enumerate(new):
            for r in refs(line):
                bases_used.setdefault(base_of(r), set()).add(n)
                if "(change)" in line.lower() and "(" not in r:
                    changed_heads.add(r)

    rows, skipped = [], []
    for n, new, old in raw:
        new_t, old_t = " / ".join(new), " / ".join(old)
        n_low, o_low = new_t.lower(), old_t.lower()
        note = ""
        if n_low.startswith("deleted"):
            olds = old_refs(old)
            if not olds:
                skipped.append((n, new_t, old_t)); continue
            news, status = [None], "DELETED"
        elif not new or not (news_note := new_refs(new))[0]:
            olds = old_refs(old)
            if not new and olds and "repealed" in o_low:
                news, status, note = [None], "DELETED", "Already repealed before 2024"
            else:
                skipped.append((n, new_t, old_t)); continue
        else:
            news, note = news_note
            if re.match(r"new (sub-? ?)?section", o_low):
                olds, status = [None], "NEW"
            elif not old:
                if len(bases_used[base_of(news[0])]) > 1:   # heading; details follow
                    skipped.append((n, new_t, old_t)); continue
                olds, status = [None], "NEW"
                note = "NCRB leaves the old-law cell blank"
            else:
                olds = old_refs(old)
                own = "(change)" in n_low
                inherited = base_of(news[0]) in changed_heads
                indexed = base_of(news[0]) in on_index
                status = "CHANGED" if own or inherited or indexed else "SAME"
                if inherited and not own:
                    note = f"(Change) mark is on the heading of section {base_of(news[0])}"
                elif indexed and not own:
                    note = "(Change) mark is only on NCRB's index page"
                if not olds:
                    skipped.append((n, new_t, old_t)); continue
        if "shall not come into force" in n_low:
            note = new_t
        for o in olds:
            for w in news:
                rows.append((old_act, o, new_act, w, status, url, n, old_t, new_t, note))
    return rows, skipped


def fetch(name, refresh):
    cache = HERE / "raw"
    cache.mkdir(exist_ok=True)
    path = cache / name
    if refresh or not path.exists():
        req = urllib.request.Request(BASE + name, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=90) as r:
            path.write_bytes(r.read())
    return path.read_text(encoding="utf-8-sig")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--db", default=str(HERE / "mapping.db"))
    args = ap.parse_args()

    # Parse all three before touching the DB, so a failure never leaves it half built.
    rows = []
    for old_act, new_act, name in TABLES:
        got, skipped = parse(fetch(name, args.refresh),
                             fetch(f"Index{new_act}.html", args.refresh),
                             old_act, new_act, BASE + name)
        rows += got
        bad = [s for s in skipped if re.match(r"\d", s[1]) or re.match(r"\d", s[2])]
        print(f"{old_act}->{new_act}: {len(got)} mappings, "
              f"{len(skipped)} heading rows skipped")
        for s in bad:
            print("   skipped heading with a number:", s)

    con = sqlite3.connect(args.db)
    con.executescript(SCHEMA)
    with con:
        key = "old_act, old_section, new_act, new_section"
        kept = set(con.execute(f"SELECT {key} FROM section_mappings WHERE verified=1"))
        con.execute("DELETE FROM mapping_evidence")
        con.execute("DELETE FROM section_mappings")
        seen = set()
        for r in rows:
            if r[:4] in seen:
                continue
            seen.add(r[:4])
            cur = con.execute(
                "INSERT INTO section_mappings (old_act, old_section, new_act, new_section,"
                " status, source_url, verified) VALUES (?,?,?,?,?,?,?)",
                (*r[:6], int(r[:4] in kept)))
            con.execute("INSERT INTO mapping_evidence VALUES (?,?,?,?,?)",
                        (cur.lastrowid, *r[6:]))
    for row in con.execute("SELECT old_act, new_act, status, COUNT(*) FROM section_mappings"
                           " GROUP BY 1,2,3"):
        print(*row)
    con.close()


if __name__ == "__main__":
    main()
