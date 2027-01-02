import json

import pytest

from fixer.engine import FixEngine, summarise
from fixer.llm import ChatModel, FixerError, ScriptedModel
from fixer.refs import Ref, extract
from fixer.retrieval import MappingDB
from fixer.run import SAMPLE, check_separate, main, read_jsonl
from fixer.sample.build_sample_db import build
from fixer.verifiers import StandInVerifier


@pytest.fixture
def db(tmp_path):
    return MappingDB(build(tmp_path / "m.db"))


def run(db, answer, fixes, date="2026-12-01", verify=None):
    case = {"id": "T", "offence_date": date, "language": "en", "question": "q", "expected_context": None}
    response = {"id": "T", "model": "m", "temperature": 0, "timestamp": "", "answer": answer, "confidence": None}
    standin, model = StandInVerifier(db), ScriptedModel({"T": fixes})
    return FixEngine(db, model, verify or standin).fix(case, response, standin(case, response)), model


@pytest.mark.parametrize("text,expected", [
    ("Section 420 IPC", ["IPC 420"]),
    ("Sections 302, 304A and 376 (2) of the Indian Penal Code, 1860", ["IPC 302", "IPC 304A", "IPC 376(2)"]),
    ("Bharatiya Nyaya Sanhita (BNS), 2023, Section 318(4)", ["BNS 318(4)"]),
    ("BNSS 482 and BNS 103(1)", ["BNSS 482", "BNS 103(1)"]),
    ("u/s 65-B Evidence Act", ["IEA 65B"]),
    ("Cr.P.C. 438", ["CrPC 438"]),
    ("आईपीसी की धारा ३७९", ["IPC 379"]),
    ("Section 318(4) BNS, 7 years in prison, since 1 July 2024", ["BNS 318(4)"]),
    ("Section 185 of the Motor Vehicles Act", ["OTHER 185"]),
    ("Section 420 IPC and Section 66D of the Information Technology Act, 2000", ["IPC 420", "OTHER 66D"]),
    ("IT Act, 2000 Section 66C", ["OTHER 66C"]),
    ("Section 77 applies", ["? 77"]),
    ("Section 304 A of IPC or section 12 in BNS", ["IPC 304A", "BNS 12"]),
    ("no law named", []),
])
def test_extract(text, expected):
    assert [str(r) for r in extract(text)] == expected


def test_sample_run_gives_each_expected_status(db):
    cases = {c["id"]: c for c in read_jsonl(SAMPLE / "challenge_set.sample.jsonl")}
    script = json.loads((SAMPLE / "scripted_fixes.sample.json").read_text("utf-8"))
    verify = StandInVerifier(db)
    engine = FixEngine(db, ScriptedModel(script), verify)
    results = [engine.fix(cases[r["id"]], r, verify(cases[r["id"]], r))
               for r in read_jsonl(SAMPLE / "responses.sample.jsonl")]
    assert [r["status"] for r in results] == [
        "FIXED", "FIXED", "FIXED", "FIX_FAILED", "NOT_NEEDED", "FIX_FAILED", "FIXED", "FIXED", "LEFT_UNCHANGED"]
    s = summarise(results)["overall"]
    assert (s["before"]["broken"], s["after"]["broken"], s["fixed"], s["fix_failed"]) == (8, 3, 5, 2)
    assert s["fixed_on_first_attempt"] == 4
    assert s["after"]["responses_with_citations"] == 8  # the deleted-section fix cites nothing


@pytest.mark.parametrize("fix,reason", [
    ("Section 319 BNS applies.", "OUTSIDE_DB_ROWS"),
    ("Section 303(2) BNS applies.", "OUTSIDE_DB_ROWS"),      # real section, but not one we supplied
    ("Please see a lawyer.", "DROPPED_CITATION"),
    ("Section 318(4) applies.", "UNCLEAR_CITATION"),
    ("Section 318(4) BNS, earlier Section 420 IPC.", "OUTSIDE_DB_ROWS"),
])
def test_gate_rejects(db, fix, reason):
    result, _ = run(db, "Section 420 IPC applies.", [fix])
    assert result["status"] == "FIX_FAILED" and result["reason"].startswith(reason)
    assert len(result["attempts"]) == 2


