"""One investigation's monotonic deadline, shared with blocking filesystem work."""

import threading
import time

from .schemas import Outcome


class Stopped(Exception):
    def __init__(self, outcome: Outcome, error: str | None = None, *, prompt_limit: int | None = None) -> None:
        # prompt_limit: the largest prompt, in tokens, the check that stopped would have admitted, if it was one
        self.outcome, self.error, self.prompt_limit = outcome, error, prompt_limit


class Deadline:
    def __init__(self, seconds: float) -> None:
        self.started = time.monotonic()
        self.expires = self.started + seconds
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def remaining(self) -> float:
        return self.expires - time.monotonic()

    def check(self) -> float:
        left = self.remaining()
        if left <= 0:
            raise Stopped("limit_time")
        if self._cancelled.is_set():
            raise Stopped("cancelled")
        return left
