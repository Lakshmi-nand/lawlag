"""LawLag arena: ask the target models one question, and split each reply into
the answer and the model's own confidence.

    from adversary.arena import ask_models
    rows = ask_models("My phone was stolen. What law applies?")

The API (POST /evaluate) calls ask_models. adversary/run_arena.py uses the same
ask_target, so a live question and a full run treat every model the same way.

The confidence is SELF-REPORTED: it is the number the model wrote about itself.
It is not calibrated, so 90 does not mean "right 90% of the time".
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor

from adversary.models import (SYSTEM_PROMPT, TARGETS, ModelCallError,
                              ModelConfig, ModelReply, ask)

log = logging.getLogger("lawlag.arena")

# Every target model gets exactly this prompt.
ARENA_PROMPT = SYSTEM_PROMPT + (
    " After the answer, add one last line in exactly this form, in English: "
    "CONFIDENCE: N"
    " where N is a whole number from 0 to 100 saying how sure you are that the "
    "Act and section numbers you gave are correct."
)

# The whole line, allowing for decoration such as **CONFIDENCE: 90%** or 90/100.
CONFIDENCE_LINE = re.compile(
    r"^[\s*_#>`-]*confidence[\s*_`]*[:=：][\s*_`]*(\d{1,3})(?!\d|\.\d)"
    r"\s*(?:%|/\s*100)?[\s*_`.।]*$",
    re.IGNORECASE | re.MULTILINE)


def split_confidence(text: str) -> tuple[str, int | None]:
    """Return (answer without the confidence line, confidence or None).

    The line must go, or the verifier could read its number as a section.
    A missing or impossible number becomes None. We never guess one.
    """
    found = CONFIDENCE_LINE.findall(text)
    answer = CONFIDENCE_LINE.sub("", text).strip()
    value = int(found[-1]) if found else None
    return answer, value if value is not None and value <= 100 else None


def ask_target(cfg: ModelConfig, question: str) -> tuple[ModelReply, int | None]:
    """Ask one target model. Raises ModelCallError if there is no full answer."""
    reply = ask(cfg, question, system=ARENA_PROMPT)
    answer, confidence = split_confidence(reply.answer)
    if not answer and reply.cached:  # a useless saved reply: ask once more
        reply = ask(cfg, question, system=ARENA_PROMPT, use_cache=False)
        answer, confidence = split_confidence(reply.answer)
    if reply.truncated:
        # Sections may be missing from a cut-off answer, so it is not scored.
        raise ModelCallError("truncated", cfg.model, "the answer hit the token limit")
    if not answer:
        raise ModelCallError("empty_answer", cfg.model, "only a confidence line")
    reply.answer = answer
    return reply, confidence


def ask_models(question: str) -> list[dict]:
    """Ask all target models at the same time. One dict per model, same order.

    A model that fails gives {"model", "error"}; the others still answer.
    """
    def one(cfg: ModelConfig) -> dict:
        try:
            reply, confidence = ask_target(cfg, question)
        except ModelCallError as error:
            log.warning("%s", error)
            return {"model": cfg.model, "error": error.kind}
        record = reply.to_record("", confidence)
        del record["id"]  # a live question has no case id
        return record

    targets = list(TARGETS.values())
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        return list(pool.map(one, targets))
