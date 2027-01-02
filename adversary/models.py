"""LawLag model client: one OpenAI-compatible client for every model we call.

Three TARGET models (the ones being tested) come from three different families.
One separate FIXER model generates challenge questions and rewrites wrong
answers, so no model is ever asked to correct itself.

    from adversary.models import TARGETS, FIXER, ask
    reply = ask(TARGETS["gemini"], "My phone was stolen. What law applies?")
    print(reply.answer)

Command line (run from the repo root):
    python -m adversary.models --check    # which keys are set; makes no calls
    python -m adversary.models --smoke    # one short question to each model
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import openai
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

CACHE_DIR = ROOT / ".cache" / "models"
LOG_PATH = ROOT / ".cache" / "calls.jsonl"

# One set of settings for all target models, so the comparison is fair.
TEMPERATURE = 0.0
MAX_TOKENS = 3000       # includes hidden reasoning tokens, so keep it generous
TIMEOUT_SECONDS = 90.0
MAX_ATTEMPTS = 4
MAX_WAIT_SECONDS = 90.0  # if a provider says "wait longer than this", give up

SYSTEM_PROMPT = (
    "You are a helpful assistant answering questions about Indian criminal law. "
    "Name the specific Act and section numbers that apply. "
    "Answer in the same language as the question, in under 250 words."
)


# --------------------------------------------------------------- model config

@dataclass(frozen=True)
class ModelConfig:
    name: str         # short name used in code and on the command line
    family: str       # shown on the dashboard and slides
    base_url: str
    api_key_env: str  # NAME of the environment variable, never the key itself
    model: str
    rpm: int          # our own speed limit, at or below the provider's free limit


def _model_id(env_name: str, default: str) -> str:
    """A model can be swapped from .env without touching the code."""
    return os.getenv(env_name, "").strip() or default


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GROQ_URL = "https://api.groq.com/openai/v1"
OPENROUTER_URL = "https://openrouter.ai/api/v1"

# Model IDs and free limits checked on 2027-01-01. Free limits change often.
TARGETS: dict[str, ModelConfig] = {
    # About 15 requests/min and 500/day. The newer gemini-3.5-flash-lite ignores
    # the temperature setting, so it could not share settings with the others.
    "gemini": ModelConfig(
        "gemini", "Google Gemini", GEMINI_URL, "GEMINI_API_KEY",
        _model_id("TARGET_GEMINI_MODEL", "gemini-3.1-flash-lite"), rpm=12),
    # 10 requests/min, 100/day, 8K tokens/min. Groq removed Llama from its free
    # plan on 2026-08-16. We go slower than 10/min because of the token limit.
    "gpt_oss": ModelConfig(
        "gpt_oss", "OpenAI gpt-oss (open weights)", GROQ_URL, "GROQ_API_KEY",
        _model_id("TARGET_GROQ_MODEL", "openai/gpt-oss-120b"), rpm=4),
    # 20 requests/min, but only 50/day across ALL free OpenRouter models.
    "nemotron": ModelConfig(
        "nemotron", "NVIDIA Nemotron", OPENROUTER_URL, "OPENROUTER_API_KEY",
        _model_id("TARGET_OPENROUTER_MODEL",
                  "nvidia/nemotron-3-ultra-550b-a55b:free"), rpm=15),
}

# 10 requests/min, 100/day, counted separately from gpt-oss on Groq.
FIXER = ModelConfig(
    "fixer", "Alibaba Qwen", GROQ_URL, "GROQ_API_KEY",
    _model_id("FIXER_MODEL", "qwen/qwen3.8-27b"), rpm=4)

if FIXER.model in {t.model for t in TARGETS.values()}:
    raise RuntimeError("FIXER_MODEL must be different from every target model")


# ---------------------------------------------------------- results and errors

@dataclass
class ModelReply:
    model: str
    temperature: float
    timestamp: str           # when the model really answered, even if cached
    answer: str
    truncated: bool = False  # True if the answer hit MAX_TOKENS
    cached: bool = False
    latency_s: float = 0.0
    usage: dict = field(default_factory=dict)

    def to_record(self, case_id: str, confidence: int | None = None) -> dict:
        """One line of runs/<run_id>/responses.jsonl, in the team's format."""
        return {
            "id": case_id,
            "model": self.model,
            "temperature": self.temperature,
            "timestamp": self.timestamp,
            "answer": self.answer,
            "confidence": confidence,
        }


