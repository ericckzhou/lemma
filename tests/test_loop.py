import json
from functools import partial
from hashlib import sha256

import anyio
import pytest
from conftest import FakeModel, answer, finding

from lemma.config import Limits
from lemma.deadline import Deadline
from lemma.inference import Completion, ContextOverflow, InferenceError, InferenceTimeout, Message, Unavailable
from lemma import loop
from lemma.loop import investigate
from lemma.runlog import RunLog
from lemma.workspace import ToolError

READ = [("Read", {"path": "src/app.py"})]


def run(ws, *replies, questions=("What is the timeout?",), log=lambda e: None, cancelled=False, **limits):
    model = FakeModel(*replies)
    limits = Limits(**limits)
    deadline = Deadline(limits.max_seconds)
    if cancelled:
        deadline.cancel()
    return anyio.run(partial(investigate, list(questions), ws, model, limits, log, deadline=deadline)), model


def test_reads_then_answers(ws):
    r, model = run(ws, READ, answer(finding()))
    assert (r.outcome, r.references_valid, r.unanswered, r.warnings) == ("done", True, [], [])
    assert (r.stats.requests, r.stats.tool_calls, r.stats.input_tokens, r.stats.peak_context) == (2, 1, 200, 100)
    tool = model.seen[1][-1]
    assert (tool.role, tool.tool_call_id) == ("tool", "c0") and "3\tTIMEOUT = 45" in tool.content
    assert r.findings[0].evidence[0].quote == "TIMEOUT = 45"  # copied by Lemma, not by the model


@pytest.mark.parametrize("text", ["```json\n{}\n```", "I found {this}. Here it is: {} Done."])
def test_accepts_fences_and_prose(ws, text):
    assert run(ws, READ, text.replace("{}", answer(finding())))[0].references_valid


@pytest.mark.parametrize("later", [answer(finding(status="insufficient")), '{"findings": [{}]}'])
def test_ambiguous_reports_are_invalid(ws, later):
    r, _ = run(ws, READ, answer(finding()) + "\nCorrection: " + later)
    assert (r.outcome, r.findings, r.unanswered, r.references_valid) == ("invalid_answer", [], [1], False)


def test_repeated_report_compares_validated_answers_and_skips_nested_objects(ws):
    text = '{"findings": [{}]}' + answer(finding(example={"findings": []})) + answer(finding(coverage_gaps=[]))
    r, _ = run(ws, READ, text)
    assert r.references_valid and len(r.findings) == 1 and not r.warnings


def test_a_wrapped_report_is_still_read(ws):
    assert run(ws, READ, '{"result": ' + answer(finding()) + "}")[0].references_valid


def test_ambiguous_final_preserves_tool_limit(ws):
    r, _ = run(ws, READ * 2, answer(finding()) + answer(), max_tool_calls=1)
    assert r.outcome == "limit_tool_calls" and not r.findings and r.unanswered == [1]


@pytest.mark.parametrize("change", [{"file": "src/nope.py"}, {"line": 99}, {"line": 0}, {"line": -1},
                                    {"file": "README.md", "line": 1}, {"file": ".env", "line": 1}, {"file": "../../outside.txt", "line": 1}])
def test_bad_evidence_is_caught(ws, change):
    r, _ = run(ws, READ, answer(finding(**change)))
    assert r.outcome == "done" and not r.references_valid
    assert r.findings[0].evidence[0].problem and r.warnings and not r.findings[0].evidence[0].quote


def test_a_quote_the_model_adds_is_ignored(ws):
    old = {"question": 1, "status": "answered", "answer": "45", "evidence": [{"file": "src/app.py", "line": 3, "quote": "TIMEOUT = 30"}]}
    r, _ = run(ws, READ, answer(old))
    assert r.references_valid and r.findings[0].evidence[0].quote == "TIMEOUT = 45"


def test_several_references_are_checked_one_by_one(ws):
    refs = [{"file": "src/app.py", "line": n} for n in (6, 7, 3)] + [{"file": "README.md", "line": 1}]
    r, _ = run(ws, READ, answer({"question": 1, "status": "answered", "answer": "45", "evidence": refs}))
    got = [(e.line, e.quote, e.valid) for e in r.findings[0].evidence]
    assert got == [(6, "def timeout():", True), (7, "    return TIMEOUT", True), (3, "TIMEOUT = 45", True), (1, "", False)]
    assert not r.references_valid  # one unseen line is enough


def test_response_keeps_production_evidence_fields(ws, repo):
    model_ref = {"file": "src/app.py", "line": 3, "source_path": "README.md", "source_sha256": "0" * 64}
    r, _ = run(ws, READ, answer(finding(evidence=[model_ref])))
    assert r.model_dump()["findings"][0]["evidence"][0] == {
        "file": "src/app.py", "line": 3, "quote": "TIMEOUT = 45", "valid": True, "problem": None,
        "source_path": "src/app.py", "source_sha256": sha256((repo / "src/app.py").read_bytes()).hexdigest(),
    }


