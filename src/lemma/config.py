"""Settings. Every number under Limits is provisional until it has been measured."""

import ipaddress
import re
import tomllib
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelled setting is an error, not silently ignored


DEFAULT_CONTEXT_BUDGET = 100_000  # only when no window is configured, advertised or budgeted


class Limits(_Strict):
    max_questions: int = Field(1, ge=1)
    max_tool_calls: int = Field(25, ge=1)
    max_seconds: float = Field(300, gt=0, allow_inf_nan=False)
    max_output_tokens: int = Field(16_000, ge=1)
    # Optional ceiling. Unset: the smallest known window (inference.context_window, the window the server
    # advertises), or DEFAULT_CONTEXT_BUDGET when neither is known. Set: a cap that is always respected.
    context_budget: int | None = Field(None, ge=1)
    max_total_input_tokens: int | None = Field(None, ge=1)
    max_total_output_tokens: int | None = Field(None, ge=1)
    inference_retries: int = Field(0, ge=0)
    max_tool_chars: int = Field(12_000, ge=500)


class InferenceSettings(_Strict):
    adapter: Literal["openai", "strata"] = "strata"
    base_url: str = "http://127.0.0.1:8081"
    model: str
    reasoning_effort: str | None = None
    context_window: int | None = Field(None, ge=1)
    prompt_token_count_path: Literal["/v1/chat/completions/count_tokens"] | None = None
    extra_body: dict[str, Any] = {}  # model-specific request fields
    allow_remote: bool = False  # True lets repository contents leave this computer

    @model_validator(mode="after")
    def _validate_request_settings(self):
        if not self.allow_remote and not _is_loopback(urlsplit(self.base_url).hostname):
            raise ValueError("base_url is not on this computer; set allow_remote = true to permit that")
        if self.prompt_token_count_path and not self.on_loopback:
            raise ValueError("prompt token counting requires a loopback inference endpoint")
        effort, _ = self.effort()
        if effort is not None:
            if not isinstance(effort, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", effort):
                raise ValueError("reasoning effort must be a provider effort identifier")
            if self.adapter == "strata" and (not self.is_strata_qwen4 or effort not in ("off", "low", "high", "xhigh")):
                raise ValueError("Strata reasoning effort is supported for Qwen4 only and must be off, low, high, or xhigh")
        template = self.extra_body.get("chat_template_kwargs")
        if isinstance(template, dict) and {"reasoning_effort", "enable_thinking"} & template.keys():
            raise ValueError("set reasoning controls through inference.reasoning_effort")
        if ({"max_completion_tokens", "max_output_tokens", "best_of"} & self.extra_body.keys()
                or self.extra_body.get("n", 1) != 1 or self.extra_body.get("stream", False) is not False):
            raise ValueError("extra_body cannot override generation accounting or enable streaming")
        return self

    @property
    def on_loopback(self) -> bool:
        url = urlsplit(self.base_url)
        return url.scheme in ("http", "https") and _is_loopback(url.hostname)

    @property
    def is_strata_qwen4(self) -> bool:
        model = self.model.lower()
        return self.adapter == "strata" and (model == "qwen4" or model.startswith("qwen4-"))

    def effort(self) -> tuple[str | None, str]:
        if "reasoning_effort" in self.extra_body:
            legacy = self.extra_body["reasoning_effort"]
            if not isinstance(legacy, str):
                raise ValueError("legacy reasoning effort must be a provider effort identifier")
            if self.reasoning_effort is None:
                return legacy, "legacy"
            if self.reasoning_effort != legacy:
                raise ValueError("conflicting reasoning effort settings")
        if self.reasoning_effort is not None:
            return self.reasoning_effort, "configured"
        if self.is_strata_qwen4:
            return "low", "default"
        return None, "omitted"


def _is_loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


DEFAULT_DENIED = (".git", ".env", ".env.*", ".ssh", ".aws", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*",
                  "id_ed25519*", ".netrc", ".npmrc", ".pypirc", "credentials.json", ".credentials.json", "secrets.*")


class Settings(_Strict):
    inference: InferenceSettings
    approved_roots: list[Path] = []
    limits: Limits = Limits()
    log_dir: Path = Path.home() / ".lemma" / "logs"
    # Configured patterns extend the built-in denied names.
    denied: list[str] = Field(default_factory=lambda: list(DEFAULT_DENIED))
    # Folders left out of searches for size, but still readable by name.
    skipped: list[str] = ["node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".pytest_cache", ".mypy_cache",
                          ".ruff_cache"]


def load(path: Path) -> Settings:
    with open(path, "rb") as f:
        return Settings.model_validate(tomllib.load(f))
