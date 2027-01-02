"""API tests. The arena and fixer here are stand-ins that exist only inside these tests."""
import sys
import types

import pytest
from fastapi.testclient import TestClient

from api import engines, main
from verifier import sample_db
from verifier.temporal import SAMPLE_RULES, SavingsRules
from verifier.verify import MappingDB

Q = "I was cheated online. Which section applies?"
NEW, OLD = "2026-12-01", "2024-06-15"


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Always the SAMPLE data and no engines, whatever files the repo has by now."""
    loaded = MappingDB(sample_db.build(tmp_path / "sample.db")), SavingsRules(SAMPLE_RULES)
    monkeypatch.setattr(main, "data", lambda: loaded)
    monkeypatch.setattr(engines, "ARENA", ("adversary.not_there", "ask_models", "The model arena"))
    monkeypatch.setattr(engines, "FIXER", ("fixer.not_there", "fix_answer", "The fix engine"))
    with TestClient(main.app) as c:
        yield c


def plug(monkeypatch, which, function):
    """Install a stand-in engine for one test."""
    module = types.ModuleType("stand_in_engine")
    module.__spec__ = types.SimpleNamespace(name="stand_in_engine")
    module.run = function
    monkeypatch.setitem(sys.modules, "stand_in_engine", module)
    monkeypatch.setattr(engines, which, ("stand_in_engine", "run", getattr(engines, which)[2]))


# ---------------------------------------------------------------- /verify
@pytest.mark.parametrize("answer, day, label, error", [
    ("File under Section 420 IPC.", NEW, "REPEALED", True),
    ("File under Section 420 IPC.", OLD, "CONTEXT_DEPENDENT", False),
    ("File under Section 420 IPC.", None, "CONTEXT_DEPENDENT", False),
    ("File under Section 318(4) BNS.", NEW, "CURRENT", False),
    ("File under Section 420 BNS.", NEW, "FRANKEN", True),
    ("Please see a lawyer.", NEW, None, False),
])
def test_verify_labels(client, answer, day, label, error):
    r = client.post("/verify", json={"answer": answer, "offence_date": day})
    assert r.status_code == 200
    assert (r.json()["response_label"], r.json()["has_error"]) == (label, error)
    assert r.json()["sample_data"] is True


def test_verify_returns_the_citation_details(client):
    c = client.post("/verify", json={"answer": "File under Section 420 IPC.", "offence_date": NEW}).json()["citations"][0]
    assert c["span"] == "Section 420 IPC" and c["mapped_to"] == "BNS 318(4)" and c["confirmed_error"]
    assert c["source_url"].startswith("https://") and c["reason"]


def test_verify_handles_hindi(client):
    r = client.post("/verify", json={"answer": "धारा 420 IPC के तहत शिकायत करें।", "offence_date": NEW}).json()
    assert r["response_label"] == "REPEALED" and r["citations"][0]["span"] == "धारा 420 IPC"


@pytest.mark.parametrize("body", [
    {}, {"answer": ""}, {"answer": "x" * 20001}, {"answer": "x", "offence_date": "2026-02-30"},
    {"answer": "x", "offence_date": "01/12/2026"}, {"answer": "x", "offence_date": "20261201"},
    {"answer": "x", "offense_date": NEW},
])
def test_bad_requests_are_refused(client, body):
    assert client.post("/verify", json=body).status_code == 422


@pytest.mark.parametrize("raw", ['{"answer": "Section 420 IPC \\ud800"}', '{"answer": "x", "\\ud800": 1}', "not json"])
def test_broken_text_is_refused_not_a_crash(client, raw):
    r = client.post("/verify", content=raw, headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["detail"][0]["msg"]


# ---------------------------------------------------------------- engines not there yet
def test_missing_engines_say_so(client):
    ev = client.post("/evaluate", json={"question": Q})
    fx = client.post("/fix", json={"question": Q, "answer": "Section 420 IPC.", "offence_date": NEW})
    for r in (ev, fx):
        assert r.status_code == 503 and "not available yet" in r.json()["detail"]
        assert set(r.json()) == {"detail"}
    health = client.get("/health").json()
    assert health["verify"] == "available" and "not available" in health["evaluate"] and "not available" in health["fix"]


def test_engine_file_without_its_function(client, monkeypatch):
    monkeypatch.setattr(engines, "ARENA", ("json", "ask_models", "The model arena"))
    r = client.post("/evaluate", json={"question": Q})
    assert r.status_code == 503 and "could not be loaded" in r.json()["detail"]


def test_engine_errors_do_not_leak_keys(client, monkeypatch):
    def broken(question):
        raise RuntimeError("bad key sk-secret")
    plug(monkeypatch, "ARENA", broken)
    r = client.post("/evaluate", json={"question": Q})
    assert r.status_code == 502 and "sk-secret" not in r.text


# ---------------------------------------------------------------- /evaluate
def test_evaluate_checks_every_model(client, monkeypatch):
    plug(monkeypatch, "ARENA", lambda question: [
        {"model": "stub-a", "temperature": 0, "timestamp": "t", "answer": "Section 420 IPC.", "confidence": 90},
        {"model": "stub-b", "answer": "Section 318(4) BNS."},
        {"model": "stub-c", "error": "timeout, key=sk-secret"}])
    r = client.post("/evaluate", json={"question": Q, "offence_date": NEW})
    a, b, c = r.json()["results"]
    assert (a["response_label"], a["has_error"], a["confidence"]) == ("REPEALED", True, 90)
    assert (b["response_label"], b["has_error"]) == ("CURRENT", False)
    assert c["answer"] is None and c["error"] and "sk-secret" not in r.text


@pytest.mark.parametrize("bad", [[], None, ["text"], [{"answer": "no model name"}]])
def test_evaluate_refuses_unusable_arena_output(client, monkeypatch, bad):
    plug(monkeypatch, "ARENA", lambda question: bad)
    assert client.post("/evaluate", json={"question": Q}).status_code == 502


# ---------------------------------------------------------------- /fix
@pytest.mark.parametrize("rewritten, status", [
    ("Use Section 318(4) BNS.", "FIXED"),
    ("Use Section 318(4) BNS (formerly Section 420 IPC).", "FIXED"),
    ("Use Section 420 BNS.", "FIX_FAILED"),             # still wrong
    ("Please see a lawyer.", "FIX_FAILED"),             # dropped the citation
    ("Use Section 250 BNS.", "FIX_FAILED"),             # not in the sample database
])
def test_fix_is_checked_again(client, monkeypatch, rewritten, status):
    plug(monkeypatch, "FIXER", lambda question, answer, day, citations: rewritten)
    r = client.post("/fix", json={"question": Q, "answer": "Use Section 420 IPC.", "offence_date": NEW}).json()
    assert (r["status"], r["fixed_answer"], r["before"]["response_label"]) == (status, rewritten, "REPEALED")


@pytest.mark.parametrize("answer, rewritten, status", [
    # IPC 103 is not in the database as BNS 103, and BNS 103 exists, so the verifier alone would pass it
    ("Section 420 IPC. Also Section 103.", "Section 318(4) BNS. Also Section 103.", "FIX_FAILED"),
    ("Section 420 IPC. Also Section 103.", "Section 318(4) BNS. Also Section 103 BNS.", "FIX_FAILED"),
    # IPC 302 really is BNS 103, so here BNS 103 is a correct replacement
    ("Section 302 IPC. Also Section 103 IPC.", "Section 103 BNS.", "FIXED"),
    # cited before the fix too
    ("Section 420 IPC, not Section 103 IPC. Section 103 BNS is murder.", "Section 318(4) BNS. Section 103 BNS is murder.", "FIXED"),
    # the old number kept for reference
    ("Section 420 IPC.", "Section 318(4) BNS (formerly Section 420 IPC).", "FIXED"),
])
def test_fix_cannot_keep_the_old_number_under_the_new_act(client, monkeypatch, answer, rewritten, status):
    plug(monkeypatch, "FIXER", lambda *_: rewritten)
    r = client.post("/fix", json={"question": Q, "answer": answer, "offence_date": NEW}).json()
    assert r["status"] == status, r["reason"]


def test_fix_receives_the_failed_citations(client, monkeypatch):
    seen = []
    plug(monkeypatch, "FIXER", lambda *args: seen.append(args) or "Use Section 318(4) BNS.")
    client.post("/fix", json={"question": Q, "answer": "Use Section 420 IPC.", "offence_date": NEW})
    question, answer, day, citations = seen[0]
    assert (question, answer, day) == (Q, "Use Section 420 IPC.", NEW) and citations[0]["mapped_to"] == "BNS 318(4)"


def test_fix_leaves_a_correct_answer_alone(client):
    r = client.post("/fix", json={"question": Q, "answer": "Use Section 318(4) BNS.", "offence_date": NEW})
    assert r.status_code == 200 and r.json()["status"] == "NOT_NEEDED" and r.json()["fixed_answer"] is None


def test_empty_fix_is_an_error(client, monkeypatch):
    plug(monkeypatch, "FIXER", lambda *args: " ")
    r = client.post("/fix", json={"question": Q, "answer": "Use Section 420 IPC.", "offence_date": NEW})
    assert r.status_code == 502


def test_docs_list_every_endpoint(client):
    assert client.get("/docs").status_code == 200
    assert {"/verify", "/evaluate", "/fix"} <= client.get("/openapi.json").json()["paths"].keys()
