"""Loads a rule-change pack: one JSON file describing how an old law maps to a new one.

The loader turns a pack into a SQLite file with the same `section_mappings` and
`sections` tables as data/mapping.db. Code that reads mapping.db can therefore
read a pack by opening a different file. It never writes to mapping.db.

    python data/packs/pack_loader.py check data/packs/income_tax_2025_demo.json
    python data/packs/pack_loader.py build data/packs/income_tax_2025_demo.json
    python data/packs/pack_loader.py ask   data/packs/income_tax_2025_demo.json 80C 2025-04-01
"""
import argparse
import json
import re
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

BUILD_DIR = Path(__file__).resolve().parent / "build"
STATUSES = ("SAME", "CHANGED", "DELETED", "NEW")

SCHEMA = """
CREATE TABLE section_mappings (
    id INTEGER PRIMARY KEY, old_act TEXT, old_section TEXT, new_act TEXT, new_section TEXT,
    status TEXT CHECK (status IN ('SAME', 'CHANGED', 'DELETED', 'NEW')),
    source_url TEXT, verified INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)));
CREATE TABLE sections (act TEXT, section TEXT, title TEXT);
CREATE TABLE pack_meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE pack_dates (mapping_id INTEGER PRIMARY KEY, effective_date TEXT NOT NULL);
"""


class PackError(ValueError):
    """The pack file breaks the format. The message lists every problem found."""


def _is_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _is_url(value):
    return isinstance(value, str) and value.startswith(("https://", "http://"))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def find_problems(pack):
    """Return every format problem as a readable line. An empty list means the pack is valid."""
    if not isinstance(pack, dict):
        return ["the file must hold one JSON object"]
    bad = []
    if pack.get("pack_format") != 1:
        bad.append("pack_format must be 1")
    if not (isinstance(pack.get("pack_id"), str) and re.fullmatch(r"[a-z0-9_]+", pack["pack_id"])):
        bad.append("pack_id must use only a-z, 0-9 and _")
    for field in ("name", "disclaimer", "old_act", "new_act", "date_basis"):
        if not _text(pack.get(field)):
            bad.append(f"{field} is missing")
    if not isinstance(pack.get("is_demo"), bool):
        bad.append("is_demo must be true or false")
    elif pack["is_demo"] and "DEMO" not in str(pack.get("name")):
        bad.append("a demo pack must have DEMO in its name")
    if _text(pack.get("old_act")) and pack.get("old_act") == pack.get("new_act"):
        bad.append("old_act and new_act must be different")

    rules = pack.get("rules")
    if not isinstance(rules, list) or not rules:
        return bad + ["rules must be a list with at least one rule"]
    seen = set()
    for n, rule in enumerate(rules, 1):
        if not isinstance(rule, dict):
            bad.append(f"rule {n}: must be an object")
            continue
        status = rule.get("status")
        if status not in STATUSES:
            bad.append(f"rule {n}: status must be one of {', '.join(STATUSES)}")
        sections = []
        for field, empty_when in (("old_rule", "NEW"), ("new_rule", "DELETED")):
            value = rule.get(field)
            sections.append(value.get("section") if isinstance(value, dict) else None)
            if status == empty_when:
                if value is not None:
                    bad.append(f"rule {n}: {field} must be null when status is {status}")
            elif not isinstance(value, dict) or not _text(value.get("section")):
                # Text only: numbers would lose sections such as "80C" and "318(4)".
                bad.append(f"rule {n}: {field}.section must be text, such as \"80C\"")
        if not _is_date(rule.get("effective_date")):
            bad.append(f"rule {n}: effective_date must be a real date written YYYY-MM-DD")
        if not _is_url(rule.get("source")):
            bad.append(f"rule {n}: source must be a web link")
        pair = repr(sections)
        if pair in seen:
            bad.append(f"rule {n}: repeats an earlier rule")
        seen.add(pair)
    return bad