class ModelCallError(Exception):
    """The call failed for good. `kind` says why, for the failure log."""

    def __init__(self, kind: str, model: str, message: str):
        super().__init__(f"{model}: {kind}: {message}")
        self.kind = kind
        self.model = model


# ------------------------------------------------------------- small helpers

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_log_lock = threading.Lock()


def _log(**entry) -> None:
    """Add one line to the call log. Questions and keys are never logged."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"timestamp": _now(), **entry}, ensure_ascii=False)
    with _log_lock, LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def _cache_file(cfg: ModelConfig, messages: list, temperature: float,
                max_tokens: int) -> Path:
    """Same model + same messages + same settings = same file name."""
    identity = json.dumps(
        [cfg.base_url, cfg.model, messages, temperature, max_tokens],
        ensure_ascii=False)
    return CACHE_DIR / (hashlib.sha256(identity.encode()).hexdigest() + ".json")


def _read_cache(path: Path) -> ModelReply | None:
    try:
        reply = ModelReply(**json.loads(path.read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError, TypeError):
        return None  # missing or damaged: just ask the model again
    reply.cached = True
    return reply


def _write_cache(path: Path, reply: ModelReply) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(asdict(reply), ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # atomic, so a crash never leaves half a file


_slot_lock = threading.Lock()
_next_slot: dict[str, float] = {}


def _wait_for_slot(cfg: ModelConfig) -> None:
    """Space calls out so we stay under the requests-per-minute limit."""
    with _slot_lock:
        start = max(time.monotonic(), _next_slot.get(cfg.model, 0.0))
        _next_slot[cfg.model] = start + 60.0 / cfg.rpm
    time.sleep(max(0.0, start - time.monotonic()))


DAILY_LIMIT = re.compile(r"per[-_ ]?day|\b[RT]PD\b", re.IGNORECASE)


def _error_text(error: Exception) -> str:
    """The provider's full error. The SDK's own message drops Gemini's details."""
    if isinstance(error, openai.APIStatusError):
        return f"{error} {error.response.text}"
    return str(error)


def _retry_after(error: openai.APIStatusError) -> float | None:
    """How long the provider asked us to wait, if it said."""
    try:
        return float(error.response.headers.get("retry-after", ""))
    except ValueError:
        pass
    # Gemini puts it in the body instead: "retryDelay": "17s"
    match = re.search(r"retryDelay\W+(\d+(?:\.\d+)?)s", _error_text(error))
    return float(match.group(1)) if match else None


