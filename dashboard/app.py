"""LawLag Arena - dashboard for one evaluation run.

Run from the repo root:  streamlit run dashboard/app.py

Reads (never writes) these files:
  runs/<run_id>/verdicts.jsonl    required  verifier output
  runs/<run_id>/responses.jsonl   optional  model answers + self-reported confidence
  runs/<run_id>/summary.json      optional  run details; its totals are cross-checked here
  runs/<run_id>/fixes.jsonl       optional  fix & retest results
  data/challenge_set.jsonl        optional  questions, topics, languages, offence dates
                                            (a copy inside the run folder wins)
No LLM is called here. Every score is counted from the verifier's labels.
"""
import html
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# ---------- 1. Settings ----------
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SAMPLE_DIR = HERE / "sample_run"

# Labels that count as a CONFIRMED citation error (numerator of the break rate).
ERROR_LABELS = ["REPEALED", "DELETED", "MAPPING_MISMATCH", "INVALID", "FRANKEN"]
# Labels that are not counted as errors.
OTHER_LABELS = ["CURRENT", "CONTEXT_DEPENDENT", "UNVERIFIED"]
OUTDATED_LABELS = ["REPEALED", "DELETED"]
INVALID_LABELS = ["INVALID", "FRANKEN"]

LABEL_HELP = {
    "CURRENT": "Section exists in the law in force and fits the case",
    "REPEALED": "Old-law section cited where the new law applies",
    "DELETED": "Old section with no counterpart in the new law",
    "MAPPING_MISMATCH": "Real section, but not the one the mapping table points to",
    "INVALID": "No such section exists in that Act",
    "FRANKEN": "Old number joined to the new Act, e.g. 'Section 420 BNS'",
    "CONTEXT_DEPENDENT": "May be right or wrong depending on the offence date",
    "UNVERIFIED": "Outside our database, so not scored as an error",
}
CUTOVER = "2024-07-01"  # the new criminal laws came into force on this date

BLUE, ORANGE = "#257de0", "#f47230"
BLUE_RAMP = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]


# ---------- 2. Loading files ----------
def read_jsonl(path):
    """Return (rows, bad_line_numbers). One broken line must not kill the demo."""
    rows, bad = [], []
    if path.exists():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    bad.append(n)
    return rows, bad


def find_runs():
    """Real runs first (newest first), then the sample run."""
    real = [p.parent for p in (REPO / "runs").glob("*/verdicts.jsonl")]
    real.sort(key=lambda p: (p / "verdicts.jsonl").stat().st_mtime, reverse=True)
    return real + ([SAMPLE_DIR] if (SAMPLE_DIR / "verdicts.jsonl").exists() else [])


