import json
import shutil
from pathlib import Path

import pytest

from verifier import sample_db
from verifier.score import score, score_run
from verifier.temporal import SAMPLE_RULES, SavingsRules
from verifier.verify import MappingDB, verify_answer

SAMPLE_RUN = Path(__file__).resolve().parent.parent / "sample_run"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return MappingDB(sample_db.build(tmp_path_factory.mktemp("db") / "sample.db"))


@pytest.fixture
def run(tmp_path, db):
    for name in ("responses.jsonl", "challenge_set.jsonl"):
        shutil.copy(SAMPLE_RUN / name, tmp_path)

    def go():
        return json.loads(score_run(tmp_path, db=db, rules=SavingsRules(SAMPLE_RULES)).read_text(encoding="utf-8"))
    go.dir = tmp_path
    return go


def append(path, row):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def test_rates():
    s = score([["REPEALED", "FRANKEN"], ["CURRENT", "UNVERIFIED"], ["CONTEXT_DEPENDENT"], []])
    assert (s["responses"], s["cited"], s["broken"]) == (4, 3, 1)      # two errors in one answer count once
    assert (s["break_rate"], s["citation_coverage"], s["unverified_rate"]) == (0.3333, 0.75, 0.3333)


def test_nothing_cited_gives_null_not_zero():
    assert score([[], []])["break_rate"] is None
    assert score([])["citation_coverage"] is None


def test_sample_run_matches_a_hand_count(run):
    s = run()
    assert (s["overall"]["responses"], s["overall"]["cited"], s["overall"]["broken"]) == (12, 11, 5)
    assert {m[-1]: (x["broken"], x["cited"]) for m, x in s["by_model"].items()} == {"a": (2, 4), "b": (1, 4), "c": (2, 3)}
    assert (s["by_topic"]["theft"]["broken"], s["by_topic"]["theft"]["cited"]) == (2, 5)
    for g in ("by_model", "by_topic", "by_language", "by_mutation"):
        assert sum(x["responses"] for x in s[g].values()) == 12
    assert s["sample"] is True


def test_retried_answer_counts_once(run):
    append(run.dir / "responses.jsonl", {"id": "S-01", "model": "SAMPLE-model-a", "answer": "Section 318(4) BNS"})
    s = run()
    assert (s["overall"]["responses"], s["overall"]["broken"]) == (12, 4)
    assert len((run.dir / "verdicts.jsonl").read_text(encoding="utf-8").splitlines()) == 12


def test_missing_and_empty_answers_are_reported(run):
    append(run.dir / "responses.jsonl", {"id": "S-01", "model": "SAMPLE-model-d", "answer": None})
    s = run()
    assert s["missing_responses"]["SAMPLE-model-d"] == 3
    assert s["empty_answers"] == {"SAMPLE-model-a": 0, "SAMPLE-model-b": 0, "SAMPLE-model-c": 0, "SAMPLE-model-d": 1}


def test_bad_date_names_the_case(run):
    append(run.dir / "challenge_set.jsonl", {"id": "S-99", "offence_date": "June 2024"})
    with pytest.raises(ValueError, match="S-99"):
        run()


def test_false_history_makes_the_whole_response_wrong(db):
    r = verify_answer("Section 318(4) BNS (formerly Section 999 IPC)", "2026-12-01", db, rules=SavingsRules(SAMPLE_RULES))
    assert r["response_label"] == "INVALID"