def test_answer_without_evidence_is_flagged_but_insufficient_is_fine(ws):
    assert not run(ws, answer(finding(evidence=[])))[0].references_valid
    assert run(ws, answer(finding(status="insufficient", evidence=[])))[0].references_valid


def test_conflicting_answers_leave_only_that_question_open(ws):
    text = answer(finding(), finding(2), finding(answer="30 seconds"), finding())
    r, _ = run(ws, READ, text, questions=("a", "b"), max_questions=2)
    assert (r.outcome, r.unanswered, r.references_valid) == ("incomplete", [1], False)
    assert r.findings[0].evidence[0].valid and r.findings[0].evidence[0].quote == "TIMEOUT = 45"
    assert any("conflict" in note.lower() for note in r.warnings + r.findings[0].coverage_gaps)


def test_missing_and_extra_answers(ws):
    r, _ = run(ws, READ, answer(finding(1), finding(1), finding(7)), questions=("a", "b"), max_questions=2)
    assert r.unanswered == [2] and not r.references_valid and len(r.findings) == 1 and len(r.warnings) == 2


@pytest.mark.parametrize("text", ["", "It is 45.", '{"findings": "none"}', '{"findings": [{"question": 1}]}', "[1]", "{" * 5000])
def test_unreadable_answer(ws, text):
    r, _ = run(ws, text)
    assert r.outcome == "invalid_answer" and r.unanswered == [1] and not r.references_valid


@pytest.mark.parametrize("count", [0, 2])
def test_question_limit(ws, count):
    with pytest.raises(ValueError):
        run(ws, "", questions=["q"] * count)


def test_bad_tool_calls_come_back_as_errors(ws):
    bad = [("Bash", {"command": "dir"}), ("close", {}), (["Read"], {}),
           ("Read", "not json"), ("Read", "[1]"), ("Read", {"file": "x"}), ("Read", {"path": "../../outside.txt"}),
           ("Grep", {"pattern": "45", "path": None, "glob": None})]
    r, model = run(ws, bad, answer(finding()))
    *errors, match = [m.content for m in model.seen[1] if m.role == "tool"]
    assert len(errors) == len(bad) - 1 and all(o.startswith("Error") for o in errors)
    assert match.startswith("src/app.py:3")
    assert r.stats.refused_calls == 1 and r.outcome == "done"


def test_model_visible_tool_errors_follow_character_budget(ws, monkeypatch):
    def fail():
        raise ToolError("é" * 600)

    for tool in ("read", "grep", "glob"):
        monkeypatch.setattr(ws, tool, fail)
    calls = [(tool, {}) for tool in ("Read", "Grep", "Glob", "x" * 600)]
    r, model = run(ws, calls, answer(finding(status="insufficient", evidence=[])), max_tool_chars=500)
    errors = [m.content for m in model.seen[1] if m.role == "tool"]
    assert r.outcome == "done" and len(errors) == 4
    assert all(len(reply) == 500 and reply.startswith("Error: ") and reply.endswith("…") for reply in errors)
    assert not ws.seen


def test_tool_call_limit_holds_within_one_turn(ws):
    r, _ = run(ws, READ * 10, max_tool_calls=3)
    assert r.outcome == "limit_tool_calls" and r.stats.tool_calls == 3


def test_endless_calls_end(ws):
    r, _ = run(ws, READ, max_tool_calls=4)
    assert r.outcome == "limit_tool_calls" and r.stats.requests == 6 and r.stats.tool_calls == 4 and not r.findings


class ToolsSeen(FakeModel):
    def prepare(self, messages, tools):
        self.tools = [*getattr(self, "tools", []), [t.name for t in tools]]
        return super().prepare(messages, tools)


def test_answer_after_the_tool_call_limit_is_kept_and_says_it_was_capped(ws):
    model = ToolsSeen(READ * 5, answer(finding()))
    r = anyio.run(partial(investigate, ["What is the timeout?"], ws, model, Limits(max_tool_calls=3)))
    assert r.outcome == "limit_tool_calls" and r.stats.tool_calls == 3 and r.stats.requests == 2
    assert r.findings[0].evidence[0].valid and r.references_valid and r.error is None
    assert any("tool-call limit was reached" in w for w in r.warnings)
    final = model.seen[1]
    calls = [c.id for c in final[2].tool_calls]
    assert [m.tool_call_id for m in final[3:8]] == calls and [m.content for m in final[6:8]] == [loop.NOT_RUN] * 2
    assert final[-1].role == "user" and final[-1].content == loop.FINAL
    assert model.tools[0] == model.tools[1] == ["Read", "Grep", "Glob"]


