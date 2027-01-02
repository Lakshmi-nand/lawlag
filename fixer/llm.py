"""The fixer model. Any provider with an OpenAI-style chat endpoint works, so
changing provider means changing .env, not code."""
import os
import re
import time
from pathlib import Path

import requests

FAMILIES = {"gpt": r"gpt|\bo\d\b|openai", "claude": r"claude|anthropic", "gemini": r"gemini|gemma",
            "llama": r"llama", "mistral": r"mistral|mixtral|magistral|ministral", "qwen": r"qwen|qwq",
            "deepseek": r"deepseek", "command": r"command-|cohere", "grok": r"grok", "phi": r"\bphi",
            "sarvam": r"sarvam", "kimi": r"kimi|moonshot", "glm": r"\bglm"}


def families(model: str) -> set:
    return {name for name, rx in FAMILIES.items() if re.search(rx, model or "", re.I)}


def load_env(path=".env"):
    """Small .env reader. Variables already set in the shell win."""
    if Path(path).exists():
        for line in Path(path).read_text("utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


class FixerError(RuntimeError):
    """The model could not be reached. This is not a failed fix."""


class ChatModel:
    def __init__(self):
        self.base_url = os.environ.get("FIXER_BASE_URL", "").rstrip("/")
        self.model = os.environ.get("FIXER_MODEL", "")
        self._key = os.environ.get("FIXER_API_KEY", "")
        temperature = os.environ.get("FIXER_TEMPERATURE", "0.1")
        self.temperature = float(temperature) if temperature else None
        if not (self.base_url and self.model and self._key):
            raise SystemExit("Set FIXER_BASE_URL, FIXER_MODEL and FIXER_API_KEY in .env (see .env.example).")

    def complete(self, system: str, user: str, case_id: str = "", attempt: int = 1) -> str:
        body = {"model": self.model, "messages": [{"role": "system", "content": system},
                                                  {"role": "user", "content": user}]}
        if self.temperature is not None:
            body["temperature"] = self.temperature
        error = ""
        for wait in (2, 8, 20, 0):
            try:
                r = requests.post(f"{self.base_url}/chat/completions", json=body, timeout=120,
                                  headers={"Authorization": f"Bearer {self._key}"})
            except requests.RequestException as e:
                error = type(e).__name__
            else:
                if r.ok:
                    try:
                        text = r.json()["choices"][0]["message"]["content"]
                    except (ValueError, KeyError, IndexError, TypeError):
                        text = None
                    if text and text.strip():
                        return text.strip()
                    raise FixerError("the model returned no text")
                error = f"HTTP {r.status_code}: {r.text[:200]}"
                if r.status_code not in (408, 429) and r.status_code < 500:
                    break  # a wrong key or model name will not fix itself
                if r.headers.get("Retry-After", "").isdigit():
                    wait = wait and min(int(r.headers["Retry-After"]), 60)
            if wait:
                time.sleep(wait)
        raise FixerError(error)


class TeamModel:
    """The team's own client and FIXER setting from adversary/models.py. It uses GROQ_API_KEY,
    keeps to the free speed limit and remembers replies, so a repeated run costs no quota."""

    def __init__(self):
        from adversary import models
        self._m = models
        self.model, self.base_url = models.FIXER.model, models.FIXER.base_url
        self.temperature = float(os.environ.get("FIXER_TEMPERATURE") or 0.1)

    def complete(self, system, user, case_id="", attempt=1):
        try:
            reply = self._m.ask(self._m.FIXER, user, system=system, temperature=self.temperature)
        except self._m.ModelCallError as e:
            raise FixerError(e.kind) from None
        if reply.truncated:
            raise FixerError("the reply was cut off at the token limit")
        return reply.answer


def make_model():
    """The team's fixer by default. Setting FIXER_BASE_URL switches to another provider."""
    return ChatModel() if os.environ.get("FIXER_BASE_URL") else TeamModel()


class ScriptedModel:
    """SAMPLE ONLY. Replays prepared text, so the demo and tests need no API key."""
    model, base_url, temperature = "scripted-sample-not-a-model", "none", None

    def __init__(self, script: dict):
        self.script, self.prompts = script, []

    def complete(self, system, user, case_id="", attempt=1):
        self.prompts.append(user)
        answers = self.script[case_id]
        return answers[min(attempt, len(answers)) - 1]
