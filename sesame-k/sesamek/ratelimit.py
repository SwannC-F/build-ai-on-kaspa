"""Tiny in-memory sliding-window limiter per client key (bounded memory)."""
import time
from collections import deque


class RateLimiter:
    MAX_KEYS = 1000

    def __init__(self):
        self.hits: dict[tuple, deque] = {}

    def allow(self, kind: str, key: str, limit: int, per: float = 60.0) -> bool:
        now = time.monotonic()
        k = (kind, key or "?")
        q = self.hits.get(k)
        if q is None:
            if len(self.hits) >= self.MAX_KEYS:            # drop idle keys; never grow unbounded
                for kk in [kk for kk, v in self.hits.items() if not v or now - v[-1] > per]:
                    del self.hits[kk]
                if len(self.hits) >= self.MAX_KEYS:
                    return False
            q = self.hits[k] = deque()
        while q and now - q[0] > per:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True
