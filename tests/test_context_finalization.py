import json
from functools import partial

import anyio
import pytest
from conftest import FakeModel, answer, finding

from lemma.config import Limits
from lemma.inference import Completion, ContextOverflow, InferenceTimeout, Message, ProviderCapacity, ToolCall
from lemma.loop import ASK, FINAL_CONTEXT, FINAL_MESSAGE_HEADROOM, FINAL_REPORT_TOKENS, investigate
from lemma.runlog import RunLog


class MeteredModel(FakeModel):
    async def complete(self, prompt, max_tokens, deadline):
        self.allowances = [*getattr(self, "allowances", []), max_tokens]
        return await super().complete(prompt, max_tokens, deadline)


def run(ws, model, *, log=lambda event: None, questions=("Synthetic audit",), **limits):
    return anyio.run(partial(investigate, list(questions), ws, model, Limits(**limits), log))


@pytest.mark.parametrize("oversize", ["Read", "Grep"])
def test_large_tool_batch_preserves_report_room_and_citation_visibility(ws, repo, oversize):
    fixture = repo / "source.txt"
    fixture.write_text("".join(f"entry {n}: 雨 · café · 🎵\n" for n in range(800)), encoding="utf-8")
    call = {"path": "source.txt"}
    if oversize == "Grep":
        call["pattern"] = "entry"
    first = [("Read", {"path": "src/app.py", "offset": 3, "limit": 1})]
    model = MeteredModel(first, [(oversize, call)], answer(finding(coverage_gaps=["Other lines not investigated."])))
    events = []

    report = run(ws, model, log=events.append, context_budget=9000)

    assert report.outcome == "limit_context"
    assert report.unanswered == [1] and not report.references_valid
    assert report.findings[0].evidence[0].valid
    assert report.findings[0].coverage_gaps == ["Other lines not investigated."]
    assert model.allowances[-1] >= FINAL_REPORT_TOKENS
    assert model.seen[-1][:-1] == model.seen[-2]
    assert model.seen[-1][-1].content == FINAL_CONTEXT
    assert "source.txt" not in ws.seen
    rejection = next(event for event in events if event["event"] == "context")
    assert rejection["category"] == "final_reserve"
    assert rejection["prompt_tokens"] + rejection["reserved_final_tokens"] > 9000
    assert report.stats.effective_context_window == rejection["effective_context_window"] == 9000
    assert report.stats.rejected_prompt_estimate == rejection["estimated_prompt_tokens"]
    # The gate compares the calibrated count, not the raw estimate, against window - reserve - headroom.
    assert report.stats.rejected_prompt_tokens == rejection["prompt_tokens"] > rejection["prompt_limit"]
    assert report.stats.rejected_prompt_limit == rejection["prompt_limit"] == (
        9000 - rejection["reserved_final_tokens"] - FINAL_MESSAGE_HEADROOM)
    assert report.stats.requests == 3


def test_context_discovery_and_diagnostics_are_distinct(ws, tmp_path):
    class Discovered(MeteredModel):
        context_window = 12000

        async def discover_capacity(self, deadline):
            return ProviderCapacity(context_window=10000, max_output_tokens=2000)

    secret = "PRIVATE-Q-72fd"
    log = RunLog(tmp_path / "metrics")
    model = Discovered(answer(finding(status="insufficient", evidence=[])))
    report = run(ws, model, questions=(secret,), context_budget=11000, log=log)
    assert report.outcome == "done"
    assert report.stats.effective_context_window == 10000
    assert report.stats.rejected_prompt_estimate is None
    assert report.stats.rejected_prompt_tokens is None and report.stats.rejected_prompt_limit is None
    content = log.path.read_text(encoding="utf-8")
    assert secret not in content
    request = next(row for row in map(json.loads, content.splitlines()) if row["event"] == "inference")
    assert request["provider_context_window"] == 10000
    assert request["configured_context_window"] == 12000
    assert request["effective_context_window"] == 10000
    assert request["context_budget"] == 11000
    assert request["reserved_final_tokens"] == request["requested_output_tokens"] == 2000
    assert request["prompt_source"] == "estimated"
    assert request["estimated_prompt_tokens"] == request["prompt_tokens"] > request["input_tokens"]


