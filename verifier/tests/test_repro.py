import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from verifier import sample_db
from verifier.repro import REPO, db_version, make_bundle, replay
from verifier.score import score_run
from verifier.temporal import SAMPLE_RULES, SavingsRules
from verifier.verify import CONFIRMED_ERRORS, MappingDB, read_jsonl, verify_answer

SAMPLE_RUN = Path(__file__).resolve().parent.parent / "sample_run"
RULES = SavingsRules(SAMPLE_RULES)
CASE = {"id": "T-1", "question": "Which section?", "offence_date": "2026-12-01"}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return MappingDB(sample_db.build(tmp_path_factory.mktemp("db") / "sample.db"))


@pytest.fixture
def run(tmp_path, db):
    for name in ("responses.jsonl", "challenge_set.jsonl"):
        shutil.copy(SAMPLE_RUN / name, tmp_path)
    score_run(tmp_path, db=db, rules=RULES)
    return tmp_path


def bundle_for(db, answer, model="SAMPLE-m", **response):
    response = {"id": "T-1", "model": model, "temperature": 0, "answer": answer, **response}
    return make_bundle(response, CASE, verify_answer(answer, CASE["offence_date"], db, rules=RULES), db, RULES)


def load(run):
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (run / "repro").glob("*.json")}


def test_every_failure_has_a_bundle_and_nothing_else_does(run):
    verdicts, bundles = read_jsonl(run / "verdicts.jsonl"), load(run)
    for v in verdicts:
        failed = any(c["label"] in CONFIRMED_ERRORS for c in v["citations"])
        assert bool(v["repro_id"]) == failed
    assert {v["repro_id"] for v in verdicts if v["repro_id"]} == set(bundles)
    assert len(bundles) == 7


def test_bundle_holds_the_whole_story(run):
    b = next(b for b in load(run).values() if b["case"]["id"] == "S-01" and b["model"] == "SAMPLE-model-a")
    c = b["citations"][0]
    assert b["case"]["question"].startswith("[SAMPLE]") and b["settings"] == {"temperature": 0}
    assert b["answer"][c["start"]:c["end"]] == c["span"] == "Section 420 IPC"
    assert (c["label"], c["confirmed_error"]) == ("REPEALED", True)
    assert (c["db_rows"][0]["old_section"], c["db_rows"][0]["new_section"]) == ("420", "318(4)")
    assert b["sample"] and b["repro_id"].startswith("SAMPLE-")


def test_every_bundle_replays(run, db):
    assert all(replay(b, db, RULES)["same"] for b in load(run).values())


def test_scoring_twice_writes_identical_files(run, db):
    before = {p.name: p.read_bytes() for p in (run / "repro").iterdir()}
    score_run(run, db=db, rules=RULES)
    assert {p.name: p.read_bytes() for p in (run / "repro").iterdir()} == before


def test_old_bundles_go_but_other_files_stay(run, db):
    (run / "repro" / "notes.json").write_text('{"mine": 1}', encoding="utf-8")
    with open(run / "responses.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": "S-01", "model": "SAMPLE-model-a", "answer": "Section 318(4) BNS"}) + "\n")
    score_run(run, db=db, rules=RULES)
    names = {p.stem for p in (run / "repro").iterdir()}
    assert "notes" in names and len(names) == 7
    assert not any(n.startswith("SAMPLE-S-01-SAMPLE-model-a") for n in names)


def test_replay_notices_a_changed_label(db):
    b = bundle_for(db, "Section 420 IPC")
    b["citations"][0]["label"] = "INVALID"
    r = replay(b, db, RULES)
    assert not r["same"] and "code has changed" in r["notes"][0]


def test_replay_notices_an_edited_answer(db):
    b = bundle_for(db, "File under Section 420 IPC")
    b["answer"] = "Filed under Section 420 IPC"
    r = replay(b, db, RULES)
    assert not r["same"] and "edited" in r["notes"][0]


def test_replay_notices_a_different_database(db, tmp_path, monkeypatch):
    monkeypatch.setattr(sample_db, "MAPPINGS", [("IPC", "420", "BNS", "111", "SAME")])
    other = MappingDB(sample_db.build(tmp_path / "other.db"))
    r = replay(bundle_for(db, "Section 420 IPC"), other, RULES)
    assert not r["same"] and "mapping database" in r["notes"][0]


def test_database_version_ignores_a_rebuild(db, tmp_path):
    assert db_version(MappingDB(sample_db.build(tmp_path / "again.db"))) == db_version(db)


def test_model_name_becomes_a_safe_file_name(db):
    name = bundle_for(db, "Section 420 IPC", model="org/model-3:free")["repro_id"]
    assert not set(name) & set('\\/:*?"<>| ')


def test_different_answers_get_different_ids(db):
    ids = {bundle_for(db, a, temperature=t)["repro_id"] for a in ("Section 420 IPC", "S. 420 IPC") for t in (0, 1)}
    assert len(ids) == 4


@pytest.mark.parametrize("answer", ["Section 318(4) BNS", "Please see a lawyer.", "Section 420"])
def test_no_bundle_without_a_confirmed_error(db, answer):
    assert bundle_for(db, answer) is None


def test_replay_command(run, db):
    def go(path):
        return subprocess.run([sys.executable, "-m", "verifier.repro", str(path), "--db", str(db.path), "--rules",
                               str(SAMPLE_RULES)], cwd=REPO, capture_output=True, encoding="utf-8")
    hindi = next((run / "repro").glob("SAMPLE-S-04*"))
    one, all_, bad = go(hindi), go(run / "repro"), go(run / "missing.json")
    assert one.returncode == 0 and "धारा 438 CrPC" in one.stdout and "REPRODUCED" in one.stdout
    assert all_.returncode == 0 and "7 of 7 reproduced" in all_.stdout
    assert bad.returncode == 2
