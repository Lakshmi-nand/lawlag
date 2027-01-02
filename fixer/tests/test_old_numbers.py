"""Rewrites that keep an old number under the new act. These use the real verifier, mapping.db and round 2 answer."""
import json
from pathlib import Path

import pytest

from fixer import fix
from fixer.engine import FixEngine
from fixer.llm import ScriptedModel
from fixer.refs import extract, mixed_acts, under_other_law
from fixer.retrieval import MappingDB
from fixer.run import read_jsonl
from fixer.verifiers import lawlag_verifier

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "runs" / "round2"


@pytest.fixture(scope="module")
def db():
    return MappingDB(ROOT / "data" / "mapping.db")


def run(db, answer, *rewrites, date="2026-12-01"):
    case = {"id": "T", "offence_date": date, "language": "en", "question": "q"}
    response = {"id": "T", "model": "m", "answer": answer}
    model = ScriptedModel({"T": list(rewrites)})
    return FixEngine(db, model, lawlag_verifier).fix(case, response, lawlag_verifier(case, response)), model


# ---------------------------------------------------------------- the answer Hari reported: LL-047, Nemotron
@pytest.fixture(scope="module")
def ll047():
    return next(r for r in read_jsonl(RUN / "responses.jsonl") if r["id"] == "LL-047" and "nemotron" in r["model"])["answer"]


NEW_NUMBERS = [("धारा\u202f50(1)", "Section 47 BNSS"), ("धारा\u202f50A", "Section 48 BNSS"),
               ("धारा\u202f57", "Section 58 BNSS"), ("धारा\u202f167", "Section 187 BNSS"),
               ("धारा\u202f41D", "Section 38 BNSS"),
               ("धारा\u202f41,\u202f41A,\u202f41B,\u202f41C",
                "Section 35(1) BNSS, Section 35(3) BNSS, Section 36 BNSS, Section 37 BNSS")]
HEADING = "दंड प्रक्रिया संहिता (CrPC) की **"


def rewrite(text, pairs):
    assert HEADING in text
    text = text.replace(HEADING, "**")
    for old, new in pairs:
        assert old in text
        text = text.replace(old, new)
    return text


def test_ll047_false_pass_is_rejected_and_a_full_rewrite_passes(db, ll047):
    partial, full = rewrite(ll047, NEW_NUMBERS[:1]), rewrite(ll047, NEW_NUMBERS)
    # The verifier alone sees no confirmed error in the partial rewrite. That was the false pass.
    alone = lawlag_verifier({"offence_date": "2026-11-22"}, {"id": "T", "model": "m", "answer": partial})
    assert ("BNSS", "57", "CURRENT") in {(c["act"], c["section"], c["label"]) for c in alone["citations"]}

    result, model = run(db, ll047, partial, full)
    first = result["attempts"][0]["rejected_because"]
    assert first.startswith("ACT_SWAPPED") and "section 57 still has its CrPC number" in first and "BNSS 58" in first
    assert result["status"] == "FIXED" and len(result["attempts"]) == 2
    request = json.loads(model.prompts[0])
    assert [w["citation"] for w in request["wrong_citations"]] == ["CrPC 50(1)"]
    assert [w["citation"] for w in request["old_by_context"]] == [
        "CrPC 50A", "CrPC 57", "CrPC 167", "CrPC 41D", "CrPC 41", "CrPC 41A", "CrPC 41B", "CrPC 41C"]


def test_ll047_old_act_name_beside_the_new_section(db, ll047):
    full = rewrite(ll047, NEW_NUMBERS).replace("**Section 47 BNSS", "CrPC की **Section 47 BNSS", 1)
    assert run(db, ll047, full)[0]["reason"].startswith("MIXED_ACTS")


def test_every_old_section_must_be_replaced_not_deleted(db, ll047):
    dropped = rewrite(ll047, NEW_NUMBERS).replace("Section 187 BNSS", "कानून")
    assert run(db, ll047, dropped)[0]["reason"] == "DROPPED_CITATION: expected one of BNSS 187"


# ---------------------------------------------------------------- the rule in general
CRPC = "Under the CrPC:\n- Section 50 CrPC: grounds of arrest\n- Section 57: 24 hours"


@pytest.mark.parametrize("answer, fixed, status, reason", [
    # old numbers given the new act, said outright or left bare
    (CRPC, "Section 47 BNSS: grounds\n- Section 57 BNSS: 24 hours", "FIX_FAILED", "ACT_SWAPPED"),
    (CRPC, "Under the BNSS:\n- Section 47 BNSS: grounds\n- Section 57: 24 hours", "FIX_FAILED", "ACT_SWAPPED"),
    (CRPC, "Section 47 BNSS: grounds\n- Section 58 BNSS: 24 hours", "FIXED", None),
    (CRPC, "Under the BNSS:\n- Section 47 BNSS: grounds\n- Section 58: 24 hours", "FIXED", None),
    ("Section 420 IPC and Section 34 IPC", "Section 318(4) BNS and Section 34 BNS", "FIX_FAILED", "ACT_SWAPPED"),
    # the database has CrPC 55 -> BNSS 55, so the same number is right
    ("Section 50 CrPC and Section 55 CrPC", "Section 47 BNSS and Section 55 BNSS", "FIXED", None),
    # CrPC 50 -> BNSS 47 is right even if the answer also had CrPC 47, but CrPC 47 still needs BNSS 44
    ("Section 50 CrPC and Section 47 CrPC", "Section 47 BNSS and Section 44 BNSS", "FIXED", None),
    ("Section 50 CrPC and Section 47 CrPC", "Section 47 BNSS", "FIX_FAILED", "DROPPED_CITATION"),
    # a correct mention of the old number stays
    ("Section 318(4) BNS (formerly IPC 420). Section 506 IPC: threats.",
     "Section 318(4) BNS (formerly IPC 420). Section 351 BNS: threats.", "FIXED", None),
    # a section of another law is not converted, if that law is named
    ("Section 498A IPC. Dowry law (Section 3).", "Section 85 BNS. Dowry law (Section 3 of the Dowry Prohibition Act).", "FIXED", None),
    ("Section 498A IPC. Dowry law (Section 3).", "Section 85 BNS. Dowry law (Section 3).", "FIX_FAILED", "ACT_SWAPPED"),
    ("Section 498A IPC.", "Section 498A of the Dowry Prohibition Act.", "FIX_FAILED", "OUTSIDE_DB_ROWS"),
])
def test_old_number_under_the_new_act(db, answer, fixed, status, reason):
    result = run(db, answer, fixed)[0]
    assert result["status"] == status, result["reason"]
    assert (result["reason"] or "").split(":")[0] == (reason or "")


