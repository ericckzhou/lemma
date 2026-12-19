"""One question's result from an investigate report, handed on without a model rewriting it.

`project` keeps everything a caller needs to judge the result: Lemma's own status, the answer as written, every
citation with its validity, the warnings, and where it came from. `final_answer` reduces that to the short
{status, answer, evidence} form an agent returns.

`answered` here is a statement about citations only: Lemma said it answered, cited at least one line, and every
cited line was shown to the model and is unchanged. It does not mean the lines support the answer or that the
answer is correct. The answer text is never inspected.
"""

from typing import Any

# A run that hit the tool-call limit still verifies the findings it returns; the capped outcome stays in provenance.
# An `incomplete` run lists the questions it left open in `unanswered`; the others are complete answers.
ACCEPTED_OUTCOMES = frozenset({"done", "limit_tool_calls", "incomplete"})


def project(report: Any, question: int = 1) -> dict:
    """The handoff for `question` (from 1). Malformed input gives `insufficient`, never an exception."""
    report = report if isinstance(report, dict) else {}
    warnings = report.get("warnings")
    stats = report.get("stats")
    out = {
        "question": question,
        "status": "insufficient",
        "answer": "",
        "lemma_status": None,
        "evidence": [],
        "reasons": [],
        "warnings": [w for w in warnings if isinstance(w, str)] if isinstance(warnings, list) else [],
        "provenance": {
            "run_id": report.get("run_id"),
            "outcome": report.get("outcome"),
            "error": report.get("error"),
            "references_valid": report.get("references_valid"),
            "model": stats.get("model") if isinstance(stats, dict) else None,
        },
    }
    reasons = out["reasons"]
    findings = report.get("findings")
    if not isinstance(report.get("outcome"), str) or not isinstance(findings, list):
        reasons.append("malformed report")
        return out
    matches = [f for f in findings if isinstance(f, dict) and f.get("question") == question]
    if len(matches) != 1:
        reasons.append(f"no finding for question {question} (outcome {report['outcome']})" if not matches
                       else f"more than one finding for question {question}")
        return out
    finding = matches[0]
    evidence = _evidence(finding.get("evidence"))
    status, answer = finding.get("status"), finding.get("answer")
    if status not in ("answered", "insufficient") or not isinstance(answer, str) or evidence is None:
        reasons.append("malformed finding")
        return out
    out.update(lemma_status=status, answer=answer, evidence=evidence)
    if status == "insufficient":
        reasons.append("Lemma reported insufficient evidence")
    elif report["outcome"] not in ACCEPTED_OUTCOMES:
        reasons.append(f"the run ended with outcome {report['outcome']}")
    elif not isinstance(report.get("unanswered"), list) or question in report["unanswered"]:
        reasons.append(f"Lemma left question {question} incomplete")
    elif not evidence:
        out["status"] = "invalid_citations"
        reasons.append("answered without evidence")
    elif not all(e["valid"] for e in evidence):
        out["status"] = "invalid_citations"
        reasons += [f"{e['file']}:{e['line']}: {e['problem'] or 'invalid'}" for e in evidence if not e["valid"]]
    else:
        out["status"] = "answered"
    return out


def final_answer(projection: dict) -> dict:
    """The short form. Only an `answered` projection keeps its answer; valid citations are kept either way."""
    answered = projection.get("status") == "answered"
    return {
        "status": "answered" if answered else "insufficient",
        "answer": projection.get("answer", "") if answered else "",
        "evidence": [{"file": e["file"], "line": e["line"]} for e in projection.get("evidence", []) if e.get("valid")],
    }


def _evidence(raw: Any) -> list[dict] | None:
    if not isinstance(raw, list):
        return None
    checked = []
    for e in raw:
        if not isinstance(e, dict):
            return None
        file, line, valid, quote, problem = (e.get(k) for k in ("file", "line", "valid", "quote", "problem"))
        if (not isinstance(file, str) or type(line) is not int or type(valid) is not bool
                or not isinstance(quote, str) or not (problem is None or isinstance(problem, str))):
            return None
        checked.append({"file": file, "line": line, "quote": quote, "valid": valid, "problem": problem})
    return checked
