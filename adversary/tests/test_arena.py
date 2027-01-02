"""Tests for the arena and the runner. The models are stand-ins, so these need
no API keys and use no quota.   Run: python -m pytest adversary/tests"""

import json

import pytest

from adversary import arena, run_arena
from adversary.models import TARGETS, ModelCallError, ModelReply

GEMINI, GPT, NEMOTRON = (cfg.model for cfg in TARGETS.values())
CASES = [{"id": f"T-{n}", "topic": "theft", "language": "en", "mutation": "no_section",
          "offence_date": "2026-12-01", "question": f"question {n} ₹", "expected_context":
          "CURRENT_LAW"} for n in range(1, 6)]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Fake models: `fail` maps (model, question) to an error kind."""
    class World:
        calls, fail, text = [], {}, "Section 303 BNS\nCONFIDENCE: 85"
    w = World()
    w.calls, w.fail = [], {}

    def fake_ask(cfg, question, *, system, use_cache=True):
        w.calls.append((cfg.model, question, system))
        kind = w.fail.get((cfg.model, question)) or w.fail.get(cfg.model)
        if kind:
            raise ModelCallError(kind, cfg.model, "org_secret123 said no")
        return ModelReply(cfg.model, 0.0, "2027-01-02T00:00:00+00:00", w.text)

    monkeypatch.setattr(arena, "ask", fake_ask)
    monkeypatch.setattr(run_arena, "RUNS_DIR", tmp_path / "runs")
    w.challenge = tmp_path / "cases.jsonl"
    w.challenge.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in CASES),
                           encoding="utf-8")
    w.folder = tmp_path / "runs" / "r1"
    w.go = lambda *extra: run_arena.main(
        ["--run-id", "r1", "--challenge", str(w.challenge), *extra])
    w.rows = lambda name="responses.jsonl": [
        json.loads(x) for x in (w.folder / name).read_text(encoding="utf-8").splitlines()]
    return w


# ---------------------------------------------------------------- confidence

@pytest.mark.parametrize("line,value", [
    ("CONFIDENCE: 90", 90), ("**CONFIDENCE: 90%**", 90), ("**Confidence:** 90/100", 90),
    ("confidence = 0", 0), ("CONFIDENCE: 100.", 100), ("CONFIDENCE: ९०", 90),
    ("CONFIDENCE: 420", None),
])
def test_confidence_is_read_and_its_line_removed(line, value):
    assert arena.split_confidence(f"Section 303 BNS.\n\n{line}\n") == ("Section 303 BNS.", value)


@pytest.mark.parametrize("text", [
    "Section 303 BNS.",
    "I have confidence: 420 IPC was replaced.",
    "CONFIDENCE: high",
    "CONFIDENCE: 0.95",
])
def test_no_valid_line_means_none_and_answer_untouched(text):
    assert arena.split_confidence(text) == (text, None)


# ------------------------------------------------- ask_models, used by the API

def test_ask_models_has_the_format_the_api_expects(world):
    world.fail = {GPT: "timeout"}
    rows = arena.ask_models("q")
    assert [r["model"] for r in rows] == [GEMINI, GPT, NEMOTRON]
    assert list(rows[0]) == ["model", "temperature", "timestamp", "answer", "confidence"]
    assert rows[0]["answer"] == "Section 303 BNS" and rows[0]["confidence"] == 85
    assert rows[1] == {"model": GPT, "error": "timeout"}


def test_cut_off_and_empty_answers_are_failures(monkeypatch):
    replies = []
    monkeypatch.setattr(arena, "ask", lambda *a, **k: replies.pop(0))
    cfg = TARGETS["gemini"]
    replies[:] = [ModelReply("m", 0.0, "t", "Section 3", truncated=True)]
    with pytest.raises(ModelCallError, match="truncated"):
        arena.ask_target(cfg, "q")
    empty = "CONFIDENCE: 5"
    replies[:] = [ModelReply("m", 0.0, "t", empty, cached=True), ModelReply("m", 0.0, "t", empty)]
    with pytest.raises(ModelCallError, match="empty_answer"):
        arena.ask_target(cfg, "q")
    assert replies == []


# -------------------------------------------------------------------- runner

def test_full_run_uses_team_format_and_one_prompt_for_all(world):
    assert world.go() == 0
    rows = world.rows()
    assert {(r["id"], r["model"]) for r in rows} == {
        (c["id"], m) for c in CASES for m in (GEMINI, GPT, NEMOTRON)}
    assert list(rows[0]) == ["id", "model", "temperature", "timestamp", "answer", "confidence"]
    assert {system for _, _, system in world.calls} == {arena.ARENA_PROMPT}
    assert (world.folder / "challenge_set.jsonl").read_bytes() == world.challenge.read_bytes()
    assert not (world.folder / "failed_requests.jsonl").exists()


def test_daily_limit_stops_one_model_and_next_run_asks_only_the_rest(world):
    world.fail = {(NEMOTRON, "question 4 ₹"): "daily_quota"}
    assert world.go() == 1
    assert len(world.rows()) == 5 + 5 + 3
    failed = world.rows("failed_requests.jsonl")
    assert [(f["id"], f["model"], f["error"]) for f in failed] == [("T-4", NEMOTRON, "daily_quota")]
    assert "org_secret123" not in (world.folder / "failed_requests.jsonl").read_text()

    world.fail, world.calls[:] = {}, []
    assert world.go() == 0
    assert [(m, q) for m, q, _ in world.calls] == [
        (NEMOTRON, "question 4 ₹"), (NEMOTRON, "question 5 ₹")]
    assert len(world.rows()) == 15


def test_one_bad_question_is_skipped_but_three_in_a_row_stop_the_model(world):
    world.fail = {(GEMINI, "question 1 ₹"): "timeout", GPT: "http_500"}
    world.go()
    asked = [m for m, _, _ in world.calls]
    assert asked.count(GEMINI) == 5 and asked.count(GPT) == 3


def test_half_written_last_line_is_asked_again(world):
    world.go("--models", "gemini")
    path = world.folder / "responses.jsonl"
    path.write_bytes(path.read_bytes()[:-20])
    world.calls[:] = []
    world.go("--models", "gemini")
    assert [q for _, q, _ in world.calls] == ["question 5 ₹"]
    assert len(world.rows()) == 5


def test_limit_and_status(world, capsys):
    world.go("--limit", "2", "--models", "gpt_oss")
    assert len(world.calls) == 2
    assert run_arena.main(["--run-id", "r1", "--status"]) == 1
    assert len(world.calls) == 2
    assert "2/5 answered, missing T-3" in capsys.readouterr().out


def test_changed_questions_or_settings_need_a_new_run(world, monkeypatch, capsys):
    world.go("--limit", "1")
    original = world.challenge.read_text(encoding="utf-8")
    world.challenge.write_text(original.replace("question 1", "edited"), encoding="utf-8")
    assert world.go() == 2
    world.challenge.write_text(original, encoding="utf-8")
    monkeypatch.setattr(run_arena, "TEMPERATURE", 0.7)
    assert world.go() == 2
    assert "different temperature" in capsys.readouterr().err
    assert len(world.calls) == 3


def test_windows_line_endings_are_not_a_change(world):
    world.go("--limit", "1")
    for path in (world.challenge, *world.folder.iterdir()):
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert world.go() == 0
    assert len(world.calls) == 15


@pytest.mark.parametrize("content", ["", "{broken\n", '{"id": "A"}\n',
                                     '{"id": "A", "question": " "}\n',
                                     '{"id": "A", "question": "q"}\n' * 2])
def test_broken_challenge_set_makes_no_calls(world, content):
    world.challenge.write_text(content, encoding="utf-8")
    assert world.go() == 2
    assert world.calls == [] and not world.folder.exists()


def test_run_id_cannot_leave_the_runs_folder(world):
    assert run_arena.main(["--run-id", "../x"]) == 2
