"""The report names the model the server said it used, beside the configured name."""


import anyio
import httpx
from conftest import answer, finding

from lemma.config import InferenceSettings, Limits
from lemma.deadline import Deadline
from lemma.inference import Message, OpenAICompatible
from lemma.loop import investigate


def reply(model):
    body = {"choices": [{"message": {"content": answer(finding(status="insufficient", evidence=[]))}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    return httpx.Response(200, json={**body, **({"model": model} if model is not None else {})})


def test_served_model_is_read_from_the_reply():
    async def run():
        for served, expected in (("served-id", "served-id"), (None, None), ("x" * 201, None), (7, None)):
            model = OpenAICompatible(InferenceSettings(adapter="openai", model="configured"),
                                     httpx.MockTransport(lambda request, s=served: reply(s)))
            async with model._http:
                prompt = model.prepare([Message("user", "q")], [])
                assert (await model.complete(prompt, 16, Deadline(3))).served_model == expected

    anyio.run(run)


def test_report_lists_served_models_and_keeps_the_configured_name(ws):
    model = OpenAICompatible(InferenceSettings(adapter="openai", model="configured"),
                             httpx.MockTransport(lambda request: reply("served-id")))

    async def run():
        async with model._http:
            return await investigate(["Synthetic question"], ws, model, Limits())

    report = anyio.run(run)
    assert report.stats.model == "configured"
    assert report.stats.served_models == ["served-id"]
