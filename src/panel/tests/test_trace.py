from panel.trace import Trace


def test_a_step_holds_the_average_over_time():
    trace = Trace(0, 10, 3)
    trace.set(100, 0)
    trace.set(0, 4)
    assert trace.values(10) == [None, 40, 0]


def test_time_before_the_first_reading_does_not_lower_the_average():
    trace = Trace(0, 10, 2)
    trace.set(100, 8)
    assert trace.values(10) == [100, 100]


def test_a_reading_holds_until_the_next_one_and_old_steps_drop():
    trace = Trace(0, 10, 3)
    trace.set(5, 0)
    trace.set(7, 25)
    assert trace.values(29) == [5, 5, 5.9]
    assert trace.values(1000) == [7, 7, 7]
