"""Turns the model's line references into checked evidence. A line counts only if it was shown to the model in full
during this run and the file has not changed since; Lemma then copies its text, so a quote can't be mistyped. It can't
tell whether the lines support the answer."""

from .schemas import CheckedEvidence, Evidence
from .workspace import ToolError, Workspace


def check(e: Evidence, ws: Workspace) -> CheckedEvidence:
    quote, problem = _check(e, ws)
    return CheckedEvidence(file=e.file, line=e.line, quote=quote, valid=problem is None, problem=problem)


def _check(e: Evidence, ws: Workspace) -> tuple[str, str | None]:
    try:
        p = ws.resolve(e.file)
        now = ws.digest(ws.text(p))
    except (ToolError, OSError) as exc:
        return "", str(exc)
    shown = ws.seen.get(ws.name(p), {}).get(e.line)
    if shown is None:  # never read it now to rescue the reference: the model didn't see it
        return "", f"line {e.line} was not shown to the model in full"
    text, digest = shown
    if digest != now:
        return "", "the file changed after the model read it"
    return text, None
