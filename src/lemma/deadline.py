"""One investigation's monotonic deadline, shared with blocking filesystem work."""

import threading
import time

from .schemas import Outcome


class Stopped(Exception):
    def __init__(self, outcome: Outcome, error: str | None = None) -> None:
        self.outcome, self.error = outcome, error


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
