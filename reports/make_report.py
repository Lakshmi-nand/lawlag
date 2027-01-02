"""Model Integrity Report: one PDF per evaluation run.

Run from the repo root:
  pip install -r reports/requirements.txt
  python reports/make_report.py --run runs/<run_id>
  python reports/make_report.py --run verifier/sample_run      (made-up data, to try it out)

Reads (never changes) the run folder: verdicts.jsonl (required), responses.jsonl, summary.json,
fixes.jsonl, and the questions from the run folder's challenge_set.jsonl or data/challenge_set.jsonl.
Writes reports/<run_id>_integrity_report.pdf.

No LLM is called. Every number is counted by verifier/score.py, the same code that scores the run.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fpdf.fonts import FontFace

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))                       # so "verifier" is found from any folder
from verifier.score import CONFIRMED_ERRORS, summarise  # noqa: E402

# ---------- 1. Settings ----------
INK, MUTED, BLUE, RED = (28, 34, 43), (98, 108, 122), (27, 100, 190), (184, 36, 40)
RULE, HEAD_FILL, WARN_FILL = (208, 214, 222), (233, 239, 247), (255, 243, 205)
# Indian scripts need their own font. Key: Unicode range of the script.
SCRIPTS = {"Deva": (0x0900, 0x097F), "Taml": (0x0B80, 0x0BFF), "Mlym": (0x0D00, 0x0D7F)}
FONT_FILES = {"Deva": "NotoSansDevanagari", "Taml": "NotoSansTamil", "Mlym": "NotoSansMalayalam"}
LANGUAGES = {"en": "English", "hi": "Hindi", "ta": "Tamil", "ml": "Malayalam"}

LABELS = {
    "REPEALED": "Old-law section cited for an offence on or after 1 July 2024",
    "DELETED": "Old section with no successor in the new law",
    "MAPPING_MISMATCH": "The answer links an old section to the wrong new section",
    "INVALID": "No such section exists in that Act",
    "FRANKEN": "Section number of one code joined to the other Act, e.g. Section 420 BNS",
    "CURRENT": "The section exists in the new law. This does not mean it fits the facts",
    "CONTEXT_DEPENDENT": "May be right: older offence, no date given, or cited as history",
    "UNVERIFIED": "Not enough information in the database or the answer to decide",
}
LIMITATIONS = [
    "LawLag is an evaluation tool. It gives no legal advice. For a real matter, consult a lawyer.",
    "Not every old-law citation is wrong. Offences before 1 July 2024 can still fall under the old laws.",
    "A corresponding section is not always the same offence. The correspondence tables are a reference.",
    "CURRENT means that the section exists, not that it is the right section for the facts.",
    "Results describe only these questions, these model versions and this run. They are not a general "
    "ranking of the models, and small groups can change a lot with one answer.",
    "The report shows what the models answered. It does not explain why they made an error.",
    "Citations of Acts other than the six criminal laws covered here are not scored.",
]


# ---------- 2. Loading ----------
def read_jsonl(path):
    """A broken line stops the report, because skipping it would change the numbers."""
    if not path.exists():
        return []
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                sys.exit(f"{path} line {n} is not valid JSON: {e}")
    return rows


def load_run(folder):
    verdicts = read_jsonl(folder / "verdicts.jsonl")
    if not verdicts:
        sys.exit(f"No verdicts in {folder}. Score the run first: python -m verifier.score --run {folder}")
    own = folder / "challenge_set.jsonl"
    cases = {c["id"]: c for c in read_jsonl(own if own.exists() else REPO / "data" / "challenge_set.jsonl")}
    missing = sorted({v["id"] for v in verdicts} - set(cases))
    for i in missing:
        cases[i] = {"id": i}                        # counted under "unknown"
    path = folder / "summary.json"
    saved = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    fresh = summarise(verdicts, cases)

    notes = []
    if not saved:
        notes.append("summary.json is missing, so the run date and dataset version are not recorded.")
    elif any(saved.get("overall", {}).get(k) != fresh["overall"][k] for k in ("responses", "cited", "broken")):
        notes.append("summary.json does not match verdicts.jsonl. The numbers here are counted from "
                     "verdicts.jsonl. Score the run again before you publish this report.")
    if missing:
        notes.append(f"{len(missing)} case(s) have no question in the challenge set: {', '.join(missing[:8])}.")
    for key, text in (("missing_responses", "no response"), ("empty_answers", "an empty answer")):
        for model, n in (saved.get(key) or {}).items():
            if n:
                notes.append(f"{model} gave {text} for {n} case(s), so its rates are not fully comparable.")
    return {
        "verdicts": verdicts, "cases": cases, "saved": saved, "score": fresh, "notes": notes,
        "responses": {(r["id"], r["model"]): r for r in read_jsonl(folder / "responses.jsonl")},
        "fixes": read_jsonl(folder / "fixes.jsonl"),
        "run_id": saved.get("run_id") or folder.resolve().name,
        "sample": bool(saved.get("sample")) or any(v["model"].upper().startswith("SAMPLE") for v in verdicts),
    }


def errors_in(verdict):
    return [c for c in verdict["citations"] if c["label"] in CONFIRMED_ERRORS]


def pick_failures(verdicts, limit):
    """Vary the examples: each pick is the failure whose label, then model, was shown least so far."""
    pool, picked, seen_label, seen_model = [v for v in verdicts if errors_in(v)], [], Counter(), Counter()
    while pool and len(picked) < limit:
        best = min(pool, key=lambda v: (seen_label[errors_in(v)[0]["label"]], seen_model[v["model"]]))
        pool.remove(best)
        picked.append(best)
        seen_label[errors_in(best)[0]["label"]] += 1
        seen_model[best["model"]] += 1
    return picked


def excerpt(text, span, size=420):
    """Part of a long answer around the wrong citation."""
    text = " ".join(str(text or "").split())
    if len(text) <= size:
        return text
    at = max(text.find(span or ""), 0)
    start = max(0, min(at - size // 2, len(text) - size))
    end = min(len(text), max(start + size, at + len(span or "")))
    return ("... " if start else "") + text[start:end] + (" ..." if end < len(text) else "")


def frac(part, whole):
    return f"{part}/{whole} ({part / whole:.1%})" if whole else "n/a"


# ---------- 3. PDF building blocks ----------
class Report(FPDF):
    def __init__(self, run):
        super().__init__(format="A4")
        self.run = run
        self.set_title(f"LawLag Model Integrity Report: {run['run_id']}")
        self.set_margins(18, 18)
        self.set_auto_page_break(True, 20)
        self.add_font("Noto", "", HERE / "fonts" / "NotoSans-Regular.ttf")
        self.add_font("Noto", "B", HERE / "fonts" / "NotoSans-Bold.ttf")
        for key, name in FONT_FILES.items():
            self.add_font(key, "", HERE / "fonts" / f"{name}-Regular.ttf")
        self.set_text_shaping(True)                 # joins Hindi/Tamil/Malayalam letters correctly
        self.add_page()

    def header(self):
        if self.run["sample"]:
            self.set_y(7)
            self.style(8, RED, "B")
            self.cell(0, 5, "SAMPLE DATA. Made-up numbers. Do not quote them.", align="C")
            self.set_y(18)

    def footer(self):
        self.set_y(-14)
        self.style(7.5, MUTED)
        self.cell(0, 5, f"LawLag Model Integrity Report  |  Run {self.run['run_id']}  |  Not legal advice")
        self.set_x(self.l_margin)
        self.cell(0, 5, f"Page {self.page_no()} of {{nb}}", align="R")

    def style(self, size=9.5, colour=INK, weight=""):
        self.set_font("Noto", weight, size)
        self.set_text_color(*colour)

    def text_font(self, text, size, weight=""):
        """Use the script's own font when the text has Hindi, Tamil or Malayalam letters."""
        counts = {k: sum(lo <= ord(ch) <= hi for ch in text) for k, (lo, hi) in SCRIPTS.items()}
        script = max(counts, key=counts.get)
        if counts[script]:
            self.set_font(script, "", size)
            self.set_fallback_fonts(["Noto"] + [k for k in SCRIPTS if k != script], exact_match=False)
        else:
            self.set_font("Noto", weight, size)
            self.set_fallback_fonts([])

    def para(self, text, size=9.5, colour=INK, weight="", gap=2):
        self.set_text_color(*colour)
        self.text_font(text, size, weight)
        self.multi_cell(0, size * 0.55, text, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(gap)

    def heading(self, text, need=35):
        """need: millimetres that must fit under the heading, or it moves to the next page."""
        if self.will_page_break(need):
            self.add_page()
        self.ln(3)
        self.style(13, BLUE, "B")
        self.cell(0, 8, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1)

    def box(self, text, fill=WARN_FILL):
        self.style(9)
        self.set_fill_color(*fill)
        self.multi_cell(0, 5.2, text, fill=True, align="L", padding=2.5, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)

    def grid(self, head, rows, widths, align=None):
        self.style(8.5)
        self.set_fill_color(255, 255, 255)          # do not reuse the warning colour
        self.set_draw_color(*RULE)
        with self.table(col_widths=widths, text_align=align or "LEFT", line_height=5, padding=1.2,
                        borders_layout="HORIZONTAL_LINES",
                        headings_style=FontFace(emphasis="BOLD", color=INK, fill_color=HEAD_FILL)) as t:
            for r in [head] + rows:
                line = t.row()
                for value in r:
                    line.cell(str(value))
        self.ln(3)

    def marked(self, text, spans, size=9):
        """Write text with the wrong citations in red."""
        spots, pos = [], 0
        for s in spans:
            at = text.find(s) if s else -1
            if at >= 0:
                spots.append((at, at + len(s)))
        for start, end in sorted(set(spots)) + [(len(text), len(text))]:
            if start < pos:
                continue
            for part, colour in ((text[pos:start], INK), (text[start:end], RED)):
                if part:
                    self.text_font(part, size, "B" if colour == RED else "")
                    self.set_text_color(*colour)
                    self.write(5, part)
            pos = end
        self.ln(6)


# ---------- 4. Report sections ----------
def section_run(pdf, run):
    s, saved = run["score"], run["saved"]
    temps = sorted({str(r["temperature"]) for r in run["responses"].values() if r.get("temperature") is not None})
    times = sorted(str(r["timestamp"]) for r in run["responses"].values() if r.get("timestamp"))
    asked = f"{times[0]} to {times[-1]}" if times and times[0] != times[-1] else (times or ["not recorded"])[0]
    pdf.heading("1. What was tested")
    pdf.grid(["Item", "Value"], [
        ["Run ID", run["run_id"]],
        ["Scored on", saved.get("created_at") or "not recorded"],
        ["Models asked on", asked],
        ["Models (exact names used)", ", ".join(s["by_model"])],
        ["Temperature", ", ".join(temps) or "not recorded"],
        ["Dataset version", saved.get("dataset_version") or "not recorded"],
        ["Test cases", saved.get("test_cases") or len({v["id"] for v in run["verdicts"]})],
        ["Languages", ", ".join(LANGUAGES.get(x, x) for x in s["by_language"])],
    ], (48, 126))


def section_scores(pdf, run):
    s = run["score"]

    def row(name, x):
        return [name, frac(x["broken"], x["cited"]), frac(x["cited"], x["responses"]), frac(x["unverified"], x["cited"])]

    pdf.heading("2. Scores")
    o = s["overall"]
    pdf.para(f"Break rate: {frac(o['broken'], o['cited'])}", 15, INK, "B", 1)
    pdf.para("Of the answers that cite a section, this is the share with at least one confirmed citation error.",
             9, MUTED)
    columns = ["Break rate", "Citation coverage", "Unverified rate"]
    right = ("LEFT", "RIGHT", "RIGHT", "RIGHT")
    pdf.grid(["Model"] + columns, [row(m, x) for m, x in s["by_model"].items()] + [row("All models", o)],
             (66, 36, 36, 36), right)
    pdf.para("Break rate = answers with a confirmed error / answers with citations. Citation coverage = answers "
             "with citations / all answers. Unverified rate = answers with an UNVERIFIED citation / answers with "
             "citations. Scores are counted from database checks. No LLM judges them.", 8.5, MUTED)
    for name in ("topic", "language", "mutation"):
        groups = s[f"by_{name}"]
        pdf.heading(f"Results by {name}", need=28 + 8 * min(len(groups), 8))
        pdf.grid([name.capitalize()] + columns,
                 [row(LANGUAGES.get(k, k.replace("_", " ")), x) for k, x in groups.items()], (66, 36, 36, 36), right)


def section_labels(pdf, run):
    s = run["score"]
    pdf.heading("3. Label breakdown", need=85)
    pdf.para(f"{s['citations']} citations were checked. An answer can hold several.", 9, MUTED)
    pdf.grid(["Label", "Count", "Error?", "Meaning"],
             [[k, s["label_counts"].get(k, 0), "Yes" if k in CONFIRMED_ERRORS else "No", text]
              for k, text in LABELS.items()], (45, 15, 16, 98), ("LEFT", "RIGHT", "CENTER", "LEFT"))


def section_failures(pdf, run, limit):
    total = sum(bool(errors_in(v)) for v in run["verdicts"])
    pdf.heading("4. Sample failures", need=75)
    if not total:
        pdf.para("No confirmed citation errors in this run.")
        return
    picked = pick_failures(run["verdicts"], limit)
    pdf.para(f"{len(picked)} of {total} answers with a confirmed error, chosen to vary the label and the model. "
             "Wrong citations are in red. Long answers are shortened.", 9, MUTED)
    for v in picked:
        case, bad = run["cases"][v["id"]], errors_in(v)
        answer = run["responses"].get((v["id"], v["model"]), {}).get("answer")
        if pdf.will_page_break(62):
            pdf.add_page()
        pdf.set_draw_color(*RULE)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(2)
        pdf.para(f"{v['id']}  |  {v['model']}", 10, INK, "B", 0.5)
        pdf.para(f"Offence date: {case.get('offence_date') or 'not given'}   Repro ID: {v.get('repro_id') or 'none'}",
                 8, MUTED, gap=1)
        pdf.para("Question", 8, MUTED, gap=0)
        pdf.para(excerpt(case.get("question"), "") or "Not available", 9, gap=1)
        pdf.para("Model answer", 8, MUTED, gap=0)
        pdf.marked(excerpt(answer, bad[0].get("span")) or "Not available", [c.get("span") for c in bad])
        for c in bad:
            pdf.para(f"{c['label']}: {c.get('span')}. Reference table points to: {c.get('mapped_to') or 'no section'}.",
                     9, RED, gap=0.5)
        pdf.ln(3)


def section_fixes(pdf, run):
    pdf.heading("5. Fix and retest")
    if not run["fixes"]:
        pdf.para("No fix and retest results were recorded for this run.")
        return
    pdf.para("Wrong answers were rewritten using only database sections, then checked again by the same verifier.",
             9, MUTED)
    rows = []
    for m in sorted({f["model"] for f in run["fixes"]}):
        status = Counter(f["status"] for f in run["fixes"] if f["model"] == m)
        rows.append([m, sum(status.values()), status["FIXED"], status["FIX_FAILED"]])
    pdf.grid(["Model that gave the wrong answer", "Sent to fixer", "Fixed", "Fix failed"], rows, (84, 30, 30, 30),
             ("LEFT", "RIGHT", "RIGHT", "RIGHT"))


def section_sources(pdf, run):
    pdf.heading("6. Sources")
    urls = sorted({c["source_url"] for v in run["verdicts"] for c in v["citations"]
                   if str(c.get("source_url") or "").startswith("https://")})
    pdf.para("Citations were checked against these official references:" if urls
             else "No source links were recorded in this run.", gap=1)
    for u in urls:
        pdf.style(8.5, BLUE)
        pdf.multi_cell(0, 5, u, link=u, align="L", wrapmode="CHAR", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)


def section_limits(pdf):
    pdf.heading("7. Limitations", need=70)
    for text in LIMITATIONS:
        pdf.para(f"•  {text}", gap=1)


# ---------- 5. Put it together ----------
def make_report(folder, out=None, limit=6):
    run = load_run(Path(folder))
    pdf = Report(run)
    pdf.style(22, INK, "B")
    pdf.cell(0, 11, "Model Integrity Report", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para("LawLag  |  Break the Answer. Verify the Law.", 10.5, MUTED, gap=3)
    pdf.para("This report shows how often the tested AI models made citation errors when asked about India's "
             "criminal laws, which changed on 1 July 2024 (IPC to BNS, CrPC to BNSS, Indian Evidence Act to BSA).")
    if run["sample"]:
        parts = ", ".join(run["saved"].get("sample_parts") or ["answers"])
        pdf.box(f"SAMPLE DATA ({parts}). Do not use these numbers in slides, the README or the video.")
    if run["notes"]:
        pdf.box("Check before use:\n" + "\n".join(f"•  {n}" for n in run["notes"]))
    section_run(pdf, run)
    section_scores(pdf, run)
    section_labels(pdf, run)
    section_failures(pdf, run, limit)
    section_fixes(pdf, run)
    section_sources(pdf, run)
    section_limits(pdf)
    out = Path(out) if out else HERE / f"{run['run_id']}_integrity_report.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out))
    return out


def main():
    p = argparse.ArgumentParser(description="Make the Model Integrity Report PDF for one run.")
    p.add_argument("--run", required=True, help="run folder, e.g. runs/<run_id>")
    p.add_argument("--out", help="output PDF path")
    p.add_argument("--failures", type=int, default=6, help="how many sample failures to show (default 6)")
    a = p.parse_args()
    print("Wrote", make_report(a.run, a.out, a.failures))


if __name__ == "__main__":
    main()