@pytest.mark.parametrize(("capped", "status", "gaps", "outcome", "complete"), [
    (False, "answered", [], "done", True),
    (False, "answered", ["Retry branch unchecked"], "incomplete", False),
    (False, "insufficient", [], "done", True),
    (True, "answered", [], "limit_tool_calls", True),
    (True, "answered", ["Retry branch unchecked"], "limit_tool_calls", False),
    (True, "insufficient", [], "limit_tool_calls", False),
])
def test_final_answer_completeness(ws, capped, status, gaps, outcome, complete):
    from lemma.handoff import final_answer, project

    report, _ = run(ws, READ * (2 if capped else 1), answer(finding(status=status, coverage_gaps=gaps)),
                    max_tool_calls=1)
    assert report.outcome == outcome
    assert report.unanswered == ([] if complete else [1])
    assert report.references_valid is complete
    assert report.stats.requests == 2 and report.stats.tool_calls == 1
    (result,) = report.findings
    assert (result.status, result.coverage_gaps) == (status, gaps)
    assert result.evidence[0].valid and result.evidence[0].quote == "TIMEOUT = 45"
    handoff = final_answer(project(report.model_dump()))
    assert handoff["status"] == ("answered" if complete and status == "answered" else "insufficient")
    assert handoff["evidence"] == [{"file": "src/app.py", "line": 3}]


def test_unreadable_final_reply_still_says_which_cap(ws):
    r, _ = run(ws, READ * 2, "no json here", max_tool_calls=1)
    assert r.outcome == "limit_tool_calls" and not r.findings and r.error.startswith("after the tool-call limit")


def test_final_turn_cites_only_what_was_read(ws):
    r, _ = run(ws, [("Glob", {"pattern": "**/*.py"}), *READ], answer(finding()), max_tool_calls=1)
    assert r.outcome == "limit_tool_calls" and not r.findings[0].evidence[0].valid and not r.references_valid


def test_final_turn_keeps_the_aggregate_output_limit(ws):
    r, _ = run(ws, READ * 2, answer(finding()), max_tool_calls=1, max_total_output_tokens=10)
    assert r.outcome == "truncated" and r.stats.requests == 1 and not r.findings


class SlowSecondReply(FakeModel):
    async def complete(self, prompt, max_tokens, deadline):
        if self.seen:
            await anyio.sleep(5)
        return await super().complete(prompt, max_tokens, deadline)


def test_final_turn_keeps_the_original_deadline(ws):
    model = SlowSecondReply(READ * 2, answer(finding()))
    r = anyio.run(partial(investigate, ["What is the timeout?"], ws, model, Limits(max_tool_calls=1, max_seconds=0.5)))
    assert r.outcome == "limit_time" and r.stats.requests == 2 and not r.findings


def test_time_limit_and_cancel(ws):
    assert run(ws, READ, max_seconds=1e-9)[0].outcome == "limit_time"
    assert run(ws, READ, cancelled=True)[0].outcome == "cancelled"


def test_context_budget_stops_before_the_next_request(ws):
    events = []
    run(ws, READ, answer(finding()), log=events.append)
    first_prompt = next(event["prompt_tokens"] for event in events if event["event"] == "inference")
    r, _ = run(ws, READ, answer(finding()), context_budget=first_prompt + 32)
    assert r.outcome == "limit_context" and r.stats.requests == 1


@pytest.mark.parametrize("error,outcome", [(InferenceTimeout("slow"), "limit_time"), (ContextOverflow("full"), "limit_context"),
                                           (InferenceError("bad"), "inference_error"), (Unavailable("down"), "inference_error")])
def test_inference_failures(ws, error, outcome):
    r, _ = run(ws, error)
    assert r.outcome == outcome and r.error and r.stats.requests == 1


def test_retries_only_when_configured_and_useful(ws):
    r, _ = run(ws, Unavailable("down"), answer(finding()), inference_retries=1)
    assert r.outcome == "done" and r.stats.retries == 1
    assert run(ws, InferenceError("bad"), answer(finding()), inference_retries=1)[0].outcome == "inference_error"


def test_a_cut_off_reply_is_never_used(ws):
    r, _ = run(ws, Completion(Message("assistant", answer(finding())), truncated=True))
    assert r.outcome == "truncated" and not r.findings


def test_run_log(ws, tmp_path):
    r, _ = run(ws, READ, answer(finding()), log=RunLog(tmp_path / "logs"))
    (path,) = (tmp_path / "logs").iterdir()
    events = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in events] == ["start", "inference", "tool", "inference", "end"]
    assert events[-1]["run_id"] == r.run_id and events[0]["max_questions"] == 1


def test_unwritable_log_does_not_lose_the_answer(ws, tmp_path):
    (tmp_path / "file").write_text("")
    assert run(ws, answer(finding()), log=RunLog(tmp_path / "file"))[0].outcome == "done"


def test_search_omissions_survive_into_report_without_invalidating_citations(ws):
    r, _ = run(ws, [("Grep", {"pattern": "TIMEOUT"})], answer(finding()))
    assert r.references_valid
    assert any(w.startswith("Grep: INCOMPLETE:") for w in r.warnings)


def test_evidence_verification_reads_once_across_findings(ws, monkeypatch):
    original = ws.read_digest
    reads = []

    def read_digest(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(ws, "read_digest", read_digest)
    r, _ = run(ws, READ, answer(finding(1), finding(2, file="./src/app.py", line=7)),
               questions=("first", "second"), max_questions=2)
    assert r.references_valid and reads == ["src/app.py"]
