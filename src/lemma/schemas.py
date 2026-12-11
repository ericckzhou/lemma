"""What the model must answer with, and what callers get back."""

from typing import Literal

from pydantic import BaseModel, Field

Outcome = Literal["done", "limit_tool_calls", "limit_time", "limit_context", "truncated", "invalid_answer", "inference_error",
                  "cancelled"]


class Evidence(BaseModel):
    file: str
    line: int
    quote: str


class CheckedEvidence(Evidence):
    valid: bool
    problem: str | None = None


class Answer(BaseModel):
    """One answer as the model wrote it."""

    question: int
    status: Literal["answered", "insufficient"]
    answer: str
    evidence: list[Evidence] = []


class Finding(BaseModel):
    """One answer with its evidence checked."""

    question: int
    status: Literal["answered", "insufficient"]
    answer: str
    evidence: list[CheckedEvidence]


class Stats(BaseModel):
    model: str
    seconds: float = 0
    requests: int = 0
    retries: int = 0
    tool_calls: int = 0
    refused_calls: int = 0  # tried to reach outside the repository, or a denied file
    peak_context: int = 0  # largest single prompt, in tokens
    input_tokens: int = 0  # all prompts added up
    output_tokens: int = 0


class Report(BaseModel):
    run_id: str
    outcome: Outcome
    findings: list[Finding] = []
    unanswered: list[int] = Field([], description="Question numbers, from 1, that got no answer.")
    references_valid: bool = Field(
        False,
        description="True when every question was answered or reported as insufficient, and every line cited exists as quoted. "
        "It does not show that the lines support the answer, or that nothing was missed.",
    )
    warnings: list[str] = []
    error: str | None = None
    stats: Stats
