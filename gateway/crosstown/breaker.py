import time
from collections.abc import Callable


class Breaker:
    """Stops calls to one model after repeated failures or a rate limit."""

    def __init__(self, limit: int = 3, cooldown: float = 30, clock: Callable[[], float] = time.monotonic):
        self.limit, self.cooldown, self.clock = limit, cooldown, clock
        self.failures = 0
        self.open_until = 0.0
        self.retry_at = 0.0
        self.testing = False

    def blocked(self) -> str | None:
        """The reason that a call is not permitted now, or None."""
        now = self.clock()
        if now < self.retry_at:
            return f"is at its rate limit for {self.retry_at - now:.0f} s"
        if self.failures >= self.limit:
            if now < self.open_until:
                return "failed too many times, so it has a pause"
            if self.testing:
                return "has a test request in progress"
        return None

    def wait(self) -> float:
        """Seconds until the next call is permitted. 0 if there is no limit now."""
        pause = self.open_until if self.failures >= self.limit else 0.0
        return max(0.0, self.retry_at - self.clock(), pause - self.clock())

    def start(self) -> None:
        self.testing = self.failures >= self.limit

    def success(self) -> None:
        self.failures, self.testing = 0, False

    def failure(self) -> None:
        self.failures += 1
        self.testing = False
        if self.failures >= self.limit:
            self.open_until = self.clock() + self.cooldown

    def rate_limited(self, seconds: float) -> None:
        self.retry_at = self.clock() + seconds
        self.testing = False

    def cancelled(self) -> None:
        self.testing = False
