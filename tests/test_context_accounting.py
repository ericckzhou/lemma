import json

import anyio
import httpx
import pytest

from lemma.config import InferenceSettings
from lemma.deadline import Deadline
from lemma.inference import Message, OpenAICompatible, Prompt, ProviderCapacity, Tool


COUNT_PATH = "/v1/chat/completions/count_tokens"


def test_opt_in_counter_measures_the_same_multilingual_chat_prompt_that_generation_uses():
    calls = []

    def handle(request):
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path == COUNT_PATH:
            return httpx.Response(200, json={"input_tokens": 73})
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 73, "completion_tokens": 1},
        })

    async def run():
        model = OpenAICompatible(
            InferenceSettings(model="qwen4-test", prompt_token_count_path=COUNT_PATH),
            httpx.MockTransport(handle),
        )
        async with model._http:
            messages = [
                Message("user", "日本語, العربية, and emoji 🐱"),
                Message("assistant", raw={
                    "role": "assistant",
                    "tool_calls": [{"id": "read1", "function": {"name": "Read", "arguments": "{}"}}],
                }),
                Message("tool", "śźżśćół", tool_call_id="read1"),
            ]
            tools = [Tool("Read", "Read source", {"type": "object"})]
            prompt = model.prepare(messages, tools)
            counted = await model.measure(prompt, Deadline(3))
            assert counted.tokens == 73
            assert counted.verified_bound
            assert counted.estimated_tokens == prompt.tokens
            assert (await model.complete(counted, 32, Deadline(3))).input_tokens == 73
            assert calls == [
                (COUNT_PATH, prompt.body),
                ("/v1/chat/completions", {**prompt.body, "max_tokens": 32}),
            ]

    anyio.run(run)


@pytest.mark.parametrize("failure", ["unavailable", "missing", "redirect", "invalid", "oversized", "timeout"])
def test_optional_counter_failure_preserves_conservative_fallback(failure):
    requests = []

    def handle(request):
        requests.append(request.url.path)
        if failure == "unavailable":
            raise httpx.ConnectError("server unavailable")
        if failure == "missing":
            return httpx.Response(404)
        if failure == "redirect":
            return httpx.Response(307, headers={"Location": "/v1/chat/completions"})
        if failure == "oversized":
            return httpx.Response(200, content=b" " * 70_000)
        if failure == "timeout":
            raise httpx.ReadTimeout("counter unavailable")
        return httpx.Response(200, json={"input_tokens": True})

    async def run():
        model = OpenAICompatible(
            InferenceSettings(model="test", prompt_token_count_path=COUNT_PATH), httpx.MockTransport(handle),
        )
        async with model._http:
            prompt = model.prepare([Message("user", "漢字 🐱")], [])
            assert await model.measure(prompt, Deadline(3)) is prompt
            assert not prompt.verified_bound and prompt.estimated_tokens == prompt.tokens
            assert requests == [COUNT_PATH]
            if failure == "missing":
                assert await model.measure(prompt, Deadline(3)) is prompt
                assert requests == [COUNT_PATH]  # do not re-probe an unsupported endpoint

    anyio.run(run)


def test_fallback_accounts_for_full_wire_bytes_and_template_headroom():
    messages = [{"role": "system", "content": "é🪄" * 1000}]
    body = {"messages": messages, "tools": []}
    wire = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    prompt = Prompt.estimate(body)
    assert prompt.tokens == len(wire) + 256 + 16
    assert prompt.tokens > len(wire.decode())
    assert not prompt.verified_bound


def test_provider_usage_disagreement_disables_counter_for_later_requests():
    paths = []

    def handle(request):
        paths.append(request.url.path)
        if request.url.path == COUNT_PATH:
            return httpx.Response(200, json={"input_tokens": 73})
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 76, "completion_tokens": 1},
        })

    async def run():
        model = OpenAICompatible(
            InferenceSettings(model="test", prompt_token_count_path=COUNT_PATH), httpx.MockTransport(handle),
        )
        async with model._http:
            prompt = model.prepare([Message("user", "test")], [])
            measured = await model.measure(prompt, Deadline(3))
            assert (await model.complete(measured, 32, Deadline(3))).input_tokens == 76
            assert await model.measure(prompt, Deadline(3)) is prompt
            assert paths == [COUNT_PATH, "/v1/chat/completions"]

    anyio.run(run)


def test_strata_capacity_uses_exact_model_and_smallest_positive_context_claim():
    def handle(request):
        assert request.url.path == "/v1/models"
        assert request.method == "GET" and request.content == b""
        return httpx.Response(200, json={"data": [
            {"id": "another-model", "limit": {"context": 999, "output": 12}},
            {"id": "test", "limit": {"context": 65536, "output": 8192}, "context_length": 262144},
        ]})

    async def run():
        model = OpenAICompatible(
            InferenceSettings(model="test", context_window=32768), httpx.MockTransport(handle),
        )
        async with model._http:
            assert await model.discover_capacity(Deadline(3)) == ProviderCapacity(65536, 8192)
            assert model.context_window == 32768
            prompt = model.prepare([Message("user", "hello")], [])
            assert await model.measure(prompt, Deadline(3)) is prompt  # no Chat counter implied by Strata

    anyio.run(run)


def test_remote_endpoint_has_no_optional_metadata_calls():
    with pytest.raises(ValueError, match="requires a loopback"):
        InferenceSettings(model="test", base_url="https://example.net", allow_remote=True,
                          prompt_token_count_path=COUNT_PATH)

    async def run():
        model = OpenAICompatible(
            InferenceSettings(model="test", base_url="https://example.net", allow_remote=True),
            httpx.MockTransport(lambda _: pytest.fail("unexpected request")),
        )
        async with model._http:
            assert await model.discover_capacity(Deadline(3)) == ProviderCapacity()
            prompt = model.prepare([Message("user", "hello")], [])
            assert await model.measure(prompt, Deadline(3)) is prompt

    anyio.run(run)
