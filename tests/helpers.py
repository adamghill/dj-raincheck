import asyncio
import threading
from wsgiref.util import setup_testing_defaults

TIMEOUT = 10


def join_raincheck_threads():
    """Wait for all of the threads that `dj-raincheck` started, and any that those threads started."""

    while threads := [t for t in threading.enumerate() if t.name == "dj-raincheck"]:
        for thread in threads:
            thread.join(TIMEOUT)
            assert not thread.is_alive()


def wsgi_environ(url="/"):
    environ = {"PATH_INFO": url}
    setup_testing_defaults(environ)

    return environ


def start_response(status, headers):
    pass


def wsgi_request(handler, url="/"):
    """Make a request in the way that a WSGI server does."""

    response = handler(wsgi_environ(url), start_response)

    try:
        return b"".join(response)
    finally:
        response.close()


async def asgi_request(handler, url="/", disconnect=None):
    """Make a request in the way that an ASGI server does."""

    messages = [{"type": "http.request", "body": b"", "more_body": False}]
    body = []

    async def receive():
        if messages:
            return messages.pop()

        # The client stays connected unless there's an event that disconnects it
        await (disconnect or asyncio.Event()).wait()
        return {"type": "http.disconnect"}

    async def send(message):
        body.append(message.get("body", b""))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "path": url,
        "query_string": b"",
        "headers": [],
    }
    await asyncio.wait_for(handler(scope, receive, send), TIMEOUT)

    return b"".join(body)
