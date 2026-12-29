"""What the model must answer with, and what callers get back."""

from typing import Any, Literal

from pydantic import BaseModel, Field, PrivateAttr

Outcome = Literal["done", "incomplete", "limit_tool_calls", "limit_time", "limit_context", "truncated", "invalid_answer",
                  "inference_error", "cancelled"]


class Evidence(BaseModel):
    """A reference as the model wrote it: a line, not text. Any quote it adds is ignored; Lemma copies the text."""

    file: str
    line: int


class CheckedEvidence(Evidence):
    """A reference after checking. `quote` is the text the model was shown at that line, copied by Lemma."""

    quote: str
    valid: bool
    problem: str | None = None
    source_path: str | None = None  # canonical workspace-relative path, only after a successful check
    source_sha256: str | None = None  # checked raw file bytes, not the target Git identity


class ScopeNote(BaseModel):
    """Something left unchecked because the caller excluded it. `declared` is the caller's own text, copied by Lemma."""

    exclusion: int
    declared: str
    note: str


class Answer(BaseModel):
    """One answer as the model wrote it."""

    question: int
    status: Literal["answered", "insufficient"]
    answer: str
    evidence: list[Evidence] = []
    coverage_gaps: list[str] = []
    out_of_scope: list[Any] = []  # as claimed: an entry that names no declared exclusion becomes a coverage gap


class Finding(BaseModel):
    """One answer with its evidence checked."""

    question: int
    status: Literal["answered", "insufficient"]
    answer: str
    evidence: list[CheckedEvidence]
    coverage_gaps: list[str] = []
    out_of_scope: list[ScopeNote] = []


class Stats(BaseModel):
    model: str  # the configured model name
    served_models: list[str] = []  # model ids the server named in its replies, in first-seen order
    seconds: float = 0
    requests: int = 0
    retries: int = 0
    tool_calls: int = 0
    refused_calls: int = 0  # tried to reach outside the repository, or a denied file
    peak_context: int = 0  # largest single prompt, in tokens
    input_tokens: int = 0  # all prompts added up
    output_tokens: int = 0
    lemma_git_sha: str | None = None
    lemma_git_dirty: bool | None = None  # local changes in that checkout; None when Git could not tell
    effective_context_window: int | None = None
    # The latest prompt a local context check withheld: its raw estimate, the count the check compared,
    # and the largest prompt that check would have admitted (None when the check was not a prompt size).
    rejected_prompt_estimate: int | None = None
    rejected_prompt_tokens: int | None = None
    rejected_prompt_limit: int | None = None


class Report(BaseModel):
    _checkpoints: dict[int, Finding] = PrivateAttr(default_factory=dict)

    run_id: str
    outcome: Outcome
    findings: list[Finding] = []
    unanswered: list[int] = Field([], description="Question numbers, from 1, that got no completed answer.")
    references_valid: bool = Field(
        False,
        description="True when every question was answered or reported as insufficient, and every line cited was shown to the "
        "model in full and is unchanged; each quote is copied from what it was shown. "
        "It does not show that the lines support the answer, or that nothing was missed.",
    )
    warnings: list[str] = []
    error: str | None = None
    stats: Stats