@pytest.mark.parametrize(("failure", "outcome"), [
    (InferenceTimeout("stopped"), "limit_time"),
    (ContextOverflow("provider context limit"), "limit_context"),
])
def test_checkpoint_precedes_tool_execution_and_survives_failure(ws, failure, outcome):
    checkpoint = answer(finding(1, coverage_gaps=["Retry behaviour unchecked."]), finding(2, file="README.md", line=1))
    next_tool = ToolCall("next", "Read", '{"path":"README.md"}')
    model = MeteredModel([("Read", {"path": "src/app.py"})],
                         Completion(Message("assistant", checkpoint, [next_tool]), input_tokens=100, output_tokens=10),
                         failure)

    report = run(ws, model, questions=("First", "Second"), max_questions=2)

    assert report.outcome == outcome
    assert report.unanswered == [1, 2] and not report.references_valid
    assert [f.question for f in report.findings] == [1]
    assert report.findings[0].evidence[0].quote == "TIMEOUT = 45"
    assert report.findings[0].coverage_gaps == ["Retry behaviour unchecked."]


@pytest.mark.parametrize("text", [answer(finding()) + answer(), answer(finding(), finding(answer="30 seconds"))])
def test_ambiguous_checkpoint_records_nothing(ws, text):
    call = ToolCall("next", "Read", '{"path":"README.md"}')
    model = MeteredModel([("Read", {"path": "src/app.py"})], Completion(Message("assistant", text, [call])),
                         InferenceTimeout("timeout"))
    report = run(ws, model)
    assert report.outcome == "limit_time" and not report.findings


def test_ambiguous_final_preserves_context_limit(ws, repo):
    (repo / "wide.txt").write_text(("x" * 100 + "\n") * 100)
    model = MeteredModel([("Read", {"path": "src/app.py"})], [("Read", {"path": "wide.txt"})],
                         answer(finding()) + answer())
    report = run(ws, model, context_budget=9000)
    assert report.outcome == "limit_context" and not report.findings and report.unanswered == [1]


def test_context_finalization_cannot_replace_a_valid_checkpoint_with_abstention(ws, repo):
    (repo / "wide.txt").write_text("".join(f"{n}: {'é漢' * 40}\n" for n in range(100)), encoding="utf-8")
    checkpoint = Completion(Message("assistant", answer(finding()), [ToolCall("wide", "Read", '{"path":"wide.txt"}')]),
                            input_tokens=100, output_tokens=10)
    model = MeteredModel([("Read", {"path": "src/app.py"})], checkpoint, answer(finding(status="insufficient", evidence=[])))

    report = run(ws, model, context_budget=9000)

    assert report.outcome == "limit_context" and not report.references_valid
    assert report.findings[0].status == "answered" and report.findings[0].coverage_gaps
    assert report.findings[0].evidence[0].valid
    assert report.stats.rejected_prompt_estimate > report.stats.effective_context_window
    assert report.stats.rejected_prompt_tokens > report.stats.rejected_prompt_limit


def test_final_answer_with_coverage_gaps_is_incomplete_even_with_valid_citations(ws):
    model = MeteredModel([("Read", {"path": "src/app.py"})],
                         answer(finding(coverage_gaps=["Caller behavior remains unverified."])))

    report = run(ws, model)

    assert report.outcome == "incomplete" and report.unanswered == [1]
    assert not report.references_valid and report.findings[0].evidence[0].valid
    assert report.findings[0].coverage_gaps == ["Caller behavior remains unverified."]


CALLERS = "Callers outside src/."


