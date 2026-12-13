"""A small in-process rate limiter: at most `limit` hits per key in `window` seconds."""
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict


class Throttle:
    def __init__(self, limit: int = 20, window: float = 600.0) -> None:
        self.limit, self.window = limit, window
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            if len(self._hits) > 10000:  # forget keys that have gone quiet
                self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v})
            return True
