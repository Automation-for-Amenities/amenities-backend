import math
import time
from collections import defaultdict, deque


class FailureLimiter:
    """In-memory sliding window of failures per key. Single-process; swap for a DB/Redis-free
    shared store if the app is run with several workers."""

    def __init__(self, limit: int, window_seconds: int, clock=time.monotonic) -> None:
        self.limit, self.window, self._clock = limit, window_seconds, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str) -> deque[float]:
        q, now = self._hits[key], self._clock()
        while q and now - q[0] >= self.window:
            q.popleft()
        return q

    def record(self, key: str) -> None:
        self._prune(key).append(self._clock())

    def retry_after(self, key: str) -> int | None:
        q = self._prune(key)
        if len(q) < self.limit:
            return None
        return max(1, math.ceil(self.window - (self._clock() - q[0])))
