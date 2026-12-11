"""Checks that cited lines are real. It can't tell whether they support the answer."""

import re

from .schemas import CheckedEvidence, Evidence
from .workspace import ToolError, Workspace

TOLERANCE = 3  # how many lines a quote may sit from the line cited
MIN_QUOTE = 4


def _norm(s: str) -> str:
    return " ".join(s.split())


def check(e: Evidence, ws: Workspace) -> CheckedEvidence:
    problem = _problem(e, ws)
    return CheckedEvidence(**e.model_dump(), valid=problem is None, problem=problem)


def _problem(e: Evidence, ws: Workspace) -> str | None:
    try:
        lines = ws.text(ws.resolve(e.file)).splitlines()
    except (ToolError, OSError) as exc:
        return str(exc)
    if not 1 <= e.line <= len(lines):
        return f"the file has {len(lines)} lines"
    quote = _norm(re.sub(r"^\d+\t", "", e.quote))  # models sometimes copy Read's line number
    if len(quote) < MIN_QUOTE:
        return "the quote is too short to check"
    near = lines[max(0, e.line - 1 - TOLERANCE):e.line + len(e.quote.splitlines()) - 1 + TOLERANCE]
    return None if quote in _norm(" ".join(near)) else "the quote is not at that line"
