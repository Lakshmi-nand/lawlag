"""Finds the two engines the API calls but does not own: Hari's model arena and Lakshmi Nandana's fixer.

Each engine is one function in one file. The API picks it up once the file exists (restart the API).
Until then the endpoint answers 503 and says so. Nothing here ever invents an answer or a fix.

adversary/arena.py
    ask_models(question: str) -> list[dict]
        One dict per model, in the responses.jsonl format:
        {"model", "temperature", "timestamp", "answer", "confidence"}
        If one model fails, return {"model": ..., "error": "..."} for it and carry on with the others.

fixer/fix.py
    fix_answer(question: str, answer: str, offence_date: str | None, citations: list[dict]) -> str
        citations is what POST /verify returned for the answer. Return only the rewritten text:
        the API checks it again with the verifier and decides FIXED or FIX_FAILED.
"""
from __future__ import annotations

import importlib
import logging
from importlib.util import find_spec
from typing import Callable

log = logging.getLogger("lawlag.api")

ARENA = ("adversary.arena", "ask_models", "The model arena")
FIXER = ("fixer.fix", "fix_answer", "The fix engine")


class EngineMissing(Exception):
    """The engine has not been added yet, or its file cannot be loaded."""


class EngineFailed(Exception):
    """The engine ran but gave no usable result."""


def load(engine: tuple) -> Callable:
    module, function, name = engine
    path = module.replace(".", "/") + ".py"
    try:
        found = find_spec(module) is not None
    except ModuleNotFoundError:             # the folder itself is missing
        found = False
    if not found:
        raise EngineMissing(f"{name} is not available yet: {path} has not been added.")
    try:
        return getattr(importlib.import_module(module), function)
    except Exception as e:
        log.exception("Could not load %s", path)
        raise EngineMissing(f"{name} is not available: {path} could not be loaded "
                            f"({type(e).__name__}, see the server log).") from e


def status(engine: tuple) -> str:
    try:
        load(engine)
        return "available"
    except EngineMissing as e:
        return str(e)


def call(engine: tuple, *args):
    """Run an engine. Its error text stays in the server log, because it can contain API keys."""
    run = load(engine)
    try:
        return run(*args)
    except Exception as e:
        log.exception("%s failed", engine[2])
        raise EngineFailed(f"{engine[2]} failed ({type(e).__name__}, see the server log).") from e


def ask_models(question: str) -> list:
    rows = call(ARENA, question)
    usable = isinstance(rows, list) and rows and all(
        isinstance(r, dict) and isinstance(r.get("model"), str)
        and isinstance(r.get("answer"), (str, type(None))) for r in rows)
    if not usable:
        raise EngineFailed("The model arena returned no usable answers.")
    return rows


def fix_answer(question: str, answer: str, offence_date, citations: list) -> str:
    text = call(FIXER, question, answer, offence_date, citations)
    if not isinstance(text, str) or not text.strip():
        raise EngineFailed("The fix engine returned no text.")
    return text