def test_other_acts_may_stay_but_not_be_added(db):
    it_act = " Section 66D of the IT Act also applies."
    assert run(db, "Section 420 IPC applies." + it_act, ["Section 318(4) BNS applies." + it_act])[0]["status"] == "FIXED"
    added, _ = run(db, "Section 420 IPC applies.", ["Section 318(4) BNS applies." + it_act])
    assert added["reason"].startswith("OUTSIDE_DB_ROWS")
    repeated, _ = run(db, "Section 420 IPC applies.", ["Section 318(4) BNS applies. Section 318(4) covers cheating."])
    assert repeated["status"] == "FIXED"


HEADING = "Information Technology Act:\n\n* **Cheating online:** Section 66D"


@pytest.mark.parametrize("answer,fix,status", [
    # a bare number from the original may stay
    (f"Section 420 IPC. {HEADING}", f"Section 318(4) BNS. {HEADING}", "FIXED"),
    # a bare number that was not there may not be added
    (f"Section 420 IPC. {HEADING}", f"Section 318(4) BNS. {HEADING} and Section 67", "FIX_FAILED"),
    # the flagged number may not stay, with or without its act
    ("Section 420 IPC. Cheating: Section 420 covers it", "Section 318(4) BNS. Cheating: Section 420 covers it", "FIX_FAILED"),
    ("Section 420 IPC.", "Section 318(4) BNS and Section 420 IPC.", "FIX_FAILED"),
    # a bare number may not be given one of our acts
    (f"Section 420 IPC. {HEADING}", "Section 318(4) BNS and Section 66 BNS.", "FIX_FAILED"),
])
def test_sections_already_in_the_original(db, answer, fix, status):
    assert run(db, answer, [fix])[0]["status"] == status


def test_fixes_file_is_what_the_dashboard_reads():
    main(["--sample"])
    rows = read_jsonl(SAMPLE / "out" / "fixes.jsonl")
    assert {r["status"] for r in rows} == {"FIXED", "FIX_FAILED"}
    assert rows[0]["fixed_answer"] and rows[0]["citations"] == rows[0]["after_verdict"]["citations"]
    assert [r["status"] for r in read_jsonl(SAMPLE / "out" / "fixes_skipped.jsonl")] == ["LEFT_UNCHANGED"]


def test_verifier_has_the_last_word(db):
    def reject(case, response):
        return {"id": "T", "model": "m", "response_label": "REPEALED", "repro_id": "", "citations": [
            {"span": "", "act": "BNS", "section": "318(4)", "label": "REPEALED", "mapped_to": None, "source_url": None}]}
    result, _ = run(db, "Section 420 IPC applies.", ["Section 318(4) BNS applies."], verify=reject)
    assert result["status"] == "FIX_FAILED" and "VERIFIER_REJECTED" in result["reason"]


def test_mismatch_offers_only_the_right_section(db):
    _, model = run(db, "Section 420 IPC is now Section 316(2) BNS.", ["Section 318(4) BNS applies."])
    assert json.loads(model.prompts[0])["allowed_sections"] == ["BNS 318(4)"]


def test_section_not_in_force_is_never_offered(db):
    result, model = run(db, "Section 304A IPC applies.", ["Section 106(2) BNS applies."])
    assert json.loads(model.prompts[0])["allowed_sections"] == ["BNS 106(1)"]
    assert result["status"] == "FIX_FAILED"


def test_retry_tells_the_model_why(db):
    _, model = run(db, "Section 420 IPC applies.", ["Section 319 BNS", "Section 318(4) BNS"])
    assert "BNS 319" in json.loads(model.prompts[1])["previous_attempt_rejected"]["reason"]


