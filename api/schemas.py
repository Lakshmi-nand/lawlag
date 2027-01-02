"""What each endpoint accepts and returns. FastAPI builds the /docs page from these classes."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

Label = Literal["CURRENT", "REPEALED", "MAPPING_MISMATCH", "INVALID", "DELETED",
                "CONTEXT_DEPENDENT", "UNVERIFIED", "FRANKEN"]


def _real_date(value: str) -> str:
    date.fromisoformat(value)               # rejects 2026-02-30
    return value


# The length limits keep one request from costing a lot of time or model credit.
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Answer = Annotated[str, StringConstraints(min_length=1, max_length=20000)]
OffenceDate = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"), AfterValidator(_real_date)]
DATE_HELP = "YYYY-MM-DD. Decides whether the old law can still apply. Leave out if not known."


class Request(BaseModel):
    # An unknown field is an error, so a typo such as "offense_date" is not silently ignored.
    model_config = ConfigDict(extra="forbid")


class VerifyRequest(Request):
    answer: Answer = Field(description="Any answer text to check.", examples=["File under Section 420 IPC."])
    offence_date: Optional[OffenceDate] = Field(None, description=DATE_HELP, examples=["2026-12-01"])


class EvaluateRequest(Request):
    question: Question = Field(examples=["I was cheated online. Which section applies?"])
    offence_date: Optional[OffenceDate] = Field(None, description=DATE_HELP, examples=["2026-12-01"])


class FixRequest(Request):
    question: Question = Field(examples=["I was cheated online. Which section applies?"])
    answer: Answer = Field(description="The answer to repair.", examples=["File under Section 420 IPC."])
    offence_date: Optional[OffenceDate] = Field(None, description=DATE_HELP, examples=["2026-12-01"])


class CitationOut(BaseModel):
    span: str = Field(description="The exact words in the answer.")
    start: int
    end: int
    act: Optional[str]
    section: str
    label: Label
    confirmed_error: bool = Field(description="True for labels that count towards the break rate.")
    mapped_to: Optional[str] = Field(description="Corresponding section in the database, if any.")
    source_url: Optional[str]
    reason: str
    kind: str = Field(description="explicit, or inferred when the Act was worked out from context.")


class Checked(BaseModel):
    citations: list[CitationOut]
    response_label: Optional[Label] = Field(description="The worst label. Null when nothing was cited.")
    has_error: bool = Field(description="True when at least one citation is a confirmed error.")


class VerifyResponse(Checked):
    sample_data: bool = Field(description="True while the SAMPLE database or savings rules are in use.")


class ModelResult(Checked):
    model: str
    temperature: Optional[Any] = None
    timestamp: Optional[Any] = None
    confidence: Optional[Any] = None
    answer: Optional[str] = None
    error: Optional[str] = Field(None, description="Set when this model gave no answer.")


class EvaluateResponse(BaseModel):
    question: str
    offence_date: Optional[str]
    results: list[ModelResult]
    sample_data: bool


class FixResponse(BaseModel):
    status: Literal["FIXED", "FIX_FAILED", "NOT_NEEDED"]
    reason: str
    before: Checked
    fixed_answer: Optional[str] = Field(description="Null when no fix was needed.")
    citations: list[CitationOut] = Field(description="Citations in the fixed answer, checked again.")
    response_label: Optional[Label] = Field(description="Worst label in the fixed answer.")
    sample_data: bool


class Problem(BaseModel):
    detail: str
