"""Tests for the model client. They use a fake server on this computer, so they
need no API keys and use no quota.   Run: python -m pytest adversary/tests"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from adversary import models
from adversary.models import ModelCallError, ModelConfig, ask


def ok(text="Section 303 BNS", finish="stop"):
    return 200, {}, {"id": "x", "object": "chat.completion", "created": 0,
                     "model": "fake", "choices": [{
                         "index": 0, "finish_reason": finish,
                         "message": {"role": "assistant", "content": text}}],
                     "usage": {"prompt_tokens": 5, "completion_tokens": 7,
                               "total_tokens": 12}}


def err(status, message="boom", headers=None):
    return status, headers or {}, {"error": {"message": message}}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A fake provider: put replies in `script`, read calls from `seen`."""
    class Fake:
        script, seen, sleeps = [], [], []
    state = Fake()
    state.script, state.seen, state.sleeps = [], [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["content-length"]))
            state.seen.append(json.loads(body))
            reply = state.script.pop(0)
            if reply == "hang":
                time.sleep(0.6)
                reply = ok()
            status, headers, payload = reply
            data = json.dumps(payload).encode()
            try:
                self.send_response(status)
                for k, v in {"content-type": "application/json",
                             "content-length": str(len(data)), **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass  # the client already gave up, as the timeout test wants

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.cfg = ModelConfig("fake", "Fake",
                            f"http://127.0.0.1:{server.server_port}/v1",
                            "FAKE_KEY", "fake-model", rpm=600_000)
    monkeypatch.setenv("FAKE_KEY", "sk-secret-123")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(models, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(models, "LOG_PATH", tmp_path / "calls.jsonl")

    class FakeTime:
        monotonic = staticmethod(time.monotonic)
        sleep = staticmethod(state.sleeps.append)
    monkeypatch.setattr(models, "time", FakeTime)
    state.log = lambda: [json.loads(x) for x in
                         models.LOG_PATH.read_text().splitlines()]
    yield state
    server.shutdown()
    server.server_close()


def test_answer_settings_and_team_format(fake):
    fake.script = [ok()]
    reply = ask(fake.cfg, "चोरी?")
    sent = fake.seen[0]
    assert (sent["model"], sent["temperature"]) == ("fake-model", 0.0)
    assert sent["messages"][1]["content"] == "चोरी?"
    record = reply.to_record("LL-001", 80)
    assert list(record) == ["id", "model", "temperature", "timestamp",
                            "answer", "confidence"]
    entry = fake.log()[0]
    assert entry["model"] == "fake-model" and entry["temperature"] == 0.0
    assert entry["timestamp"] and entry["status"] == "ok"


def test_cache_skips_second_call_but_not_changed_settings(fake):
    fake.script = [ok("one"), ok("two"), ok("three")]
    first = ask(fake.cfg, "q")
    again = ask(fake.cfg, "q")
    assert again.cached and again.answer == "one"
    assert again.timestamp == first.timestamp
    assert ask(fake.cfg, "q", temperature=0.7).answer == "two"
    assert ask(fake.cfg, "q", use_cache=False).answer == "three"
    assert len(fake.seen) == 3


def test_retries_then_succeeds_and_obeys_retry_after(fake):
    fake.script = [err(429, "slow down", {"retry-after": "40"}), err(503), ok()]
    assert ask(fake.cfg, "q").answer == "Section 303 BNS"
    assert max(fake.sleeps) == 40
    assert [e["status"] for e in fake.log()] == ["rate_limit", "http_503", "ok"]


def test_gemini_style_retry_delay(fake):
    fake.script = [(429, {}, [{"error": {"message": "quota", "details": [
        {"retryDelay": "33s"}]}}]), ok()]
    ask(fake.cfg, "q")
    assert max(fake.sleeps) == 33


@pytest.mark.parametrize("reply,kind", [
    (err(401, "bad key sk-secret-123"), "auth"),
    (err(404), "model_not_found"),
    (err(400), "http_400"),
    (err(429, "Rate limit exceeded: free-models-per-day"), "daily_quota"),
    (err(429, "Limit reached on requests per day (RPD)"), "daily_quota"),
    (err(429, "GenerateRequestsPerDayPerProject"), "daily_quota"),
    (err(429, "wait", {"retry-after": "3600"}), "rate_limit"),
    ((429, {}, [{"error": {"message": "quota", "details": [
        {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"},
        {"retryDelay": "20s"}]}}]), "daily_quota"),
])
def test_hopeless_errors_stop_after_one_call(fake, reply, kind):
    fake.script = [reply]
    with pytest.raises(ModelCallError) as caught:
        ask(fake.cfg, "q")
    assert caught.value.kind == kind
    assert len(fake.seen) == 1
    assert "sk-secret-123" not in str(caught.value)
    assert "sk-secret-123" not in models.LOG_PATH.read_text()


def test_timeout_is_retried(fake, monkeypatch):
    monkeypatch.setattr(models, "TIMEOUT_SECONDS", 0.2)
    fake.script = ["hang", ok("late but fine")]
    assert ask(fake.cfg, "q").answer == "late but fine"
    assert fake.log()[0]["status"] == "timeout"


def test_gives_up_after_max_attempts_and_caches_nothing(fake):
    fake.script = [err(500)] * models.MAX_ATTEMPTS
    with pytest.raises(ModelCallError):
        ask(fake.cfg, "q")
    assert len(fake.seen) == models.MAX_ATTEMPTS
    assert not models.CACHE_DIR.exists()


def test_error_inside_http_200_and_empty_answer_are_retried(fake):
    fake.script = [(200, {}, {"error": {"message": "upstream"}}), ok(""), ok("x")]
    assert ask(fake.cfg, "q").answer == "x"


def test_truncated_answer_is_flagged_and_not_cached(fake):
    fake.script = [ok("cut o", "length"), ok("full")]
    assert ask(fake.cfg, "q").truncated
    assert ask(fake.cfg, "q").answer == "full"


def test_thinking_is_removed(fake):
    fake.script = [ok("<think>maybe 420 IPC</think>Section 318 BNS")]
    assert ask(fake.cfg, "q").answer == "Section 318 BNS"


def test_missing_key_makes_no_call(fake, monkeypatch):
    monkeypatch.delenv("FAKE_KEY")
    with pytest.raises(ModelCallError, match="FAKE_KEY"):
        ask(fake.cfg, "q")
    assert fake.seen == []


def test_speed_limit_spaces_calls(fake):
    slow = ModelConfig("slow", "Slow", fake.cfg.base_url, "FAKE_KEY", "slow", rpm=6)
    fake.script = [ok(), ok()]
    ask(slow, "a"), ask(slow, "b")
    assert 9 < max(fake.sleeps) <= 10


def test_three_families_and_separate_fixer():
    assert len({t.family for t in models.TARGETS.values()}) == 3
    assert models.FIXER.model not in {t.model for t in models.TARGETS.values()}
