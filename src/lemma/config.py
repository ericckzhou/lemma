"""Settings. Every number under Limits is provisional until it has been measured."""

import ipaddress
import tomllib
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelled setting is an error, not silently ignored


class Limits(_Strict):
    max_questions: int = Field(1, ge=1)
    max_tool_calls: int = Field(25, ge=1)
    max_seconds: float = Field(300, gt=0)
    max_output_tokens: int = Field(16_000, ge=1)
    context_budget: int = Field(100_000, ge=1)
    inference_retries: int = Field(0, ge=0)
    max_tool_chars: int = Field(12_000, ge=500)


class InferenceSettings(_Strict):
    adapter: Literal["openai", "strata"] = "strata"
    base_url: str = "http://127.0.0.1:8081"
    model: str
    extra_body: dict[str, Any] = {}  # model-specific request fields
    allow_remote: bool = False  # True lets repository contents leave this computer

    @model_validator(mode="after")
    def _local_only(self):
        if not self.allow_remote and not _is_loopback(urlsplit(self.base_url).hostname):
            raise ValueError("base_url is not on this computer; set allow_remote = true to permit that")
        return self


def _is_loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


class Settings(_Strict):
    inference: InferenceSettings
    approved_roots: list[Path] = []
    limits: Limits = Limits()
    log_dir: Path = Path.home() / ".lemma" / "logs"
    # Names (any folder or file along a path) that are never read, listed or searched.
    denied: list[str] = [".git", ".env", ".env.*", ".ssh", ".aws", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*",
                         "id_ed25519*", ".netrc", ".npmrc", ".pypirc", "credentials.json", ".credentials.json", "secrets.*"]
    # Folders left out of searches for size, but still readable by name.
    skipped: list[str] = ["node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".pytest_cache", ".mypy_cache",
                          ".ruff_cache"]


def load(path: Path) -> Settings:
    with open(path, "rb") as f:
        return Settings.model_validate(tomllib.load(f))
