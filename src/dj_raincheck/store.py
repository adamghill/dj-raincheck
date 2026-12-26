import threading
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any
from weakref import WeakKeyDictionary

from asgiref.sync import SyncToAsync, ThreadSensitiveContext

ScheduledFunction = tuple[Callable, tuple[Any, ...], dict[str, Any]]


class RequestQueue:
    """The functions to be executed after one request's response is sent.

    The code that a request runs can be spread over several threads and `asyncio` tasks. Each one
    gets a copy of the request's context, but they all share this object.

    NOTE: Don't add `__eq__` or make this a `list` or `deque`. `asgiref` can skip copying a context
    variable back from another thread when the old and new values are equal, so a new, empty queue
    would be ignored if the current queue was also empty.
    """

    def __init__(self, parent: "RequestQueue | None" = None):
        self.parent = parent
        self._functions: list[ScheduledFunction] = []
        self._is_closed = False
        self._lock = threading.Lock()

    def add(self, function: ScheduledFunction) -> bool:
        """Add a function, unless the request is already finished. Returns whether it was added."""

        with self._lock:
            if not self._is_closed:
                self._functions.append(function)

            return not self._is_closed

    def close(self) -> list[ScheduledFunction]:
        """Stop accepting functions and return the ones that were added, in order."""

        with self._lock:
            functions, self._functions = self._functions, []
            self._is_closed = True

            return functions


_current_queue: ContextVar[RequestQueue | None] = ContextVar("dj_raincheck_queue", default=None)

# Django 5.2 and 6.0 run `request_started` receivers in their own `asyncio` task under ASGI, so a
# context variable that's set there never reaches the view. Django's ASGI handler enters a
# `ThreadSensitiveContext` for each request before that, which the receivers, the view, and
# `request_finished` can all see.
_asgi_queues: WeakKeyDictionary[ThreadSensitiveContext, RequestQueue | None] = WeakKeyDictionary()


def _get_asgi_context() -> ThreadSensitiveContext | None:
    # `thread_sensitive_context` isn't documented by `asgiref`, so manage without it if it's ever
    # removed
    context_var = getattr(SyncToAsync, "thread_sensitive_context", None)

    return context_var.get(None) if context_var else None


def _get_current_queue() -> RequestQueue | None:
    queue = _current_queue.get()

    if queue is None and (asgi_context := _get_asgi_context()):
        queue = _asgi_queues.get(asgi_context)

    return queue


def start_queue(*, is_asgi: bool = False) -> None:
    """Start a queue for a new request.

    The request that is already current, if any, can be one that this request is nested in (e.g. a
    view which uses Django's test client), so it's kept until this one finishes.
    """

    queue = RequestQueue(parent=_get_current_queue())
    _current_queue.set(queue)

    if is_asgi and (asgi_context := _get_asgi_context()):
        _asgi_queues[asgi_context] = queue


def finish_queue() -> list[ScheduledFunction]:
    """Close the current request's queue and return its functions."""

    queue = _get_current_queue()

    if queue is None:
        return []

    _current_queue.set(queue.parent)

    if (asgi_context := _get_asgi_context()) and _asgi_queues.get(asgi_context) is queue:
        _asgi_queues[asgi_context] = queue.parent

    # Requests on one connection can be started from each other's context, so don't hold on to all
    # of them
    queue.parent = None

    return queue.close()


def add_to_queue(function: ScheduledFunction) -> bool:
    """Add a function to the current request's queue.

    Returns `False` if there is no request to wait for.
    """

    queue = _get_current_queue()

    return queue is not None and queue.add(function)
