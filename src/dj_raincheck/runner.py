import logging
import threading
from collections.abc import Callable

from django.conf import settings
from django.db import connections

from dj_raincheck.store import add_to_queue

logger = logging.getLogger(__name__)


def execute_function(func: Callable, /, *args, **kwargs) -> None:
    """Execute a function with the given args and kwargs.

    This safely executes functions that were queued to run after the HTTP response has been sent.
    Any exceptions raised during execution will be caught and logged, but will not propagate to the
    caller.
    """
    try:
        func(*args, **kwargs)
    except Exception as e:
        logger.exception(e)


def _execute_function_in_thread(func: Callable, /, *args, **kwargs) -> None:
    """Execute a function in a thread that was started for it.

    Django only closes the database connections of threads that handle requests, so close this
    thread's own.
    """
    try:
        execute_function(func, *args, **kwargs)
    finally:
        connections.close_all()


def run_function(func: Callable, args: tuple, kwargs: dict) -> None:
    """Run a function now, in a new thread unless `RAINCHECK_RUN_ASYNC` is `False`.

    The thread isn't a daemon, so a process waits for it before exiting.
    """

    if getattr(settings, "RAINCHECK_RUN_ASYNC", True):
        threading.Thread(
            target=_execute_function_in_thread,
            args=(func, *args),
            kwargs=kwargs,
            name="dj-raincheck",
        ).start()
    else:
        execute_function(func, *args, **kwargs)


def schedule_function(func: Callable, args: tuple, kwargs: dict) -> None:
    """Run a function after the current request, or now if there is no request to wait for."""

    if not add_to_queue((func, args, kwargs)):
        run_function(func, args, kwargs)
