"""A paced queue of outgoing messages."""

import collections
import threading
import time
from collections.abc import Callable

MAX_QUEUED = 512


class OutboxFull(RuntimeError):
    """The queue holds MAX_QUEUED messages."""


class Outbox:
    """Sends queued messages at most `rate` a second from one thread.

    A message for a topic that is already queued replaces the queued payload, so a slider
    that sends many levels sends the last one.
    """

    def __init__(self, send: Callable[[str, str], None], rate: float = 20.0) -> None:
        self._send = send
        self._interval = 1.0 / rate if rate > 0 else 0.0
        self._queue: collections.OrderedDict[str, str] = collections.OrderedDict()
        self._cond = threading.Condition()
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="outbox", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()

    def put(self, messages: list[tuple[str, str]]) -> None:
        with self._cond:
            new = {t for t, _ in messages if t not in self._queue}
            if len(self._queue) + len(new) > MAX_QUEUED:
                raise OutboxFull("too many queued messages")
            for topic, payload in messages:
                self._queue[topic] = payload
            self._cond.notify()

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._queue and not self._stop:
                    self._cond.wait()
                if self._stop:
                    return
                topic, payload = self._queue.popitem(last=False)
            self._send(topic, payload)
            time.sleep(self._interval)
