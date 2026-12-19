"""Model-agnostic inference through an OpenAI-compatible transport."""

import codecs
import json
import re
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Protocol

import anyio
import httpx

from .config import InferenceSettings
from .deadline import Deadline


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON, exactly as the model wrote it


@dataclass
class Message:
    role: str  # system | user | assistant | tool
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    raw: Any = None  # the adapter's own form of a reply, sent back unchanged on the next turn


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict


@dataclass
class Completion:
    message: Message
    truncated: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None


@dataclass(frozen=True)
class Prompt:
    body: dict
    tokens: int
    verified_bound: bool = False

    @classmethod
    def estimate(cls, body: dict) -> "Prompt":
        # Count the UTF-8 wire representation with per-entry and fixed template headroom.
        # This deliberately overestimates typical text. Provider templates can add unseen tokens.
        payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        framing = 256 + 16 * (len(body["messages"]) + len(body["tools"]))
        return cls(body, len(payload) + framing)


def chat_body(model: str, messages: list[Message], tools: list[Tool]) -> dict:
    return {"model": model, "messages": [_wire(m) for m in messages],
            "tools": [{"type": "function", "function": vars(t)} for t in tools]}


def _wire(m: Message) -> dict:
    if m.raw is not None:
        return m.raw
    return {"role": m.role, "content": m.content, **({"tool_call_id": m.tool_call_id} if m.tool_call_id else {})}


def _usage_count(usage: object, key: str, ceiling: int = (1 << 53) - 1) -> int | None:
    value = usage.get(key) if isinstance(usage, dict) else None
    return value if type(value) is int and 0 <= value <= ceiling else None


class InferenceError(Exception):
    retryable = False


class Unavailable(InferenceError):
    """The connection failed before dispatch."""

    retryable = True


class InferenceTimeout(InferenceError):
    pass


class ContextOverflow(InferenceError):
    pass


class Inference(Protocol):
    model: str
    context_window: int | None
    reasoning_effort: str | None
    effort_source: str

    def prepare(self, messages: list[Message], tools: list[Tool]) -> Prompt: ...

    async def complete(self, prompt: Prompt, max_tokens: int, deadline: Deadline) -> Completion: ...


_OVERFLOW_MARKERS = {
    "openai": ("context_length_exceeded", "context length", "context window"),
    "strata": ("prompt is too long", "exceeds the context window", "context_length_exceeded"),
}
# Allows 128 wire bytes per token across the default 100,000-token
# context budget, with room for the response envelope.
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_JSON_DEPTH = 32
MAX_JSON_CONTAINER_ENTRIES = 4096
MAX_JSON_VALUES = 32768
_JSON_STRUCTURE = re.compile(r'["{},\[\]]')
_JSON_STRING_CONTROL = re.compile(r'["\\]')
_JSON_EMPTY_TAIL = re.compile(r"[ \t\n\r]*[}\]]")


def _check_json_structure(text: str) -> None:
    """Bound the shape of valid JSON before the standard decoder allocates its objects."""
    entries: list[int] = []
    values = 1  # The root. Each array item or object member contributes one more value.
    pos = 0
    while token := _JSON_STRUCTURE.search(text, pos):
        char = token[0]
        pos = token.end()
        if char == '"':
            # Skip escaped characters and punctuation inside strings. json.loads
            # handles syntax validation, including escape sequences.
            while control := _JSON_STRING_CONTROL.search(text, pos):
                pos = control.end()
                if control[0] == '"':
                    break
                pos += 1
            else:
                raise ValueError("unterminated JSON string")
        elif char in "[{":
            if len(entries) >= MAX_JSON_DEPTH:
                raise InferenceError("the model response exceeded the JSON nesting limit")
            count = int(_JSON_EMPTY_TAIL.match(text, pos) is None)
            entries.append(count)
            values += count
        elif char in "]}":
            if not entries:
                raise ValueError("unexpected JSON container end")
            entries.pop()
        elif entries:  # Comma separating items or members.
            entries[-1] += 1
            if entries[-1] > MAX_JSON_CONTAINER_ENTRIES:
                raise InferenceError("the model response exceeded the JSON container entry limit")
            values += 1
        if values > MAX_JSON_VALUES:
            raise InferenceError("the model response exceeded the JSON value limit")


