"""Prompt estimates anchored on provider-reported usage (the byte estimate overcounts several times)."""

import json
from functools import partial

import anyio
from conftest import FakeModel, answer, finding

from lemma import inference
from lemma.config import Limits
from lemma.inference import Completion, Message, ToolCall
from lemma.loop import investigate


def read(name, input_tokens, output_tokens=20):
    call = ToolCall("c0", "Read", json.dumps({"path": name}))
    return Completion(Message("assistant", "", [call]), input_tokens=input_tokens, output_tokens=output_tokens)


class Calibrating(FakeModel):
    estimate_messages = staticmethod(inference.estimate_messages)


def scenario(repo, ws, model_class, *, reported=True):
    for name in ("one.txt", "two.txt"):
        (repo / name).write_text("".join(f"line {n:04d} of synthetic content here\n" for n in range(240)), encoding="utf-8")
    usage = (lambda n: n) if reported else (lambda n: None)
    model = model_class(read("one.txt", usage(300)), read("two.txt", usage(2600)),
                        answer(finding(file="one.txt", line=1)))
    events = []
    limits = Limits(context_budget=16000, max_output_tokens=1000)
    report = anyio.run(partial(investigate, ["Synthetic question"], ws, model, limits, events.append))
    return report, events


def test_provider_usage_keeps_the_estimate_near_the_real_prompt(repo, ws):
    report, events = scenario(repo, ws, Calibrating)
    assert report.outcome == "done" and report.references_valid
    assert report.stats.requests == 3
    sources = [e["prompt_source"] for e in events if e["event"] == "inference"]
    assert sources == ["estimated", "calibrated", "calibrated"]
    last = [e for e in events if e["event"] == "inference"][-1]
    assert last["prompt_tokens"] < last["estimated_prompt_tokens"]


def test_the_plain_byte_estimate_alone_stops_the_same_investigation(repo, ws):
    report, _ = scenario(repo, ws, FakeModel)
    assert report.outcome == "limit_context"


def test_unreported_usage_falls_back_to_the_byte_estimate(repo, ws):
    report, events = scenario(repo, ws, Calibrating, reported=False)
    assert report.outcome == "limit_context"
    assert {e["prompt_source"] for e in events if e["event"] == "inference"} == {"estimated"}
