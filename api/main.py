"""LawLag API.

  uvicorn api.main:app        then open http://127.0.0.1:8000/docs

POST /verify    any answer text -> a label for every citation
POST /evaluate  question -> model arena -> the same check on every model's answer
POST /fix       wrong answer -> fix engine -> the same check again -> FIXED or FIX_FAILED
GET  /health    which parts are ready

The API holds no legal logic. Every label comes from verifier/, so the API and a scored run agree.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response

from verifier.extract import PARTNER
from verifier.temporal import open_rules
from verifier.verify import CONFIRMED_ERRORS, open_db, same_or_parent, verify_answer

from . import engines
from .schemas import (Checked, CitationOut, EvaluateRequest, EvaluateResponse, FixRequest, FixResponse,
                      ModelResult, Problem, VerifyRequest, VerifyResponse)

load_dotenv(Path(__file__).resolve().parent.parent / ".env")     # model keys, for the arena and the fixer


@lru_cache(maxsize=1)
def data() -> tuple:
    """Database and savings rules, read once. Restart the API after changing either file."""
    return open_db(), open_rules()


@asynccontextmanager
async def lifespan(_: FastAPI):
    data()                      # a broken database stops the API at start, not in the middle of a demo
    yield


app = FastAPI(
    title="LawLag API", version="1.0.0", lifespan=lifespan,
    description="Checks whether legal citations in AI answers match India's current criminal laws. "
                "An evaluation tool, not legal advice. For a real legal matter, consult a lawyer.")

ENGINE_ERRORS = {503: {"model": Problem, "description": "This engine is not available yet"},
                 502: {"model": Problem, "description": "The engine ran but gave no usable result"}}


@app.exception_handler(engines.EngineMissing)
def _missing(_: Request, e: engines.EngineMissing):
    return JSONResponse({"detail": str(e)}, status_code=503)


@app.exception_handler(engines.EngineFailed)
def _failed(_: Request, e: engines.EngineFailed):
    return JSONResponse({"detail": str(e)}, status_code=502)


@app.exception_handler(RequestValidationError)
def _bad_request(_: Request, e: RequestValidationError):
    """FastAPI's usual 422, without repeating the input. Plain ASCII, so broken Unicode cannot crash it."""
    problems = [{k: p[k] for k in ("type", "loc", "msg")} for p in e.errors()]
    return Response(json.dumps({"detail": problems}), status_code=422, media_type="application/json")


def is_sample() -> bool:
    db, rules = data()
    return db.is_sample or rules.is_sample


def check(answer: str, offence_date) -> tuple:
    """The verifier's full result, and the part of it that the API returns."""
    db, rules = data()
    result = verify_answer(answer, offence_date, db, rules=rules)
    citations = [CitationOut(**{k: c[k] for k in CitationOut.model_fields if k != "confirmed_error"},
                             confirmed_error=c["label"] in CONFIRMED_ERRORS) for c in result["citations"]]
    return result, Checked(citations=citations, response_label=result["response_label"],
                           has_error=any(c.confirmed_error for c in citations))


def swapped_acts(before: list, after: list) -> list:
    """Sections that kept their old number and only changed Act, such as CrPC 57 coming back as BNSS 57.

    BNSS 57 exists, so the verifier alone would call it CURRENT. It is right only if the database maps
    some section of the first answer to it, or if the first answer already cited it."""
    cited = {(c["act"], c["section"]) for c in before}
    mapped = [m.split(" ", 1) for c in before if c["mapped_to"] for m in c["mapped_to"].split(", ")]
    return sorted({f"{c['act']} {c['section']}" for c in after
                   if (PARTNER.get(c["act"]), c["section"]) in cited and (c["act"], c["section"]) not in cited
                   and not any(a == c["act"] and same_or_parent(c["section"], s) for a, s in mapped)})


def passes(result: dict, before: list) -> tuple:
    """The FIX_FAILED gate. A fix passes only if it relies on a section and every one it relies on holds up."""
    if swapped := swapped_acts(before, result["citations"]):
        return False, f"The rewritten answer kept an old section number and only changed the Act: {', '.join(swapped)}."
    if any(c["label"] in CONFIRMED_ERRORS for c in result["citations"]):
        return False, "The rewritten answer still has a confirmed citation error."
    if not any(c["role"] == "asserted" for c in result["citations"]):
        return False, "The rewritten answer does not rely on any section, so there is nothing to confirm."
    if result["response_label"] == "UNVERIFIED":
        return False, "The rewritten answer has a citation the database cannot confirm."
    return True, "Every citation the rewritten answer relies on passed the second check."


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/docs")


@app.get("/health", summary="Which parts are ready")
def health() -> dict:
    return {"verify": "available", "evaluate": engines.status(engines.ARENA),
            "fix": engines.status(engines.FIXER), "sample_data": is_sample()}


@app.post("/verify", summary="Check the citations in any answer")
def verify(body: VerifyRequest) -> VerifyResponse:
    _, checked = check(body.answer, body.offence_date)
    return VerifyResponse(**dict(checked), sample_data=is_sample())


@app.post("/evaluate", summary="Ask the models a question and check every answer", responses=ENGINE_ERRORS)
def evaluate(body: EvaluateRequest) -> EvaluateResponse:
    results = []
    for row in engines.ask_models(body.question):
        answer = row.get("answer") or ""
        failed = bool(row.get("error")) or not answer.strip()
        if row.get("error"):                # may contain an API key, so only the log gets the text
            engines.log.error("%s failed: %s", row["model"], row["error"])
        _, checked = check("" if failed else answer, body.offence_date)
        results.append(ModelResult(
            **dict(checked), model=row["model"], answer=None if failed else answer,
            error="This model gave no answer." if failed else None,
            **{k: row.get(k) for k in ("temperature", "timestamp", "confidence")}))
    sample = is_sample() or any(r.model.upper().startswith("SAMPLE") for r in results)
    return EvaluateResponse(question=body.question, offence_date=body.offence_date, results=results, sample_data=sample)


@app.post("/fix", summary="Rewrite a wrong answer and check it again", responses=ENGINE_ERRORS)
def fix(body: FixRequest) -> FixResponse:
    _, before = check(body.answer, body.offence_date)
    if not before.has_error:
        return FixResponse(status="NOT_NEEDED", reason="The answer has no confirmed citation error.", before=before,
                           fixed_answer=None, citations=[], response_label=None, sample_data=is_sample())
    cited = [c.model_dump() for c in before.citations]
    fixed = engines.fix_answer(body.question, body.answer, body.offence_date, cited)
    result, after = check(fixed, body.offence_date)
    ok, reason = passes(result, cited)
    return FixResponse(status="FIXED" if ok else "FIX_FAILED", reason=reason, before=before, fixed_answer=fixed,
                       citations=after.citations, response_label=after.response_label, sample_data=is_sample())
