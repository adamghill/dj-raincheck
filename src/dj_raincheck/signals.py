from django.core.signals import request_finished, request_started

from dj_raincheck.runner import run_function
from dj_raincheck.store import finish_queue, start_queue


def start_request_queue(sender, **kwargs) -> None:  # noqa: ARG001
    """Give each request its own queue when the `request_started` signal is fired."""

    # WSGI requests have an `environ` instead
    start_queue(is_asgi="scope" in kwargs)


def execute_all_queued_functions(sender, **kwargs) -> None:  # noqa: ARG001
    """Process all functions in the request's queue after the `request_finished` signal is fired (which
    happens after the HTTP response has been sent).

    When running asynchronously, each function is executed in a separate thread. Exceptions in queued
    functions are caught and logged but do not affect the main request/response cycle.
    """

    for function in finish_queue():
        run_function(*function)


request_started.connect(start_request_queue)
request_finished.connect(execute_all_queued_functions)