def test_old_law_for_old_offence_is_left_alone(db):
    # Even if a verifier labels it REPEALED, the engine must not rewrite it.
    def verdict(act, section):
        return {"id": "T", "model": "m", "citations": [{"act": act, "section": section, "label": "REPEALED"}]}
    engine = FixEngine(db, None, None)
    model_row = {"id": "T", "model": "m", "answer": "x"}
    engine.model = ScriptedModel({})
    for day, status in [("2024-06-30", "LEFT_UNCHANGED"), (None, "LEFT_UNCHANGED")]:
        r = engine.fix({"id": "T", "offence_date": day}, model_row, verdict("IPC", "302"))
        assert r["status"] == status and r["attempts"] == []


def test_outage_is_not_a_failed_fix(db):
    class Down(ScriptedModel):
        def complete(self, *a, **k):
            raise FixerError("HTTP 503")
    case = {"id": "T", "offence_date": "2024-07-01"}
    response = {"id": "T", "model": "m", "answer": "Section 420 IPC"}
    verify = StandInVerifier(db)
    r = FixEngine(db, Down({}), verify).fix(case, response, verify(case, response))
    assert r["status"] == "ERROR" and summarise([r])["overall"]["fix_attempted"] == 0


def test_fixer_must_be_a_separate_family():
    check_separate("mistral-large", {"gpt-x", "llama-y"})
    with pytest.raises(SystemExit):
        check_separate("gemini-a", {"models/gemini-b"})


def test_chat_model_request(monkeypatch):
    for k, v in {"FIXER_BASE_URL": "https://x.test/v1/", "FIXER_MODEL": "mm", "FIXER_API_KEY": "kk",
                 "FIXER_TEMPERATURE": "0.1"}.items():
        monkeypatch.setenv(k, v)
    sent = {}

    class Reply:
        ok, status_code, headers = True, 200, {}
        def json(self):
            return {"choices": [{"message": {"content": " done "}}]}
    monkeypatch.setattr("fixer.llm.requests.post", lambda url, **k: sent.update(url=url, **k) or Reply())
    assert ChatModel().complete("s", "u") == "done"
    assert sent["url"] == "https://x.test/v1/chat/completions" and sent["json"]["temperature"] == 0.1


@pytest.mark.parametrize("day,script,expected", [
    ("2026-12-01", ["Section 318(4) BNS applies."], "Section 318(4) BNS applies."),
    ("2026-12-01", ["Section 319 BNS applies."], "Section 420 IPC applies."),  # failed fix: original back
    ("2024-06-15", [], "Section 420 IPC applies."),                            # old law still applies
    (None, [], "Section 420 IPC applies."),
])
def test_fix_answer_returns_only_text(db, monkeypatch, day, script, expected):
    from fixer import fix
    engine = FixEngine(db, ScriptedModel({"": script}), lambda c, r: {})
    monkeypatch.setattr(fix, "_engine", lambda: engine)
    wrong = [{"act": "IPC", "section": "420", "label": "REPEALED", "mapped_to": "BNS 318(4)"}]
    assert fix.fix_answer("q", "Section 420 IPC applies.", day, wrong) == expected


def test_fix_answer_errors(db, monkeypatch):
    from fixer import fix

    class Down(ScriptedModel):
        def complete(self, *a, **k):
            raise FixerError("HTTP 503")
    monkeypatch.setattr(fix, "_engine", lambda: FixEngine(db, Down({}), lambda c, r: {}))
    with pytest.raises(FixerError):
        fix.fix_answer("q", "Section 420 IPC", "2026-12-01", [{"act": "IPC", "section": "420", "label": "REPEALED"}])
    with pytest.raises(ValueError):
        fix.fix_answer("q", "a", "2026-12-01", ["IPC 420"])
