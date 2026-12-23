import json
import subprocess
from pathlib import Path

import anyio
import httpx
import pytest
from conftest import FakeModel, answer, finding
from mcp.shared.memory import create_connected_server_and_client_session as connect

from lemma import config, inference, server
from lemma.config import InferenceSettings
from lemma.deadline import Deadline
from lemma.inference import ContextOverflow, InferenceError, InferenceTimeout, Message, OpenAICompatible, Tool, Unavailable

S = InferenceSettings(model="qwen4-test", extra_body={"reasoning_effort": "high", "model": "cannot override"})
MESSAGES = [Message("system", "s"), Message("assistant", raw={"role": "assistant", "content": None, "reasoning": "kept"}), Message("tool", "out", tool_call_id="c1")]


def ask(handler, settings=S):
    async def go():
        adapter = OpenAICompatible(settings, httpx.MockTransport(handler))
        try:
            prompt = adapter.prepare(MESSAGES, [Tool("Read", "d", {"type": "object"})])
            return await adapter.complete(prompt, 50, Deadline(5))
        finally:
            await adapter.aclose()

    return anyio.run(go)


def reply(status=200, **body):
    return lambda request: httpx.Response(status, json=body)


def test_request_and_reply():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content), path=request.url.path, auth=request.headers.get("authorization"))
        call = {"id": "c9", "type": "function", "function": {"name": "Read", "arguments": '{"path": "x"}'}}
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}, "finish_reason": "tool_calls"}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})

    r = ask(handler)
    assert (sent["path"], sent["model"], sent["max_tokens"], sent["reasoning_effort"], sent["auth"]) == ("/v1/chat/completions", "qwen4-test", 50, "high", None)
    assert sent["messages"] == [{"role": "system", "content": "s"}, MESSAGES[1].raw, {"role": "tool", "content": "out", "tool_call_id": "c1"}]
    assert sent["tools"] == [{"type": "function", "function": {"name": "Read", "description": "d", "parameters": {"type": "object"}}}]
    assert (r.message.content, r.message.tool_calls[0].name, r.input_tokens, r.output_tokens, r.truncated) == ("", "Read", 7, 3, False)


def test_truncated_reply():
    assert ask(reply(choices=[{"message": {"content": "x"}, "finish_reason": "length"}])).truncated


