"""The handoff keeps status, validity, warnings and provenance, and never turns a weak result into an answer."""

import copy

import pytest

from lemma.handoff import final_answer, project
from lemma.schemas import CheckedEvidence, Finding, Report, Stats


def cite(line=3, valid=True, file="src/app.py"):
    return CheckedEvidence(file=file, line=line, quote="TIMEOUT = 45" if valid else "", valid=valid,
                           problem=None if valid else f"line {line} was not shown to the model in full")


def report(*evidence, status="answered", outcome="done", answer="45", question=1, warnings=(), error=None):
    findings = [Finding(question=question, status=status, answer=answer, evidence=list(evidence))] if outcome in (
        "done", "limit_tool_calls") else []
    return Report(run_id="r1", outcome=outcome, findings=findings, references_valid=all(e.valid for e in evidence),
                  warnings=list(warnings), error=error, stats=Stats(model="qwen4")).model_dump(mode="json")


def test_valid_answer_passes_through_with_quotes_and_provenance():
    p = project(report(cite(3), cite(7), warnings=["Grep: INCOMPLETE: 1 policy exclusions."]))
    assert p["status"] == p["lemma_status"] == "answered" and p["answer"] == "45" and p["reasons"] == []
    assert [e["quote"] for e in p["evidence"]] == ["TIMEOUT = 45", "TIMEOUT = 45"]
    assert p["warnings"] == ["Grep: INCOMPLETE: 1 policy exclusions."]
    assert p["provenance"] == {"run_id": "r1", "outcome": "done", "error": None, "references_valid": True,
                               "model": "qwen4"}
    assert final_answer(p) == {"status": "answered", "answer": "45",
                               "evidence": [{"file": "src/app.py", "line": 3}, {"file": "src/app.py", "line": 7}]}


def test_one_invalid_citation_is_not_an_answer():
    p = project(report(cite(3), cite(9, valid=False)))
    assert p["status"] == "invalid_citations" and p["lemma_status"] == "answered" and p["answer"] == "45"
    assert p["reasons"] == ["src/app.py:9: line 9 was not shown to the model in full"]
    assert [e["valid"] for e in p["evidence"]] == [True, False]
    assert final_answer(p) == {"status": "insufficient", "answer": "", "evidence": [{"file": "src/app.py", "line": 3}]}


def test_answer_without_evidence_is_not_an_answer():
    p = project(report())
    assert p["status"] == "invalid_citations" and p["reasons"] == ["answered without evidence"]
    assert final_answer(p)["status"] == "insufficient"


def test_lemma_insufficient_stays_insufficient_even_with_valid_citations():
    p = project(report(cite(3), status="insufficient", answer="insufficient"))
    assert p["status"] == p["lemma_status"] == "insufficient" and p["answer"] == "insufficient"
    assert final_answer(p) == {"status": "insufficient", "answer": "", "evidence": [{"file": "src/app.py", "line": 3}]}


def test_capped_run_with_valid_citations_is_answered_and_says_it_was_capped():
    p = project(report(cite(3), outcome="limit_tool_calls"))
    assert p["status"] == "answered" and p["provenance"]["outcome"] == "limit_tool_calls"


def test_stopped_run_keeps_its_outcome_and_error():
    p = project(report(outcome="limit_time", error="the model did not answer in time"))
    assert p["status"] == "insufficient" and p["lemma_status"] is None
    assert p["reasons"] == ["no finding for question 1 (outcome limit_time)"]
    assert p["provenance"]["error"] == "the model did not answer in time"


def test_findings_under_another_outcome_are_not_accepted():
    r = report(cite(3))
    r["outcome"] = "invalid_answer"
    p = project(r)
    assert p["status"] == "insufficient" and p["reasons"] == ["the run ended with outcome invalid_answer"]


def test_answer_text_is_never_inspected():
    p = project(report(cite(3), answer="line; insufficient"))
    assert p["status"] == "answered" and p["answer"] == "line; insufficient"


def test_other_question_and_duplicates():
    assert project(report(cite(3)), question=2)["reasons"] == ["no finding for question 2 (outcome done)"]
    r = report(cite(3))
    r["findings"].append(copy.deepcopy(r["findings"][0]))
    assert project(r)["reasons"] == ["more than one finding for question 1"]


def test_input_is_not_modified():
    r = report(cite(3), cite(9, valid=False))
    before = copy.deepcopy(r)
    project(r)
    assert r == before


def _break(path, value):
    def apply(r):
        target = r
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        return r
    return apply


@pytest.mark.parametrize("damage", [
    lambda r: None, lambda r: [], lambda r: "{}",
    _break(["findings"], "x"), _break(["outcome"], None),
    _break(["findings", 0, "status"], "maybe"), _break(["findings", 0, "answer"], 45),
    _break(["findings", 0, "evidence"], "src/app.py:3"),
    _break(["findings", 0, "evidence", 0, "line"], "3"), _break(["findings", 0, "evidence", 0, "line"], True),
    _break(["findings", 0, "evidence", 0, "valid"], "yes"), _break(["findings", 0, "evidence", 0, "file"], None),
    _break(["findings", 0, "evidence", 0, "quote"], None),
])
def test_malformed_input_is_insufficient_not_an_error(damage):
    p = project(damage(report(cite(3))))
    assert p["status"] == "insufficient" and p["reasons"] and final_answer(p)["status"] == "insufficient"


def test_incomplete_run_hands_on_only_the_questions_it_completed():
    from lemma.handoff import project
    cited = [{"file": "a.py", "line": 1, "quote": "x", "valid": True, "problem": None}]
    report = {"outcome": "incomplete", "unanswered": [2], "warnings": [], "stats": {"model": "m"},
              "findings": [{"question": q, "status": "answered", "answer": f"a{q}", "evidence": cited} for q in (1, 2)]}
    assert project(report, 1)["status"] == "answered"
    second = project(report, 2)
    assert second["status"] == "insufficient" and second["reasons"] == ["Lemma left question 2 incomplete"]