class OpenAICompatible:
    """Any server with /v1/chat/completions."""

    def __init__(self, settings: InferenceSettings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.model, self.context_window = settings.model, settings.context_window
        self.reasoning_effort, self.effort_source = settings.effort()
        self._overflow_markers = _OVERFLOW_MARKERS[settings.adapter]
        self.extra = {k: v for k, v in settings.extra_body.items() if k != "reasoning_effort"}
        if self.reasoning_effort is not None:
            self.extra["reasoning_effort"] = self.reasoning_effort
        # trust_env=False: no proxy from the environment sees the code, and no .netrc sign-in is sent.
        self._http = httpx.AsyncClient(base_url=settings.base_url, trust_env=False, transport=transport)

    async def aclose(self) -> None:
        await self._http.aclose()

    def prepare(self, messages: list[Message], tools: list[Tool]) -> Prompt:
        extra = {k: v for k, v in self.extra.items() if k != "max_tokens"}
        try:
            return Prompt.estimate({**extra, **chat_body(self.model, messages, tools)})
        except (TypeError, ValueError) as exc:
            raise InferenceError("the model request could not be serialized") from exc

    async def complete(self, prompt: Prompt, max_tokens: int, deadline: Deadline) -> Completion:
        body = {**prompt.body, "max_tokens": max_tokens}
        r = None
        try:
            request = await anyio.to_thread.run_sync(partial(self._http.build_request, "POST", "/v1/chat/completions",
                                                              json=body, headers={"Accept-Encoding": "identity"},
                                                              timeout=deadline.check()))
            deadline.check()
            await anyio.lowlevel.checkpoint_if_cancelled()
            r = await self._http.send(request, stream=True)
            try:
                payload = await self._read_response(r, deadline)
            finally:
                # Release the transport even when cancellation interrupts response-body IO.
                with anyio.CancelScope(shield=True):
                    await r.aclose()
        except httpx.TimeoutException as exc:
            raise InferenceTimeout("the model did not answer in time") from exc
        except httpx.ConnectError as exc:
            if r is None:
                raise Unavailable("could not reach the model server") from exc
            raise InferenceError("the model response failed after dispatch") from exc
        except httpx.HTTPError as exc:
            # A request may already be occupying a backend slot. Avoid dispatching a retry.
            raise InferenceError("the model request failed after possible dispatch") from exc
        return await anyio.to_thread.run_sync(self._decode, r, payload)

    @staticmethod
    async def _read_response(r: httpx.Response, deadline: Deadline) -> bytes | bytearray:
        if r.headers.get("content-encoding", "identity").strip().lower() != "identity":
            raise InferenceError("the model server returned an unsupported response encoding")
        try:
            declared = int(r.headers.get("content-length", "0"))
        except ValueError:
            declared = 0
        if declared > MAX_RESPONSE_BYTES:
            raise InferenceError("the model response exceeded the byte limit")
        # Injected transports can supply an already buffered response.
        if r.is_stream_consumed:
            if len(r.content) > MAX_RESPONSE_BYTES:
                raise InferenceError("the model response exceeded the byte limit")
            return r.content
        payload = bytearray()
        async for chunk in r.aiter_raw():
            deadline.check()
            if len(chunk) > MAX_RESPONSE_BYTES - len(payload):
                raise InferenceError("the model response exceeded the byte limit")
            payload.extend(chunk)
        return payload

    def _decode(self, response: httpx.Response, payload: bytes | bytearray) -> Completion:
        status = response.status_code
        if status != 200:
            if status in (400, 413):
                chunks = (payload[i:i + 1024] for i in range(0, len(payload), 1024))
                detail = ""
                for text in codecs.iterdecode(chunks, response.encoding or "utf-8", errors="replace"):
                    detail += text[:500 - len(detail)]
                    if len(detail) == 500:
                        break
                if any(marker in detail.lower() for marker in self._overflow_markers):
                    raise ContextOverflow("the model server rejected the context size")
            raise InferenceError(f"the model server returned HTTP {status}")
        try:
            # Use the same encoding detection as json.loads(bytes), including BOMs.
            text = payload.decode(json.detect_encoding(payload), "surrogatepass")
            _check_json_structure(text)
            d = json.loads(text)
            choice, usage = d["choices"][0], d.get("usage")
            raw = choice["message"]
            calls = [ToolCall(c["id"], c["function"]["name"], c["function"]["arguments"]) for c in raw.get("tool_calls") or []]
            prompt_tokens = _usage_count(usage, "prompt_tokens")
            completion_tokens = _usage_count(usage, "completion_tokens")
            details = usage if isinstance(usage, dict) else {}
            cached = (_usage_count(details.get("prompt_tokens_details"), "cached_tokens", prompt_tokens)
                      if prompt_tokens is not None else None)
            reasoning = (_usage_count(details.get("completion_tokens_details"), "reasoning_tokens", completion_tokens)
                         if completion_tokens is not None else None)
            return Completion(Message("assistant", raw.get("content") or "", calls, raw=raw), choice.get("finish_reason") == "length",
                              prompt_tokens, completion_tokens, cached, reasoning)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as exc:
            raise InferenceError("the model server sent a reply Lemma cannot read") from exc


def make(settings: InferenceSettings) -> OpenAICompatible:
    return OpenAICompatible(settings)