def load_pack(path):
    """Read and check a pack file. Raises PackError if anything is wrong."""
    try:
        pack = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise PackError(f"{path} is not valid JSON: {error}") from error
    problems = find_problems(pack)
    if problems:
        raise PackError(f"{path} has {len(problems)} problem(s):\n  " + "\n  ".join(problems))
    return pack


def build_db(pack, out=None):
    """Write the pack to its own database. Every row starts as verified = 0."""
    out = Path(out) if out else BUILD_DIR / f"{pack['pack_id']}.db"
    if out.exists():
        raise FileExistsError(f"{out} already exists and may hold reviews. Delete it first to rebuild.")
    out.parent.mkdir(parents=True, exist_ok=True)
    titles = {}
    with closing(sqlite3.connect(out)) as con, con:
        con.executescript(SCHEMA)
        for rule in pack["rules"]:
            old, new = rule["old_rule"] or {}, rule["new_rule"] or {}
            cur = con.execute(
                "INSERT INTO section_mappings (old_act, old_section, new_act, new_section, status, source_url)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (pack["old_act"], old.get("section"), pack["new_act"], new.get("section"),
                 rule["status"], rule["source"]))
            con.execute("INSERT INTO pack_dates VALUES (?, ?)", (cur.lastrowid, rule["effective_date"]))
            for act, item in ((pack["old_act"], old), (pack["new_act"], new)):
                if item:
                    titles.setdefault((act, item["section"]), item.get("title", ""))
        con.executemany("INSERT INTO sections VALUES (?, ?, ?)", [(*k, t) for k, t in titles.items()])
        con.executemany("INSERT INTO pack_meta VALUES (?, ?)", [
            ("pack_id", pack["pack_id"]), ("name", pack["name"]), ("disclaimer", pack["disclaimer"]),
            ("is_demo", str(int(pack["is_demo"]))), ("date_basis", pack["date_basis"])])
    return out


def rules_in_force(pack, section, on_date):
    """Which rule applies to an old section on a date?

    Returns a list, because one old section can become several new ones. Before
    the effective date the old section applies. From that date the new one does.
    """
    if not _is_date(on_date):
        raise ValueError("The date must be written YYYY-MM-DD.")
    answers = []
    for rule in pack["rules"]:
        if not rule["old_rule"] or rule["old_rule"]["section"] != section:
            continue
        # ISO dates sort correctly as text.
        if on_date < rule["effective_date"]:
            answer = {"act": pack["old_act"], "section": section}
        elif rule["new_rule"]:
            answer = {"act": pack["new_act"], "section": rule["new_rule"]["section"]}
        else:
            answer = {"act": pack["new_act"], "section": None}  # deleted, no replacement
        if answer not in answers:
            answers.append(answer)
    return answers


def main():
    p = argparse.ArgumentParser(description="Check, build or query a LawLag rule-change pack.")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("check", "build", "ask"):
        s = sub.add_parser(name)
        s.add_argument("pack")
        if name == "ask":
            s.add_argument("section")
            s.add_argument("date", help="YYYY-MM-DD, as described by the pack's date_basis")
    a = p.parse_args()
    try:
        pack = load_pack(a.pack)
        if pack["is_demo"]:
            print(f"DEMO PACK. {pack['disclaimer']}")
        if a.command == "check":
            print(f"OK: {pack['name']}, {len(pack['rules'])} rules")
        elif a.command == "build":
            print(f"Built {build_db(pack)}")
        else:
            answers = rules_in_force(pack, a.section, a.date)
            print(f"Date means: {pack['date_basis']}")
            for r in answers:
                print(f"{r['act']} section {r['section']}" if r["section"] else "Deleted, no replacement section")
            if not answers:
                print(f"Section {a.section} is not in this pack.")
    except (PackError, FileNotFoundError, FileExistsError, ValueError) as error:
        raise SystemExit(f"Error: {error}")


if __name__ == "__main__":
    main()
