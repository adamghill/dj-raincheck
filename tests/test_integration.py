import logging
import threading
import time
from uuid import uuid4

import pytest
from django.http import HttpResponse
from tests.helpers import join_raincheck_threads

from dj_raincheck.decorators import raincheck


@pytest.fixture
def request_with(client, set_view):
    """Make a request with a view that calls a function."""

    def _request_with(func):
        def view(request):
            func()
            return HttpResponse()

        set_view(view)
        client.get("/")

    return _request_with


def test_(request_with):
    actual = 0
    expected = 1

    @raincheck
    def func():
        nonlocal actual
        actual += 1

    def view():
        # Schedule a function to run later
        func.schedule()
        assert actual == 0

    # Ensure that the scheduled function ran after the request completed
    request_with(view)
    join_raincheck_threads()

    assert actual == expected


def test_arg(request_with):
    actual = ""
    expected = str(uuid4())

    @raincheck
    def func(s: str):
        nonlocal actual
        actual += s

    def view():
        # Schedule a function to run later with an arg
        func.schedule(expected)
        assert actual == ""

    # Ensure that the scheduled function ran after the request completed
    request_with(view)
    join_raincheck_threads()

    assert actual == expected


def test_kwarg(request_with):
    actual = ""
    expected = str(uuid4())

    @raincheck
    def func(*, s: str | None = None):
        nonlocal actual
        actual += s

    def view():
        # Schedule a function to run later with a kwarg
        func.schedule(s=expected)
        assert actual == ""

    # Ensure that the scheduled function ran after the request completed
    request_with(view)
    join_raincheck_threads()

    assert actual == expected


def test_missing_arg(request_with, caplog):
    expected = "test_missing_arg.<locals>.func() missing 1 required positional argument: 's'"

    @raincheck
    def func(s: str):
        pass

    with caplog.at_level(logging.ERROR):
        # Schedule a function without the required arg and wait for it to complete
        request_with(func.schedule)
        join_raincheck_threads()

        # Check that there is a log record
        assert len(caplog.records) == 1
        actual = caplog.records[0]

        assert actual.levelname == "ERROR"
        assert str(actual.msg) == expected


def test_missing_kwarg(request_with, caplog):
    expected = "test_missing_kwarg.<locals>.func() missing 1 required keyword-only argument: 's'"

    @raincheck
    def func(*, s: str):
        pass

    with caplog.at_level(logging.ERROR):
        # Schedule a function without the required kwarg and wait for it to complete
        request_with(func.schedule)
        join_raincheck_threads()

        # Check that an error was logged
        assert len(caplog.records) == 1
        actual = caplog.records[0]

        assert actual.levelname == "ERROR"
        assert str(actual.msg) == expected


def test_multiple(request_with):
    actual = []

    @raincheck
    def func(i):
        actual.append(i)

    def view():
        # Schedule 2 functions to run later
        func.schedule(1)
        func.schedule(2)
        assert actual == []

    # Ensure that the scheduled functions ran after the request completed
    request_with(view)
    join_raincheck_threads()

    assert sorted(actual) == [1, 2]


def test_run_async(settings, request_with):
    settings.RAINCHECK_RUN_ASYNC = True
    execution_threads = []

    @raincheck
    def track_thread():
        execution_threads.append(threading.current_thread())

    # Schedule the function to run after response
    request_with(track_thread.schedule)
    join_raincheck_threads()

    # Should have one thread (the one we created)
    assert len(execution_threads) == 1
    actual = execution_threads[0]

    # The scheduled thread should be different than the current one
    assert actual != threading.current_thread()

    # Update the run async setting
    settings.RAINCHECK_RUN_ASYNC = False

    execution_threads.clear()
    expected = threading.current_thread()

    # Schedule again
    request_with(track_thread.schedule)

    # Should have one more thread (same as main thread since we're running synchronously)
    assert len(execution_threads) == 1
    actual = execution_threads[0]

    assert actual == expected


def test_immediate(settings, request_with):
    settings.RAINCHECK_IMMEDIATE = False

    actual = []

    @raincheck
    def immediate_func():
        actual.append("scheduled_function")

    def view():
        actual.append("before_schedule")
        immediate_func.schedule()
        actual.append("after_schedule")

    # The function should run after the request
    request_with(view)
    join_raincheck_threads()

    assert actual == ["before_schedule", "after_schedule", "scheduled_function"]

    # Update the immediate setting
    settings.RAINCHECK_IMMEDIATE = True

    actual.clear()

    # "Schedule" the function, but it should run immediately
    request_with(view)

    assert actual == ["before_schedule", "scheduled_function", "after_schedule"]


@pytest.mark.slow
def test_slow(request_with):
    actual = 0
    expected = 2

    @raincheck
    def slow_func():
        nonlocal actual
        time.sleep(0.5)
        actual += 1

    # Ensure that the slow function has not finished even after a request has happened
    request_with(slow_func.schedule)
    assert actual == 0

    # Make a second request
    start_time = time.time()
    request_with(slow_func.schedule)
    assert actual == 0

    # Ensure that the second request took some amount of time,
    # but not as long as the sleep in the slow function
    duration = time.time() - start_time
    assert duration > 0
    assert duration < 0.5

    # Wait for the slow functions to complete
    join_raincheck_threads()

    # Ensure that both scheduled functions have completed
    assert actual == expected