@pytest.mark.parametrize("headers,extra,status,reads,error", [
    ({}, b"", 200, 2, None),
    ({}, b" ", 503, 3, "exceeded the byte limit"),
    ({"Content-Length": "1"}, b" ", 200, 3, "exceeded the byte limit"),
    ({"Content-Length": "1024"}, b"", 200, 0, "exceeded the byte limit"),
    ({"Content-Encoding": "gzip"}, b"", 200, 0, "unsupported response encoding"),
])
def test_inference_response_body_limit(monkeypatch, headers, extra, status, reads, error):
    body = json.dumps({"choices": [{"message": {"content": "ok", "reasoning": "思考"}}]}).encode()
    monkeypatch.setattr(inference, "MAX_RESPONSE_BYTES", len(body))
    chunks_read = []
    closed = []

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            for chunk in (body[:10], body[10:], extra):
                if chunk:
                    chunks_read.append(chunk)
                    yield chunk

        async def aclose(self):
            closed.append(True)

    def handler(request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(status, headers=headers, stream=Body())

    if error:
        with pytest.raises(InferenceError, match=error) as exc:
            ask(handler)
        assert not exc.value.retryable
    else:
        assert ask(handler).message.raw["reasoning"] == "思考"
    assert len(chunks_read) == reads
    assert closed == [True]


@pytest.mark.parametrize("limit,threshold,at_limit,over_limit,error", [
    ("MAX_JSON_DEPTH", 3, '{"x":[{}]}', '{"x":[[{}]]}', "nesting"),
    ("MAX_JSON_CONTAINER_ENTRIES", 2, '{"a":1,"b":2}', '{"a":1,"b":2,"c":3}', "container entry"),
    ("MAX_JSON_CONTAINER_ENTRIES", 2, '[{}, []]', '[{}, [], null]', "container entry"),
    ("MAX_JSON_VALUES", 5, '{"a":[1,2],"b":{}}', '{"a":[1,2],"b":{"c":3}}', "value"),
])
def test_json_structure_exact_limits(monkeypatch, limit, threshold, at_limit, over_limit, error):
    monkeypatch.setattr(inference, limit, threshold)
    inference._check_json_structure(at_limit)
    with pytest.raises(InferenceError, match=error):
        inference._check_json_structure(over_limit)


def test_json_structure_limit_precedes_standard_decoder(monkeypatch):
    monkeypatch.setattr(inference, "MAX_JSON_DEPTH", 2)

    def must_not_decode(*args, **kwargs):
        pytest.fail("a response beyond the structure limit reached json.loads")

    monkeypatch.setattr(inference.json, "loads", must_not_decode)
    with pytest.raises(InferenceError, match="nesting limit"):
        ask(lambda _: httpx.Response(200, content=b"[[[]]]"))


def test_json_structure_ignores_punctuation_inside_provider_strings():
    text = 'Reasoning: {"quoted": "[{},]"}, backslash \\ and 😶'
    call = {"id": "c1", "function": {"name": "Read", "arguments": '{"path":"src/app.py"}'}}
    body = json.dumps({
        "choices": [{"message": {"reasoning_content": text, "tool_calls": [call]}}],
        "usage": {"prompt_tokens": 15, "completion_tokens": 12,
                  "completion_tokens_details": {"reasoning_tokens": 9}},
    }, ensure_ascii=False).encode("utf-16")
    result = ask(lambda _: httpx.Response(200, content=body))
    assert result.message.raw["reasoning_content"] == text
    assert result.message.tool_calls[0].arguments == call["function"]["arguments"]
    assert (result.input_tokens, result.output_tokens, result.reasoning_tokens) == (15, 12, 9)


@pytest.mark.parametrize("handler,error,retryable", [
    (reply(400, error="prompt is too long: 140000 tokens > 130000 maximum"), ContextOverflow, False),
    (reply(400, error="unknown model"), InferenceError, False),
    (reply(503, error="starting"), InferenceError, False),
    (reply(200, nothing=1), InferenceError, False),
    (reply(200, choices=[{"message": None}]), InferenceError, False),
    (lambda request: httpx.Response(200, text="<html>"), InferenceError, False)])
def test_server_errors(handler, error, retryable):
    with pytest.raises(error) as e:
        ask(handler)
    assert e.type is error and e.value.retryable == retryable


@pytest.mark.parametrize("adapter,detail,error", [
    ("openai", "maximum context length exceeded", ContextOverflow),
    ("openai", "prompt is too long", InferenceError),
    ("strata", "prompt is too long", ContextOverflow),
    ("strata", "maximum context length exceeded", InferenceError),
])
def test_overflow_policy_uses_configured_adapter(adapter, detail, error):
    settings = InferenceSettings(model="qwen4-test", adapter=adapter)
    with pytest.raises(error) as exc:
        ask(reply(413, error=detail), settings)
    assert type(exc.value) is error


@pytest.mark.parametrize("encoding,prefix,error", [
    ("utf-8", 497, ContextOverflow),
    ("utf-16", 497, ContextOverflow),
    ("utf-8", 501, InferenceError),
])
def test_context_overflow_inspects_500_decoded_characters(encoding, prefix, error):
    marker = "prompt is too long"
    text = "€" * (prefix - len(marker)) + marker
    with pytest.raises(error) as exc:
        ask(lambda _: httpx.Response(413, headers={"Content-Type": f"text/plain; charset={encoding}"},
                                    content=text.encode(encoding)))
    assert type(exc.value) is error


@pytest.mark.parametrize("raised,error", [(httpx.ConnectError("no"), Unavailable), (httpx.ReadTimeout("slow"), InferenceTimeout),
                                          (httpx.ReadError("interrupted after dispatch"), InferenceError)])
def test_connection_errors(raised, error):
    def handler(request):
        raise raised

    with pytest.raises(error):
        ask(handler)


@pytest.mark.parametrize("url,ok", [("http://127.0.0.1:8081", True), ("http://localhost:1", True), ("http://[::1]:1", True), ("https://api.example.com", False),
                                    ("http://127.0.0.1.example.com", False), ("http://127.0.0.1@example.com", False), ("http://192.168.1.5", False)])
def test_model_server_must_be_local_unless_allowed(url, ok):
    if not ok:
        with pytest.raises(ValueError):
            InferenceSettings(model="m", base_url=url)
    assert InferenceSettings(model="m", base_url=url, allow_remote=not ok)


def test_example_config_loads_and_typos_are_errors(tmp_path):
    s = config.load(Path(__file__).parents[1] / "lemma.example.toml")
    assert s.approved_roots == [] and s.limits == config.Limits()
    (tmp_path / "c.toml").write_text('[inference]\nmodel = "m"\n[limits]\nmax_tool_cals = 5\n')
    with pytest.raises(ValueError):
        config.load(tmp_path / "c.toml")


def test_mcp_tool_end_to_end(repo, settings, tmp_path):
    async def go():
        model = FakeModel([("Read", {"path": "src/app.py"})], answer(finding()))
        async with connect(server.build(settings, model, git_sha="a" * 40, git_dirty=True)._mcp_server) as client:
            (tool,) = (await client.list_tools()).tools
            ok = await client.call_tool("investigate", {"root": str(repo), "questions": ["timeout?"]})
            refused = await client.call_tool("investigate", {"root": str(tmp_path), "questions": ["timeout?"]})
            many = await client.call_tool("investigate", {"root": str(repo), "questions": ["a", "b"]})
            return tool, ok, refused, many

    tool, ok, refused, many = anyio.run(go)
    assert tool.name == "investigate" and tool.annotations.readOnlyHint and "at most 1" in tool.description
    assert not ok.isError and ok.structuredContent["references_valid"] and ok.structuredContent["stats"]["model"] == "fake"
    assert ok.structuredContent["stats"]["lemma_git_sha"] == "a" * 40
    assert ok.structuredContent["stats"]["lemma_git_dirty"] is True
    assert ok.structuredContent["stats"]["effective_context_window"] == 100_000
    assert ok.structuredContent["stats"]["rejected_prompt_estimate"] is None
    rows = [json.loads(line) for path in settings.log_dir.glob("*.jsonl") for line in path.read_text().splitlines()]
    metrics = [row for row in rows if row["run_id"] == ok.structuredContent["run_id"]]
    assert metrics and all(row["lemma_git_sha"] == "a" * 40 and row["lemma_git_dirty"] is True
                           for row in metrics if row["event"] != "tool")
    assert refused.isError and "approved" in refused.content[0].text
    assert many.isError and "between 1 and 1" in many.content[0].text


def test_declared_exclusions_reach_the_run_through_the_tool(repo, settings):
    async def go():
        model = FakeModel([("Read", {"path": "src/app.py"})],
                          answer(finding(out_of_scope=[{"exclusion": 1, "note": "Not followed."}])))
        async with connect(server.build(settings, model)._mcp_server) as client:
            return await client.call_tool("investigate", {"root": str(repo), "questions": ["timeout?"],
                                                          "out_of_scope": ["Callers."]})

    report = anyio.run(go).structuredContent
    assert report["outcome"] == "done" and report["references_valid"]
    assert report["findings"][0]["out_of_scope"] == [{"exclusion": 1, "declared": "Callers.", "note": "Not followed."}]


def test_version_reports_checkout_without_loading_config(monkeypatch, capsys):
    monkeypatch.setattr(server, "version", lambda name: "0.1.0")
    monkeypatch.setattr(server.sys, "argv", ["lemma-mcp", "--version", "--config", "missing.toml"])
    printed = []
    for revision in [("a" * 40, True), ("a" * 40, False), ("a" * 40, None), (None, None)]:
        monkeypatch.setattr(server, "loaded_revision", lambda: revision)
        server.main()
        printed.append(capsys.readouterr().out)

    assert printed == [f"lemma-mcp 0.1.0 (git {'a' * 40}, dirty)\n", f"lemma-mcp 0.1.0 (git {'a' * 40}, clean)\n",
                       f"lemma-mcp 0.1.0 (git {'a' * 40}, changes unknown)\n", "lemma-mcp 0.1.0 (git unavailable)\n"]


@pytest.mark.parametrize("status, dirty", [("", False), (" M src/lemma/secret_name.py\n?? notes.txt\n", True),
                                           (None, None)])
def test_loaded_revision_reports_changes_without_filenames_and_unknown_as_unknown(tmp_path, monkeypatch, status, dirty):
    (tmp_path / ".git").mkdir()
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(kwargs)
        if "rev-parse" in argv:
            return subprocess.CompletedProcess(argv, 0, "b" * 40 + "\n", "")
        if status is None:
            raise subprocess.CalledProcessError(128, argv)
        return subprocess.CompletedProcess(argv, 0, status, "")

    monkeypatch.setattr(server.subprocess, "run", fake_run)

    assert server.loaded_revision(tmp_path) == ("b" * 40, dirty)
    assert len(calls) == 2 and all(call["stdin"] is subprocess.DEVNULL for call in calls)


def test_loaded_revision_is_unknown_without_a_checkout_or_git(tmp_path, monkeypatch):
    def fail(argv, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(server.subprocess, "run", fail)
    assert server.loaded_revision(tmp_path) == (None, None)
    (tmp_path / ".git").mkdir()
    assert server.loaded_revision(tmp_path) == (None, None)  # an unknown revision is never reported as clean
