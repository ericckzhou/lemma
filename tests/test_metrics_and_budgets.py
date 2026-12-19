import json
from dataclasses import replace
from functools import partial

import anyio
import httpx
import pytest
from conftest import FakeModel, answer, finding

from lemma.config import InferenceSettings, Limits
from lemma.deadline import Deadline
from lemma.inference import InferenceError, Message, OpenAICompatible, Unavailable
from lemma.loop import TOOLS, investigate
from lemma.runlog import RunLog


EMPTY = answer(finding(status="insufficient", evidence=[]))
READ = [("Read", {"path": "src/app.py"})]


def test_wire_effort_and_usage_sources():
    async def go():
        for settings, expected, source in [
            (InferenceSettings(model="qwen4-test"), "low", "default"),
            (InferenceSettings(model="qwen4-test", reasoning_effort="high"), "high", "configured"),
            (InferenceSettings(model="qwen4-test", extra_body={"reasoning_effort": "off"}), "off", "legacy"),
            (InferenceSettings(model="qwen4-test", reasoning_effort="high",
                               extra_body={"reasoning_effort": "high"}), "high", "configured"),
            (InferenceSettings(model="m", adapter="openai"), None, "omitted"),
            (InferenceSettings(model="m", adapter="openai", reasoning_effort="medium"), "medium", "configured"),
        ]:
            def handler(request):
                body = json.loads(request.content)
                assert body.get("reasoning_effort") == expected
                assert ("reasoning_effort" in body) == (expected is not None)
                return httpx.Response(200, json={"choices": [{"message": {"content": EMPTY}}], "usage": {
                    "prompt_tokens": 10, "completion_tokens": 4,
                    "prompt_tokens_details": {"cached_tokens": 8},
                    "completion_tokens_details": {"reasoning_tokens": 3},
                }})

            adapter = OpenAICompatible(settings, httpx.MockTransport(handler))
            try:
                prompt = adapter.prepare([Message("user", "🙂"), Message("assistant", raw={"reasoning": "earlier"})], TOOLS)
                assert prompt.tokens > len("🙂") and not prompt.verified_bound
                assert adapter.effort_source == source
                result = await adapter.complete(prompt, 5, Deadline(2))
                assert (result.input_tokens, result.output_tokens, result.cached_tokens, result.reasoning_tokens) == (10, 4, 8, 3)
            finally:
                await adapter.aclose()

    anyio.run(go)


@pytest.mark.parametrize("opts", [
    {"reasoning_effort": "medium"},
    {"reasoning_effort": "high", "extra_body": {"reasoning_effort": "low"}},
    {"extra_body": {"reasoning_effort": None}},
    {"extra_body": {"max_completion_tokens": 99}},
    {"extra_body": {"n": 2}},
])
def test_effort_and_generation_overrides_are_rejected(opts):
    with pytest.raises(ValueError):
        InferenceSettings(model="qwen4-test", **opts)


@pytest.mark.parametrize("usage,expected", [
    (None, (None, None)),
    ({"prompt_tokens": 0, "completion_tokens": 0}, (0, 0)),
    ({"prompt_tokens": False, "completion_tokens": -1}, (None, None)),
    ({"prompt_tokens": "7", "completion_tokens": 1.5}, (None, None)),
    ("bad", (None, None)),
])
def test_malformed_usage_remains_unknown(usage, expected):
    async def go():
        adapter = OpenAICompatible(InferenceSettings(model="m"), httpx.MockTransport(
            lambda _: httpx.Response(200, json={"choices": [{"message": {"content": EMPTY}}], "usage": usage})))
        try:
            r = await adapter.complete(adapter.prepare([Message("user", "task")], TOOLS), 5, Deadline(2))
            assert (r.input_tokens, r.output_tokens) == expected
        finally:
            await adapter.aclose()

    anyio.run(go)


class MeteredModel(FakeModel):
    def __init__(self, *replies, outputs=(), verified=False):
        super().__init__(*replies)
        self.outputs, self.verified, self.attempts = list(outputs), verified, []

    def prepare(self, messages, tools):
        return replace(super().prepare(messages, tools), verified_bound=self.verified)

    async def complete(self, prompt, max_tokens, deadline):
        self.attempts.append((prompt, max_tokens))
        response = await super().complete(prompt, max_tokens, deadline)
        return replace(response, output_tokens=self.outputs.pop(0)) if self.outputs else response


def run(ws, model, log=lambda x: None, **limits):
    return anyio.run(partial(investigate, ["synthetic 🙂"], ws, model, Limits(**limits), log))


