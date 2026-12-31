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
    assert sent == [("b/set", "1"), ("a/set", "2")]


def test_refuses_more_than_the_limit():
    box = Outbox(lambda t, p: None)
    box.put([(f"t{i}/set", "x") for i in range(MAX_QUEUED)])
    with pytest.raises(OutboxFull):
        box.put([("extra/set", "x")])


def test_keeps_two_payloads_of_one_topic_when_not_coalescing():
    sent = []
    done = threading.Event()

    def send(topic, payload):
        sent.append((topic, payload))
        if len(sent) == 3:
            done.set()

    box = Outbox(send, rate=1000)
    box.put([("act/clean", '{"room": "a"}')], coalesce=False)
    box.put([("act/clean", '{"room": "b"}')], coalesce=False)
    box.put([("act/clean", '{"room": "a"}')], coalesce=False)
    box.put([("act/clean", '{"room": "c"}')], coalesce=False)
    box.start()
    assert done.wait(2)
    box.stop()
    assert sent[:3] == [
        ("act/clean", '{"room": "a"}'),
        ("act/clean", '{"room": "b"}'),
        ("act/clean", '{"room": "c"}'),
    ]


def test_a_replaced_message_goes_after_the_messages_before_it():
    sent = []
    done = threading.Event()

    def send(topic, payload):
        sent.append(payload)
        if len(sent) == 2:
            done.set()

    box = Outbox(send, rate=1000)
    box.put([("bulb/set", '{"brightness": 100}')])
    box.put([("bulb/set", '{"state": "OFF"}')])
    box.put([("bulb/set", '{"brightness": 50}')])
    box.start()
    assert done.wait(2)
    box.stop()
    assert sent == ['{"state": "OFF"}', '{"brightness": 50}']


def test_a_restore_of_the_last_zwave_level_follows_the_level_before_it():
    box = Outbox(lambda topic, payload: None)
    level = "zwave/home/7/38/0/targetValue/set"
    box.put([(level, "40")])
    box.put([(level, "255")])
    assert list(box._queue.values()) == [(level, "40"), (level, "255")]
    box.put([(level, "0")])
    assert list(box._queue.values()) == [(level, "40"), (level, "255"), (level, "0")]


def test_a_zwave_off_keeps_the_level_that_a_restore_returns_to():
    box = Outbox(lambda topic, payload: None)
    level = "zwave/home/7/38/0/targetValue/set"
    for payload in ("40", "0", "255"):
        box.put([(level, payload)])
    assert list(box._queue.values()) == [(level, "40"), (level, "0"), (level, "255")]
