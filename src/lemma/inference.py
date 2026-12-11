"""Model-agnostic inference. The loop knows only `Inference`; each adapter speaks one kind of server."""

from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .config import InferenceSettings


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
    input_tokens: int = 0
    output_tokens: int = 0


class InferenceError(Exception):
    retryable = False


class Unavailable(InferenceError):
    """No connection, or the server itself failed."""

    retryable = True


class InferenceTimeout(InferenceError):
    pass


class ContextOverflow(InferenceError):
    pass


class Inference(Protocol):
    model: str

    def complete(self, messages: list[Message], tools: list[Tool], max_tokens: int, timeout: float) -> Completion: ...


class OpenAICompatible:
    """Any server with /v1/chat/completions."""

    overflow: tuple[str, ...] = ("context_length_exceeded", "context length", "context window")

    def __init__(self, settings: InferenceSettings, transport: httpx.BaseTransport | None = None) -> None:
        self.model, self.extra = settings.model, settings.extra_body
        # trust_env=False: no proxy from the environment sees the code, and no .netrc sign-in is sent.
        self._http = httpx.Client(base_url=settings.base_url, trust_env=False, transport=transport)

    def complete(self, messages: list[Message], tools: list[Tool], max_tokens: int, timeout: float) -> Completion:
        body = {**self.extra, "model": self.model, "messages": [self._wire(m) for m in messages], "max_tokens": max_tokens,
                "tools": [{"type": "function", "function": vars(t)} for t in tools]}
        try:
            r = self._http.post("/v1/chat/completions", json=body, timeout=timeout)
        except httpx.TimeoutException as exc:
            raise InferenceTimeout("the model did not answer in time") from exc
        except httpx.HTTPError as exc:
            raise Unavailable(f"could not reach the model server: {exc}") from exc
        if r.status_code != 200:
            detail = r.text[:500]
            if r.status_code in (400, 413) and any(s in detail.lower() for s in self.overflow):
                raise ContextOverflow(detail)
            raise (Unavailable if r.status_code >= 500 else InferenceError)(f"the model server returned {r.status_code}: {detail}")
        try:
            d = r.json()
            choice, usage = d["choices"][0], d.get("usage") or {}
            raw = choice["message"]
            calls = [ToolCall(c["id"], c["function"]["name"], c["function"]["arguments"]) for c in raw.get("tool_calls") or []]
            return Completion(Message("assistant", raw.get("content") or "", calls, raw=raw), choice.get("finish_reason") == "length",
                              usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise InferenceError(f"the model server sent a reply Lemma can't read: {exc!r}") from exc

    @staticmethod
    def _wire(m: Message) -> dict:
        if m.raw is not None:
            return m.raw
        return {"role": m.role, "content": m.content, **({"tool_call_id": m.tool_call_id} if m.tool_call_id else {})}


class Strata(OpenAICompatible):
    """Strata speaks the same protocol; only its wording for a full context differs."""

    overflow = ("prompt is too long", "exceeds the context window", "context_length_exceeded")


ADAPTERS: dict[str, type[OpenAICompatible]] = {"openai": OpenAICompatible, "strata": Strata}


def make(settings: InferenceSettings) -> Inference:
    return ADAPTERS[settings.adapter](settings)
