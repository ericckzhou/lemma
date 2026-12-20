"""Local JSONL metrics. Only the fields listed here may reach disk."""

import json
import logging
import math
import os
import re
import time
from pathlib import Path
from typing import get_args

from .schemas import Outcome

log = logging.getLogger("lemma")
_EVENTS = {"start", "tool", "inference", "inference_error", "context", "end"}
_CHOICES = {
    "outcome": set(get_args(Outcome)),
    "effort": {"off", "none", "minimal", "low", "medium", "high", "xhigh", "max", "custom", "omitted"},
    "effort_source": {"configured", "legacy", "default", "omitted"},
    "name": {"Read", "Grep", "Glob", "unknown"},
    "category": {"failed", "refused", "timeout", "overflow", "unavailable", "cancelled",
                 "final_reserve", "no_room", "rejected"},
    "prompt_source": {"estimated", "calibrated", "verified"},
}
_NUMBERS = {
    "max_questions", "question_count", "seconds", "queue_seconds", "active_seconds", "verification_seconds",
    "requests", "retries", "tool_calls", "refused_calls", "search_omissions", "search_caps", "chars",
    "prompt_tokens", "requested_output_tokens", "input_tokens", "output_tokens", "cached_tokens",
    "new_prompt_tokens", "reasoning_tokens", "input_charged", "output_charged", "unknown_usage_attempts",
    "peak_context", "calls_not_run",
    "files_read", "bytes_read", "verification_files", "verification_bytes",
    "context_budget", "provider_context_window", "configured_context_window", "effective_context_window",
    "reserved_final_tokens", "estimated_prompt_tokens", "prompt_limit",
    "rejected_prompt_estimate", "rejected_prompt_tokens", "rejected_prompt_limit",
    "repeated_reads", "overlapping_ranges", "overlapping_lines", "compacted_lines",
}


class RunLog:
    def __init__(self, folder: Path) -> None:
        self.folder, self.path = folder, None

    def __call__(self, event: dict) -> None:
        kind, run_id = event.get("event"), event.get("run_id")
        if not isinstance(kind, str) or kind not in _EVENTS:
            return
        if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
            return
        metrics = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": kind, "run_id": run_id}
        git_sha = event.get("lemma_git_sha")
        if isinstance(git_sha, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", git_sha):
            metrics["lemma_git_sha"] = git_sha
        for key, choices in _CHOICES.items():
            value = event.get(key)
            if type(value) is str and value in choices:
                metrics[key] = value
            elif key == "effort" and type(value) is str:
                metrics[key] = "custom"
        for key in _NUMBERS:
            value = event.get(key)
            if type(value) in (int, float) and 0 <= value <= (1 << 53) - 1 and math.isfinite(value):
                metrics[key] = value
        for key in ("truncated", "input_reported", "output_reported", "lemma_git_dirty"):
            value = event.get(key)
            if type(value) is bool:
                metrics[key] = value
        try:
            if self.path is None:
                self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                path = self.folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{run_id}.jsonl"
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                self.path = path
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(json.dumps(metrics) + "\n")
            else:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(metrics) + "\n")
        except OSError:
            log.warning("could not write the run metrics")
