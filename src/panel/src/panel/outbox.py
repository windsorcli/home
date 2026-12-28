"""A paced queue of outgoing messages."""

import collections
import json
import threading
import time
from collections.abc import Callable, Hashable

from panel import zwave

MAX_QUEUED = 512


def _key(topic: str, payload: str) -> Hashable:
    """The topic, with the attribute names of a JSON object payload."""
    # An off or a restore must not replace the level that the restore returns to.
    switching = ("0", str(zwave.DIMMER_LAST_LEVEL))
    if payload in switching and topic.endswith(f"/{zwave.DIMMER}/targetValue/set"):
        return (topic, payload)
    if not payload.startswith("{"):
        return topic
    try:
        doc = json.loads(payload)
    except json.JSONDecodeError:
        return topic
    return (topic, frozenset(doc))


class OutboxFull(RuntimeError):
    """The queue holds MAX_QUEUED messages."""


class Outbox:
    """Sends queued messages at most `rate` a second from one thread.

    A coalescing message replaces the queued payload of the same topic and moves to the end of
    the queue, so a slider that sends many levels sends the last one, after the commands before it.
    JSON objects merge only when they set the same attributes, because a Zigbee bulb takes each
    attribute on one topic. A Z-Wave dimmer off or restore of the last level does not replace a
    queued level. A message put with `coalesce=False` is kept apart, and only an identical topic
    and payload that is still queued merges with it.
    """

    def __init__(self, send: Callable[[str, str], None], rate: float = 20.0) -> None:
        self._send = send
        self._interval = 1.0 / rate if rate > 0 else 0.0
        self._queue: collections.OrderedDict[Hashable, tuple[str, str]] = collections.OrderedDict()
        self._cond = threading.Condition()
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="outbox", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()

    def put(self, messages: list[tuple[str, str]], coalesce: bool = True) -> None:
        keyed = [(_key(t, p) if coalesce else (t, p), t, p) for t, p in messages]
        with self._cond:
            new = {k for k, _, _ in keyed if k not in self._queue}
            if len(self._queue) + len(new) > MAX_QUEUED:
                raise OutboxFull("too many queued messages")
            for key, topic, payload in keyed:
                self._queue[key] = (topic, payload)
                if coalesce:
                    self._queue.move_to_end(key)
            self._cond.notify()

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._queue and not self._stop:
                    self._cond.wait()
                if self._stop:
                    return
                topic, payload = self._queue.popitem(last=False)[1]
            self._send(topic, payload)
            time.sleep(self._interval)