def test_context_checks_first_turn_and_reserves_output(ws):
    sample = MeteredModel(EMPTY)
    assert run(ws, sample).outcome == "done"
    size = sample.attempts[0][0].tokens
    blocked = MeteredModel(EMPTY)
    assert run(ws, blocked, context_budget=size).outcome == "limit_context"
    assert not blocked.attempts
    model = MeteredModel(EMPTY, outputs=[0])
    model.context_window = size + 7
    assert run(ws, model, context_budget=size + 15).outcome == "done"
    assert model.attempts[0][1] == 7


@pytest.mark.parametrize("first,requested,outcome", [
    (3, [8, 5], "done"), (0, [8, 8], "done"), (None, [8], "truncated"),
])
def test_output_accounting_reserves_unknown_usage(ws, first, requested, outcome):
    model = MeteredModel(READ, EMPTY, outputs=[first, 0])
    report = run(ws, model, max_total_output_tokens=8)
    assert [n for _, n in model.attempts] == requested and report.outcome == outcome
    assert bool(report.warnings) == (first is None)


def test_exact_aggregate_input_fails_closed_or_charges_each_dispatch(ws):
    blocked = MeteredModel(EMPTY)
    assert run(ws, blocked, max_total_input_tokens=10_000).outcome == "limit_context"
    assert not blocked.attempts
    calibrated = MeteredModel(READ, EMPTY, verified=True)
    run(ws, calibrated)
    first = calibrated.attempts[0][0].tokens
    retry = MeteredModel(Unavailable("connect"), READ, EMPTY, verified=True)
    report = run(ws, retry, max_total_input_tokens=first, inference_retries=1)
    assert report.outcome == "limit_context" and len(retry.attempts) == 2


def test_ambiguous_failure_charges_allowance_without_retry(ws):
    events = []
    model = MeteredModel(InferenceError("provider rejected after dispatch"), EMPTY)
    report = run(ws, model, events.append, max_total_output_tokens=20, inference_retries=1)
    failure = next(event for event in events if event["event"] == "inference_error")
    assert report.outcome == "inference_error" and len(model.attempts) == 1
    assert failure["output_charged"] == 20 and not failure["output_reported"]


@pytest.mark.parametrize("failure_mode", ["bytes", "disconnect", "structure"])
def test_rejected_http_body_charges_allowance_without_retry(ws, monkeypatch, failure_mode):
    from lemma import inference

    monkeypatch.setattr(inference, "MAX_RESPONSE_BYTES", 32)
    monkeypatch.setattr(inference, "MAX_JSON_DEPTH", 2)
    events = []

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            if failure_mode == "structure":
                yield b"[[[]]]"
                return
            yield b" " * 32
            if failure_mode == "disconnect":
                raise httpx.ConnectError("body connection failed")
            yield b" "

    async def check():
        adapter = OpenAICompatible(InferenceSettings(model="m"),
                                   httpx.MockTransport(lambda _: httpx.Response(200, stream=Body())))
        try:
            return await investigate(["question"], ws, adapter, Limits(max_total_output_tokens=20, inference_retries=1),
                                     events.append)
        finally:
            await adapter.aclose()

    report = anyio.run(check)
    failure = next(event for event in events if event["event"] == "inference_error")
    assert report.outcome == "inference_error" and report.stats.requests == 1
    assert report.stats.retries == 0 and report.warnings
    assert failure["output_charged"] == 20 and not failure["output_reported"]


def test_default_metrics_never_log_content(ws, repo, tmp_path, caplog, capsys):
    marker = "PRIVATE_MARKER_ONLY"
    ws.root = tmp_path / marker
    (repo / "notice.txt").write_text(marker, encoding="utf-8")
    model = MeteredModel([("Read", {"path": "notice.txt"}), (marker, {"pattern": marker})],
                         answer(finding(file="notice.txt", line=1, answer=marker)))
    log_dir = tmp_path / "metrics"
    result = anyio.run(investigate, [marker], ws, model, Limits(), RunLog(log_dir))
    assert result.findings[0].evidence[0].quote == marker
    provider = MeteredModel(InferenceError(marker))
    run(ws, provider, RunLog(log_dir))
    raw = "".join(path.read_text(encoding="utf-8") for path in log_dir.iterdir())
    assert marker not in raw and '"verification_seconds"' in raw and '"input_reported"' in raw
    unwritable = tmp_path / marker
    unwritable.write_text("")
    run(ws, MeteredModel(InferenceError(marker)), RunLog(unwritable))
    assert marker not in caplog.text + capsys.readouterr().err
