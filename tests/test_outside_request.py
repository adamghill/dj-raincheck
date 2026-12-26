import subprocess
import sys
import threading

from tests.helpers import TIMEOUT, join_raincheck_threads

from dj_raincheck import raincheck

COMMAND = """
import time

import django
from django.conf import settings

settings.configure(INSTALLED_APPS=["dj_raincheck"])
django.setup()

from dj_raincheck import raincheck


@raincheck
def second():
    time.sleep(0.1)
    print("second")


@raincheck
def first():
    time.sleep(0.1)
    print("first")
    second.schedule()


first.schedule()
print("command")
"""


def test_runs_without_a_request():
    threads = []

    @raincheck
    def func():
        threads.append(threading.current_thread())

    func.schedule()
    join_raincheck_threads()

    assert len(threads) == 1
    assert threads[0] is not threading.current_thread()
    assert not threads[0].daemon


def test_runs_in_current_thread(settings):
    settings.RAINCHECK_RUN_ASYNC = False
    threads = []

    @raincheck
    def func():
        threads.append(threading.current_thread())

    func.schedule()

    assert threads == [threading.current_thread()]


def test_exception_does_not_reach_the_caller(settings, caplog):
    settings.RAINCHECK_RUN_ASYNC = False

    @raincheck
    def func():
        raise ValueError("Test error")

    func.schedule()

    assert "Test error" in caplog.text


def test_scheduled_function_schedules_another():
    ran = []

    @raincheck
    def second():
        ran.append("second")

    @raincheck
    def first():
        ran.append("first")
        second.schedule()

    first.schedule()
    join_raincheck_threads()

    assert ran == ["first", "second"]


def test_process_waits_before_it_exits():
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", COMMAND], capture_output=True, text=True, timeout=TIMEOUT, check=True
    )

    assert result.stdout.split() == ["command", "first", "second"]
    assert result.stderr == ""