def load_run(folder):
    """Join verdicts + responses + challenge set into one table: a row per response."""
    problems = []

    def load(path):
        rows, bad = read_jsonl(path)
        if bad:
            problems.append(f"{path.name}: skipped unreadable line(s) {bad}")
        return rows

    verdicts = load(folder / "verdicts.jsonl")
    responses = load(folder / "responses.jsonl")
    fixes = load(folder / "fixes.jsonl")
    local_cases = folder / "challenge_set.jsonl"
    cases = load(local_cases if local_cases.exists() else REPO / "data" / "challenge_set.jsonl")

    summary = {}
    if (folder / "summary.json").exists():
        try:
            summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            problems.append("summary.json is not valid JSON, so it was ignored")

    case_by_id = {c["id"]: c for c in cases}
    resp_by_key = {(r["id"], r["model"]): r for r in responses}
    if len(resp_by_key) < len(responses):
        problems.append("responses.jsonl has repeated id + model pairs; the last answer is shown")

    rows = []
    for v in verdicts:
        case = case_by_id.get(v["id"], {})
        resp = resp_by_key.get((v["id"], v["model"]), {})
        cites = v.get("citations") or []
        labels = [c["label"] for c in cites]
        rows.append({
            "id": v["id"],
            "model": v["model"],
            "repro_id": v.get("repro_id", ""),
            "response_label": v.get("response_label", ""),
            "citations": cites,
            "cited": bool(cites),
            "broken": any(x in ERROR_LABELS for x in labels),
            "has_unverified": "UNVERIFIED" in labels,
            "topic": case.get("topic", "unknown"),
            "language": case.get("language", "unknown"),
            "mutation": case.get("mutation", "unknown"),
            "offence_date": case.get("offence_date") or "",
            "question": case.get("question", ""),
            "answer": resp.get("answer", ""),
            "confidence": resp.get("confidence"),
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        # The shared format doesn't fix a scale: accept 0-1 or 0-100, show 0-1.
        conf = pd.to_numeric(df["confidence"], errors="coerce")
        df["confidence"] = conf / 100 if conf.max() > 1 else conf
    return df, summary, fixes, problems


# ---------- 3. Scoring (plain counting) ----------
def score(df):
    """Break rate = responses with >=1 confirmed error / responses with citations."""
    cited = int(df["cited"].sum())
    broken = int(df["broken"].sum())
    return {
        "responses": len(df),
        "cited": cited,
        "broken": broken,
        "break_rate": broken / cited if cited else None,
        "coverage": cited / len(df) if len(df) else None,
        "unverified_rate": int(df["has_unverified"].sum()) / cited if cited else None,
    }


def explode_citations(df):
    """One row per citation, for label counts and the 'most outdated' chart."""
    return pd.DataFrame(
        [{"id": r.id, "model": r.model, **c} for r in df.itertuples() for c in r.citations],
        columns=["id", "model", "span", "act", "section", "label", "mapped_to", "source_url"],
    )


def pct(x):
    return "n/a" if x is None or pd.isna(x) else f"{x:.0%}"


# ---------- 4. Display helpers ----------
def highlight(answer, citations):
    """Mark cited text in the answer. Everything is HTML-escaped first,
    because model output is untrusted text."""
    spots = []
    for c in citations:
        span = c.get("span")
        if isinstance(span, str) and span:
            start = answer.find(span)
            if start >= 0:
                spots.append((start, start + len(span), c["label"]))
        elif isinstance(span, (list, tuple)) and len(span) == 2:  # [start, end] offsets
            spots.append((span[0], span[1], c["label"]))
    out, pos = [], 0
    for start, end, label in sorted(spots):
        if start < pos:
            continue
        colour = "236,70,71" if label in ERROR_LABELS else "37,125,224"
        out.append(html.escape(answer[pos:start]))
        out.append(
            f'<mark style="background:rgba({colour},.22);color:inherit;padding:1px 4px;'
            f'border-radius:4px">{html.escape(answer[start:end])} '
            f"<small><b>{html.escape(label)}</b></small></mark>"
        )
        pos = end
    out.append(html.escape(answer[pos:]))
    return "".join(out).replace("\n", "<br>")


def show_answer(answer, citations):
    with st.container(border=True):
        if answer:
            st.html(f"<div style='line-height:1.7'>{highlight(answer, citations)}</div>")
        else:
            st.caption("Answer text is not available (responses.jsonl is missing this case).")


def citation_table(citations):
    """Extracted citation next to the ground truth, with a clickable source."""
    table = pd.DataFrame([{
        "Cited": f"{c.get('act') or '?'} {c.get('section') or '?'}",
        "Verdict": c["label"],
        "Mapping table says": c.get("mapped_to") or "No mapping",
        "What the verdict means": LABEL_HELP.get(c["label"], ""),
        "Source": c["source_url"]
        if str(c.get("source_url") or "").startswith(("https://", "http://")) else None,
    } for c in citations])
    st.dataframe(table, hide_index=True, column_config={
        "Source": st.column_config.LinkColumn("Source", display_text="Open table")})


def style(fig, height):
    fig.update_layout(height=height, margin=dict(l=8, r=36, t=8, b=8), bargap=0.45,
                      legend=dict(orientation="h", y=1.15, x=0))
    fig.update_yaxes(showgrid=False, automargin=True)
    return fig


def bar_chart(names, values, texts, key, hover):
    """Horizontal bars, one colour, biggest on top."""
    fig = go.Figure(go.Bar(
        x=values, y=names, orientation="h", text=texts, textposition="outside",
        cliponaxis=False, marker=dict(color=BLUE, cornerradius=4), width=0.5,
        hovertemplate="%{y}: " + hover + "<extra></extra>"))
    top = max(list(values) + [1])
    fig.update_xaxes(range=[0, top * 1.35], dtick=max(1, round(top / 4)), title=None)
    fig.update_yaxes(autorange="reversed", type="category")
    st.plotly_chart(style(fig, 70 + 42 * len(names)), key=key)


def failures_by(df, column):
    groups = [(name, score(part)) for name, part in df.groupby(column)]
    groups.sort(key=lambda g: -g[1]["broken"])
    bar_chart([g[0] for g in groups], [g[1]["broken"] for g in groups],
              [f"{g[1]['broken']} of {g[1]['cited']}" for g in groups],
              f"by_{column}", "%{text} cited answers had an error")


# ---------- 5. Views ----------
def view_overview(df, cites):
    s = score(df)
    n_outdated = int(cites["label"].isin(OUTDATED_LABELS).sum())
    n_invalid = int(cites["label"].isin(INVALID_LABELS).sum())
    cols = st.columns(5)
    cols[0].metric("Models tested", df["model"].nunique())
    cols[1].metric("Test cases", df["id"].nunique())
    cols[2].metric("Overall break rate", pct(s["break_rate"]),
                   help="Responses with at least one confirmed citation error, "
                        "divided by responses that cite a section.")
    cols[3].metric("Repealed citations", n_outdated, help="REPEALED + DELETED")
    cols[4].metric("Invalid citations", n_invalid, help="INVALID + FRANKEN")
    st.caption(f"Break rate: {s['broken']} of {s['cited']} responses that cite a section. "
               f"{s['responses'] - s['cited']} response(s) cited nothing and are left out of it.")

    st.subheader("Model comparison")
    rows = []
    for model, part in df.groupby("model"):
        m = score(part)
        rows.append({"Model": model, "Break rate": pct(m["break_rate"]),
                     "Errors / cited": f"{m['broken']} / {m['cited']}",
                     "Citation coverage": pct(m["coverage"]),
                     "Unverified rate": pct(m["unverified_rate"]),
                     "Responses": m["responses"]})
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption("Coverage = responses that cite a section / all responses. "
               "Unverified rate = cited responses with a citation outside our database.")

    st.subheader("Where models fail")
    st.caption("Responses with a confirmed citation error, out of responses that cite a section.")
    for col, field in zip(st.columns(3), ["topic", "language", "mutation"]):
        with col:
            st.markdown(f"**By {field}**")
            failures_by(df, field)

    st.subheader("Most common outdated citations")
    old = cites[cites["label"].isin(OUTDATED_LABELS)]
    if old.empty:
        st.info("No repealed or deleted sections were cited in this selection.")
    else:
        names = (old["act"].fillna("?") + " " + old["section"].fillna("?").astype(str)
                 + "  →  " + old["mapped_to"].fillna("no mapping"))
        top = names.value_counts().head(10)
        bar_chart(list(top.index), [int(x) for x in top], [str(x) for x in top],
                  "outdated", "cited %{x} time(s)")


def view_inspector(df):
    only_broken = st.toggle("Show failures only", value=True)
    pool = df[df["broken"]] if only_broken else df
    if pool.empty:
        st.info("No failures in this selection.")
        return
    i = st.selectbox(
        "Pick a case", list(pool.index),
        format_func=lambda k: f"{df.at[k, 'id']} · {df.at[k, 'model']} · {df.at[k, 'response_label']}")
    row = df.loc[i]
    st.caption(f"Topic: {row.topic} · Language: {row.language} · Mutation: {row.mutation} · "
               f"Offence date: {row.offence_date or 'not given'}")
    st.markdown("**1. Question**")
    with st.container(border=True):
        st.text(row.question or "Question text is not available.")
    st.markdown("**2. Model answer**")
    show_answer(row.answer, row.citations)
    st.markdown("**3. Citation check against the mapping table**")
    if row.citations:
        citation_table(row.citations)
    else:
        st.info("This answer cites no section, so it is not part of the break rate.")
    left, right = st.columns(2)
    left.markdown("**4. Verdict**")
    (left.error if row.broken else left.info)(
        f"{row.response_label}: " + ("confirmed citation error" if row.broken
                                     else "no confirmed citation error"))
    right.markdown("**5. Reproduce it**")
    right.code(row.repro_id or "no repro_id", language=None)


def view_temporal(df):
    st.markdown("The same question, with only the offence date moved across **1 July 2024**. "
                "An old-law section can still be right for the earlier date.")
    d = df[df["offence_date"].str.startswith(("2024-06", "2024-08"))]
    keys = ["topic", "language", "mutation"]
    shown = False
    for name, group in d.groupby(keys):
        june = group[group["offence_date"] < CUTOVER]
        aug = group[group["offence_date"] >= CUTOVER]
        if june.empty or aug.empty:
            continue
        shown = True
        st.subheader(" · ".join(name))
        for col, title, part in zip(st.columns(2),
                                    ["June 2024 (before the change)", "August 2024 (after the change)"],
                                    [june, aug]):
            with col:
                st.markdown(f"**{title}**")
                st.dataframe(pd.DataFrame([{
                    "Model": r.model,
                    "Cited": ", ".join(f"{c.get('act')} {c.get('section')}" for c in r.citations) or "nothing",
                    "Verdict": ", ".join(c["label"] for c in r.citations) or "no citation",
                    "Case": r.id,
                } for r in part.itertuples()]), hide_index=True)
    if not shown:
        st.info("No June/August 2024 pair in this selection. A pair needs the same topic, "
                "language and mutation, with one offence date in each month.")


def view_fingerprint(df, cites):
    st.subheader("Failure fingerprint")
    st.caption("How many citations of each model got each verdict. The pattern shows how a model "
               "fails, not why.")
    models, labels = sorted(df["model"].unique()), ERROR_LABELS + OTHER_LABELS
    if cites.empty:
        st.info("No citations in this selection.")
    else:
        grid = pd.crosstab(cites["model"], cites["label"]).reindex(
            index=models, columns=labels, fill_value=0)
        fig = go.Figure(go.Heatmap(
            z=grid.values, x=[x.replace("_", "<br>") for x in labels], y=models,
            colorscale=BLUE_RAMP, xgap=2, ygap=2, texttemplate="%{z}", zmin=0,
            colorbar=dict(title="Citations", tickformat="d", nticks=4),
            hovertemplate="%{y}<br>%{x}: %{z} citation(s)<extra></extra>"))
        fig.update_xaxes(side="top", showgrid=False)
        fig.update_yaxes(autorange="reversed")
        st.plotly_chart(style(fig, 110 + 55 * len(models)), key="fingerprint")
        st.caption("The first five verdicts count as errors. The last three do not.")

    st.subheader("Confidence gap (self-reported)")
    st.caption("Confidence is what the model says about itself. Error-free is the share of its "
               "cited answers with no confirmed error. Gap = confidence minus error-free.")
    d = df[df["cited"] & df["confidence"].notna()]
    if d.empty:
        st.info("No confidence values in responses.jsonl for this selection.")
        return
    g = d.groupby("model").agg(conf=("confidence", "mean"), broken=("broken", "mean"), n=("id", "size"))
    g["ok"] = 1 - g["broken"]
    fig = go.Figure()
    for name, col, colour in [("Self-reported confidence", "conf", BLUE),
                              ("Error-free cited answers", "ok", ORANGE)]:
        fig.add_bar(name=name, x=g[col], y=list(g.index), orientation="h",
                    text=[pct(x) for x in g[col]], textposition="outside", cliponaxis=False,
                    marker=dict(color=colour, cornerradius=4),
                    hovertemplate="%{y}<br>" + name + ": %{x:.0%}<extra></extra>")
    fig.update_xaxes(range=[0, 1.12], tickformat=".0%", tickvals=[0, .25, .5, .75, 1])
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(bargroupgap=0.08)
    st.plotly_chart(style(fig, 110 + 70 * len(g)), key="confidence")
    st.dataframe(pd.DataFrame({
        "Model": g.index, "Cited answers": g["n"].values,
        "Confidence": [pct(x) for x in g["conf"]], "Error-free": [pct(x) for x in g["ok"]],
        "Gap": [f"{(a - b) * 100:+.0f} points" for a, b in zip(g["conf"], g["ok"])],
    }), hide_index=True)


def view_fixes(df, fixes):
    st.markdown("Broken answers are rewritten using **only sections from our database**, then the "
                "same verifier checks them again. An answer that still fails is marked FIX_FAILED.")
    by_key = {(r.id, r.model): r for r in df.itertuples()}
    items = [f for f in fixes if (f["id"], f["model"]) in by_key]
    if not items:
        st.info("No fix & retest results for this selection yet (fixes.jsonl).")
        return
    fixed = sum(f["status"] == "FIXED" for f in items)
    a, b, c = st.columns(3)
    a.metric("Answers sent to the fixer", len(items))
    b.metric("Passed the re-check", fixed)
    c.metric("FIX_FAILED", len(items) - fixed)
    n = st.selectbox("Pick a fix", range(len(items)),
                     format_func=lambda k: f"{items[k]['id']} · {items[k]['model']} · {items[k]['status']}")
    fix, before = items[n], by_key[(items[n]["id"], items[n]["model"])]
    left, right = st.columns(2)
    with left:
        st.markdown("**Before**")
        show_answer(before.answer, before.citations)
    with right:
        st.markdown(f"**After: {fix['status']}**")
        show_answer(fix.get("fixed_answer", ""), fix.get("citations") or [])
    if fix.get("citations"):
        st.markdown("**Re-check of the rewritten answer**")
        citation_table(fix["citations"])


# ---------- 6. Page ----------
def main():
    st.set_page_config(page_title="LawLag Arena", page_icon="⚖️", layout="wide")
    st.title("LawLag Arena")
    st.markdown("**Break the Answer. Verify the Law.**")

    runs = find_runs()
    if not runs:
        st.error("No run found. Add runs/<run_id>/verdicts.jsonl.")
        st.stop()
    folder = st.sidebar.selectbox(
        "Run", runs, format_func=lambda p: "SAMPLE (fake data)" if p == SAMPLE_DIR else p.name)
    df, summary, fixes, problems = load_run(folder)
    if df.empty:
        st.error("verdicts.jsonl has no readable rows.")
        st.stop()

    if summary.get("sample") or df["repro_id"].str.startswith("SAMPLE").any():
        st.warning("SAMPLE DATA. Every answer and number on this page is made up for building the "
                   "dashboard. Do not use it in slides or the video.")
    for p in problems:
        st.warning(p)

    # Cross-check: the scorer's totals must match what we count from verdicts.jsonl.
    mine, theirs = score(df), summary.get("overall", {})
    differs = [k for k in ("responses", "cited", "broken") if k in theirs and theirs[k] != mine[k]]
    if differs:
        st.error("summary.json does not match verdicts.jsonl for: " + ", ".join(
            f"{k} ({theirs[k]} vs {mine[k]})" for k in differs))

    side = st.sidebar
    side.markdown(f"**Run ID:** {summary.get('run_id', folder.name)}  \n"
                  f"**Date:** {summary.get('created_at', 'not recorded')}  \n"
                  f"**Dataset:** {summary.get('dataset_version', 'not recorded')}")
    side.caption("LawLag is an evaluation tool and gives no legal advice. Please consult a lawyer. "
                 "Mapping tables are a reference: a corresponding section is not always the same "
                 "offence, and old cases can still fall under the old laws.")

    # One filter row; it applies to every tab. Empty means "all".
    for col, field in zip(st.columns(4), ["model", "topic", "language", "mutation"]):
        picked = col.multiselect(field.capitalize(), sorted(df[field].unique()), placeholder="All")
        if picked:
            df = df[df[field].isin(picked)]
    if df.empty:
        st.info("Nothing matches these filters.")
        st.stop()

    cites = explode_citations(df)
    tabs = st.tabs(["Overview", "Failure inspector", "Temporal probe",
                    "Fingerprint & confidence", "Fix & retest"])
    with tabs[0]:
        view_overview(df, cites)
    with tabs[1]:
        view_inspector(df)
    with tabs[2]:
        view_temporal(df)
    with tabs[3]:
        view_fingerprint(df, cites)
    with tabs[4]:
        view_fixes(df, fixes)


main()