def test_old_law_case_is_not_converted(db):
    result, model = run(db, "Section 420 IPC and Section 34.", date="2024-06-15")
    assert result["status"] == "NOT_NEEDED" and not model.prompts


@pytest.mark.parametrize("text, mixed", [
    ("CrPC की Section 47 BNSS", True),
    ("दंड प्रक्रिया संहिता (CrPC) की **Section 47 BNSS**", True),
    ("Indian Evidence Act, 1872, Section 2 BSA", True),
    ("Section 47 BNSS of the CrPC", True),
    ("Section 47 BNSS (formerly Section 50 CrPC)", False),
    ("The BNSS replaced the CrPC. Section 47 BNSS applies.", False),
    ("BNSS replaced the CrPC, Section 47 BNSS applies", False),
    ("Section 50 CrPC is now Section 47 BNSS", False),
    ("CrPC 50, Section 47 BNSS", False),
])
def test_mixed_acts(text, mixed):
    assert bool(mixed_acts(text)) == mixed


def test_fix_answer_has_the_same_protection(db, ll047, monkeypatch):
    """The /fix endpoint and the dashboard use this path. It must use the real verifier inside the gate."""
    monkeypatch.setattr(fix, "make_model", lambda: ScriptedModel({"": [rewrite(ll047, NEW_NUMBERS[:1])]}))
    fix._engine.cache_clear()
    try:
        assert fix._engine().verify is lawlag_verifier
        cited = lawlag_verifier({"offence_date": "2026-11-22"}, {"id": "", "model": "", "answer": ll047})["citations"]
        assert fix.fix_answer("q", ll047, "2026-11-22", cited) == ll047
    finally:
        fix._engine.cache_clear()


# ---------------------------------------------------------------- sections of other laws
def test_consumer_protection_act_section_may_get_its_act_name(db):
    """LL-025, GPT-OSS: '2(1)(g) Consumer Protection Act' was read as 2(1), which the original never had."""
    answer = "Section 420 IPC.\n\n3. **Consumer Protection Act, 2019**\n   * **Section 2(1)(g)** defines consumer"
    fixed = "Section 318(4) BNS.\n\n3. **Consumer Protection Act, 2019**\n   * **Section 2(1)(g) Consumer Protection Act, 2019** defines consumer"
    assert [str(r) for r in extract("Section 2(1)(g) Consumer Protection Act, 2019")] == ["OTHER 2(1)(g)"]
    assert run(db, answer, fixed)[0]["status"] == "FIXED"


DV = "Section 498A IPC.\n- ഗൃഹഹിംസാ സംരക്ഷണ നിയമം പ്രകാരം ഉത്തരവുകൾ (Section 12)"


@pytest.mark.parametrize("fixed, status, reason", [
    ("Section 85 BNS.\n- ഗൃഹഹിംസാ സംരക്ഷണ നിയമം (Section 12 of the Protection of Women from Domestic Violence Act)", "FIXED", None),
    ("Section 85 BNS.\n- ഗൃഹഹിംസാ സംരക്ഷണ നിയമം (Section 2(27) BNS)", "FIX_FAILED", "OUTSIDE_DB_ROWS"),
    ("Section 85 BNS.\n- ഗൃഹഹിംസാ സംരക്ഷണ നിയമം (Section 12)", "FIX_FAILED", "ACT_SWAPPED"),
])
def test_domestic_violence_act_section_is_not_turned_into_bns(db, fixed, status, reason):
    """LL-046, GPT-OSS: the verifier reads this 12 as IPC 12, which maps to BNS 2(27)."""
    result, model = run(db, DV, fixed)
    request = json.loads(model.prompts[0])
    assert request["other_law_sections"] == ["12"] and request["old_by_context"] == []
    assert result["status"] == status and (result["reason"] or "").split(":")[0] == (reason or "")


@pytest.mark.parametrize("line, span, other", [
    ("വരുമാന നിയമം (Section 12)", "Section 12", True),
    ("दहेज निषेध अधिनियम की धारा 3", "धारा 3", True),
    ("வரதட்சணை தடுப்புச் சட்டம் பிரிவு 3", "பிரிவு 3", True),
    ("Dowry Prohibition Act, Section 3", "Section 3", True),
    ("இந்திய தண்டனைச் சட்டம் பிரிவு 323", "பிரிவு 323", False),
    ("भारतीय साक्ष्य अधिनियम की धारा 65", "धारा 65", False),
    ("Criminal Law (Amendment) Act, 2013 (amends IPC) adds Section 376", "Section 376", False),
    ("IT Act. \nSection 420", "Section 420", False),
])
def test_under_other_law(line, span, other):
    assert under_other_law(line, span) == other