@pytest.mark.parametrize(("declared", "extra", "outcome"), [
    ([CALLERS], {"out_of_scope": [{"exclusion": 1, "note": "Other callers."}]}, "done"),
    ([CALLERS], {"out_of_scope": [{"exclusion": 1, "note": "Other callers."}], "coverage_gaps": ["Retries."]}, "incomplete"),
    ([CALLERS], {"coverage_gaps": ["Other callers."]}, "incomplete"),  # only the model's explicit link excuses a gap
    ([CALLERS], {"out_of_scope": [{"exclusion": 2, "note": "Other callers."}]}, "incomplete"),
    ([CALLERS], {"out_of_scope": [{"exclusion": 0, "note": "Other callers."}]}, "incomplete"),
    ([CALLERS], {"out_of_scope": [{"exclusion": True, "note": "Other callers."}]}, "incomplete"),
    ([CALLERS], {"out_of_scope": [{"exclusion": 1, "note": " "}]}, "incomplete"),
    ([CALLERS], {"out_of_scope": ["Other callers."]}, "incomplete"),
    ([], {"out_of_scope": [{"exclusion": 1, "note": "Other callers."}]}, "incomplete"),
])
def test_only_a_declared_exclusion_excuses_unchecked_work(ws, declared, extra, outcome):
    model = MeteredModel([("Read", {"path": "src/app.py"})], answer(finding(**extra)))
    report = anyio.run(partial(investigate, ["Synthetic audit"], ws, model, Limits(), out_of_scope=declared))
    assert report.outcome == outcome
    assert report.references_valid == (outcome == "done") and report.unanswered == ([] if outcome == "done" else [1])
    assert bool(report.findings[0].coverage_gaps) == (outcome == "incomplete")
    if outcome == "done":
        assert [n.model_dump() for n in report.findings[0].out_of_scope] == [
            {"exclusion": 1, "declared": CALLERS, "note": "Other callers."}]
        assert report.warnings == [f"question 1: not checked, excluded by the caller: {CALLERS}"]


def test_exclusions_excuse_neither_bad_citations_nor_missing_answers(ws):
    note = {"out_of_scope": [{"exclusion": 1, "note": "Other callers."}]}
    for reply, outcome in ((answer(finding(line=999, **note)), "done"), (answer(), "incomplete")):
        report = anyio.run(partial(investigate, ["Synthetic audit"], ws, MeteredModel(reply), Limits(), out_of_scope=[CALLERS]))
        assert report.outcome == outcome and not report.references_valid


def test_the_prompt_names_exclusions_only_when_declared(ws):
    def asked(declared):
        model = MeteredModel(answer(finding(status="insufficient", evidence=[])))
        anyio.run(partial(investigate, ["Synthetic audit"], ws, model, Limits(), out_of_scope=declared))
        return model.seen[0][1].content
    plain = asked([])
    assert plain == ASK.format(questions="1. Synthetic audit")
    assert asked(["The {name} field.", CALLERS]).startswith(plain)
    assert f"1. The {{name}} field.\n2. {CALLERS}" in asked(["The {name} field.", CALLERS])
    with pytest.raises(ValueError):
        asked([" "])


def test_calls_after_an_overflowing_result_in_the_same_turn_are_not_run(ws, repo):
    (repo / "big.txt").write_text("".join(f"entry {n}: synthetic\n" for n in range(800)), encoding="utf-8")
    batch = [("Read", {"path": "big.txt"}), ("Read", {"path": "README.md"}), ("Read", {"path": "src/app.py"})]
    model = MeteredModel(batch, answer(finding(status="insufficient", evidence=[])))

    report = run(ws, model, context_budget=9000)

    assert report.outcome == "limit_context"
    assert report.stats.tool_calls == 1  # README.md and src/app.py were never read
    assert "README.md" not in ws.seen and "big.txt" not in ws.seen


def test_hard_context_rejection_records_unsent_estimate_without_prompt_content(ws, tmp_path):
    log = RunLog(tmp_path / "metrics")
    model = MeteredModel(answer(finding()))
    marker = "PRIVATE-TEST-QUESTION"

    report = run(ws, model, questions=(marker,), context_budget=100, log=log)

    assert report.outcome == "limit_context" and report.stats.requests == 0 and not model.seen
    content = log.path.read_text(encoding="utf-8")
    assert marker not in content
    _, rejection, end = map(json.loads, content.splitlines())
    assert rejection["category"] == "rejected"
    assert rejection["prompt_tokens"] == rejection["estimated_prompt_tokens"] > 100
    assert rejection["prompt_limit"] == 99  # a prompt must leave at least one token to generate
    assert end["effective_context_window"] == 100
    assert end["rejected_prompt_estimate"] == report.stats.rejected_prompt_estimate == rejection["prompt_tokens"]
    assert end["rejected_prompt_tokens"] == rejection["prompt_tokens"] and end["rejected_prompt_limit"] == 99
