import threading

import pytest

from panel.outbox import MAX_QUEUED, Outbox, OutboxFull


def test_sends_in_order_and_coalesces_a_topic():
    sent = []
    done = threading.Event()

    def send(topic, payload):
        sent.append((topic, payload))
        if len(sent) == 2:
            done.set()

    box = Outbox(send, rate=1000)
    box.put([("a/set", "1"), ("b/set", "1")])
    box.put([("a/set", "2")])
    box.start()
    assert done.wait(2)
    box.stop()
    assert sent == [("a/set", "2"), ("b/set", "1")]


def test_refuses_more_than_the_limit():
    box = Outbox(lambda t, p: None)
    box.put([(f"t{i}/set", "x") for i in range(MAX_QUEUED)])
    with pytest.raises(OutboxFull):
        box.put([("extra/set", "x")])
