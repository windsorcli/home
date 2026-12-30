"""The recent history of one reading, as evenly spaced averages."""

from collections import deque


class Trace:
    """Averages a value over fixed steps. A step with no known value is None. Not thread-safe.

    The value holds between readings, because a bridge publishes a reading only on a change.
    """

    def __init__(self, now: float, step: float, points: int) -> None:
        self.step = step
        self._done: deque[float | None] = deque([None] * (points - 1), maxlen=points - 1)
        self._start = now
        self._at = now
        self._value: float | None = None
        self._sum = 0.0
        self._known = 0.0

    def set(self, value: float | None, now: float) -> None:
        """Hold `value` from `now` on. None means that the value is not known."""
        self._advance(now)
        self._value = value

    def values(self, now: float) -> list[float | None]:
        """Return the averages, oldest first. The last one is the step in progress."""
        self._advance(now)
        return [*self._done, self._average()]

    def _average(self) -> float | None:
        return round(self._sum / self._known, 1) if self._known else self._value

    def _advance(self, now: float) -> None:
        while now >= self._start + self.step:
            end = self._start + self.step
            self._hold(end)
            self._done.append(self._average())
            self._start, self._sum, self._known = end, 0.0, 0.0
        self._hold(now)

    def _hold(self, until: float) -> None:
        if self._value is not None:
            self._sum += self._value * (until - self._at)
            self._known += until - self._at
        self._at = until