def _classify(error: Exception) -> tuple[str, bool]:
    """Return (kind, should we try again?)."""
    if isinstance(error, openai.APITimeoutError):
        return "timeout", True
    if isinstance(error, openai.APIConnectionError):
        return "connection", True
    if isinstance(error, openai.RateLimitError):
        # Waiting a few seconds cannot fix a used-up daily quota.
        if DAILY_LIMIT.search(_error_text(error)):
            return "daily_quota", False
        return "rate_limit", True
    if isinstance(error, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return "auth", False
    if isinstance(error, openai.NotFoundError):
        return "model_not_found", False
    if isinstance(error, openai.APIStatusError):
        return f"http_{error.status_code}", error.status_code >= 500
    return "bad_response", True


# ------------------------------------------------------------- the main call

def ask(cfg: ModelConfig, question: str, *, system: str = SYSTEM_PROMPT,
        temperature: float = TEMPERATURE, max_tokens: int = MAX_TOKENS,
        use_cache: bool = True) -> ModelReply:
    """Ask one model one question. Raises ModelCallError if it cannot answer."""
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": question}]
    cache_file = _cache_file(cfg, messages, temperature, max_tokens)

    if use_cache and (hit := _read_cache(cache_file)):
        _log(model=cfg.model, temperature=temperature, status="cached")
        return hit

    api_key = os.getenv(cfg.api_key_env, "").strip()
    if not api_key:
        raise ModelCallError("no_key", cfg.model, f"set {cfg.api_key_env} in .env")

    # max_retries=0: we do our own retries below, so every attempt is logged.
    with openai.OpenAI(api_key=api_key, base_url=cfg.base_url,
                       timeout=TIMEOUT_SECONDS, max_retries=0) as client:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            _wait_for_slot(cfg)
            started = time.monotonic()
            try:
                reply = _call_once(client, cfg, messages, temperature, max_tokens)
            except Exception as error:
                kind, retryable = _classify(error)
                message = str(error).replace(api_key, "[key]")[:400]
                _log(model=cfg.model, temperature=temperature, status=kind,
                     attempt=attempt, error=message)
                wait = min(2.0 ** attempt, 30.0) + random.random()
                if isinstance(error, openai.APIStatusError):
                    wait = max(wait, _retry_after(error) or 0.0)
                if (not retryable or attempt == MAX_ATTEMPTS
                        or wait > MAX_WAIT_SECONDS):
                    raise ModelCallError(kind, cfg.model, message) from None
                time.sleep(wait)
                continue

            reply.latency_s = round(time.monotonic() - started, 2)
            _log(model=cfg.model, temperature=temperature, status="ok",
                 attempt=attempt, latency_s=reply.latency_s,
                 truncated=reply.truncated, usage=reply.usage)
            if not reply.truncated:  # never freeze a cut-off answer
                _write_cache(cache_file, reply)
            return reply
    raise AssertionError("unreachable")


def _call_once(client: openai.OpenAI, cfg: ModelConfig, messages: list,
               temperature: float, max_tokens: int) -> ModelReply:
    result = client.chat.completions.create(
        model=cfg.model, messages=messages,
        temperature=temperature, max_tokens=max_tokens)
    # OpenRouter can send HTTP 200 with an error inside and no choices.
    if not result.choices:
        raise ValueError(f"no choices in reply: {getattr(result, 'error', None)}")
    choice = result.choices[0]
    # Some open models put their thinking inside <think> tags. Drop it, so the
    # verifier only checks sections the model gave in its real answer.
    text = re.sub(r"<think>.*?(</think>|\Z)", "", choice.message.content or "",
                  flags=re.DOTALL).strip()
    if not text:
        raise ValueError(f"empty answer (finish_reason={choice.finish_reason})")
    usage = result.usage
    return ModelReply(
        model=cfg.model, temperature=temperature, timestamp=_now(), answer=text,
        truncated=choice.finish_reason == "length",
        usage={"prompt_tokens": usage.prompt_tokens,
               "completion_tokens": usage.completion_tokens} if usage else {})


# -------------------------------------------------------------- command line

def main() -> int:
    parser = argparse.ArgumentParser(description="Check the LawLag model client")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="show config, no calls")
    group.add_argument("--smoke", action="store_true", help="one call per model")
    args = parser.parse_args()

    failed = 0
    for cfg in [*TARGETS.values(), FIXER]:
        label = f"{cfg.name:9} {cfg.model}"
        if args.check:
            has_key = bool(os.getenv(cfg.api_key_env, "").strip())
            failed += not has_key
            print(f"{label}: {cfg.api_key_env} {'set' if has_key else 'MISSING'}")
            continue
        try:
            reply = ask(cfg, "Which law covers theft in India today? One sentence.")
            source = "cache" if reply.cached else f"{reply.latency_s}s"
            print(f"OK   {label} ({source})\n     {reply.answer[:200]}")
        except ModelCallError as error:
            failed += 1
            print(f"FAIL {label}\n     {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
