import asyncio
import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor

import django
import pytest
from asgiref.sync import sync_to_async
from django.core.handlers.asgi import ASGIHandler
from django.core.handlers.wsgi import WSGIHandler
from django.http import HttpResponse, StreamingHttpResponse
from django.test import AsyncClient, Client
from tests.helpers import TIMEOUT, asgi_request, join_raincheck_threads, start_response, wsgi_environ, wsgi_request

from dj_raincheck import raincheck

ran = []


@raincheck
def record(name):
    ran.append(name)


@pytest.fixture(autouse=True)
def clear_ran():
    ran.clear()
    yield
    join_raincheck_threads()


def fast_view(request):
    record.schedule("fast")
    return HttpResponse()


def test_wsgi_overlapping_requests(set_view):
    scheduled = threading.Event()
    release = threading.Event()

    def slow_view(request):
        record.schedule("slow")
        scheduled.set()
        assert release.wait(TIMEOUT)
        return HttpResponse()

    set_view(slow_view, fast_view)
    handler = WSGIHandler()

    with ThreadPoolExecutor() as executor:
        slow = executor.submit(wsgi_request, handler, "/")

        try:
            assert scheduled.wait(TIMEOUT)

            # A whole request happens while the slow one is still in its view
            executor.submit(wsgi_request, handler, "/1/").result(TIMEOUT)
            join_raincheck_threads()
            assert ran == ["fast"]
        finally:
            release.set()

        slow.result(TIMEOUT)

    join_raincheck_threads()
    assert ran == ["fast", "slow"]


@pytest.mark.parametrize("is_async", [True, False])
def test_asgi_overlapping_requests(set_view, is_async):
    if not is_async and django.VERSION < (4, 0):
        pytest.skip("Django 3.2 runs all sync views in one thread, so they can't overlap")

    async def run():
        loop = asyncio.get_running_loop()
        scheduled = asyncio.Event()
        release = threading.Event()

        def slow_sync_view(request):
            record.schedule("slow")
            loop.call_soon_threadsafe(scheduled.set)
            assert release.wait(TIMEOUT)
            return HttpResponse()

        async def slow_async_view(request):
            record.schedule("slow")
            scheduled.set()
            assert await loop.run_in_executor(None, release.wait, TIMEOUT)
            return HttpResponse()

        async def fast_async_view(request):
            return fast_view(request)

        if is_async:
            set_view(slow_async_view, fast_async_view)
        else:
            set_view(slow_sync_view, fast_view)

        handler = ASGIHandler()
        slow = asyncio.ensure_future(asgi_request(handler, "/"))

        try:
            await asyncio.wait_for(scheduled.wait(), TIMEOUT)

            # A whole request happens while the slow one is still in its view
            await asgi_request(handler, "/1/")
            join_raincheck_threads()
            assert ran == ["fast"]
        finally:
            release.set()

        await slow

    asyncio.run(run())
    join_raincheck_threads()
    assert ran == ["fast", "slow"]


def test_asgi_requests_that_share_a_context(set_view):
    """Some servers start a request from within the one before it, which hands on that request's context."""

    async def run():
        loop = asyncio.get_running_loop()
        inner = []

        async def fast_async_view(request):
            return fast_view(request)

        async def outer_view(request):
            # Nothing is scheduled yet, so both requests have an empty queue when the inner one starts
            await loop.create_task(asgi_request(handler, "/1/"))
            await sync_to_async(join_raincheck_threads)()
            inner.extend(ran)
            record.schedule("outer")
            assert ran == ["fast"]
            return HttpResponse()

        set_view(outer_view, fast_async_view)
        handler = ASGIHandler()
        await asgi_request(handler, "/")

        assert inner == ["fast"]

    asyncio.run(run())
    join_raincheck_threads()
    assert ran == ["fast", "outer"]


def test_wsgi_unfinished_request_in_reused_thread(set_view):
    def view(request):
        record.schedule("unfinished")
        return HttpResponse()

    set_view(view, fast_view)
    handler = WSGIHandler()

    with ThreadPoolExecutor(max_workers=1) as executor:
        # The server never closes this response, so `request_finished` isn't sent
        response = executor.submit(handler, wsgi_environ(), start_response).result(TIMEOUT)
        assert response.status_code == 200

        for _ in range(2):
            executor.submit(wsgi_request, handler, "/1/").result(TIMEOUT)

    join_raincheck_threads()
    assert ran == ["fast", "fast"]


def test_wsgi_streaming(set_view):
    ran_while_streaming = []

    def stream():
        record.schedule("stream")
        yield b"1"
        join_raincheck_threads()
        ran_while_streaming.extend(ran)
        yield b"2"

    def view(request):
        record.schedule("view")
        return StreamingHttpResponse(stream())

    set_view(view)

    assert wsgi_request(WSGIHandler()) == b"12"
    join_raincheck_threads()
    assert ran_while_streaming == []
    assert sorted(ran) == ["stream", "view"]


@pytest.mark.skipif(django.VERSION < (4, 2), reason="Async streaming was added in Django 4.2")
def test_asgi_streaming(set_view):
    ran_while_streaming = []

    async def stream():
        record.schedule("stream")
        yield b"1"
        await sync_to_async(join_raincheck_threads)()
        ran_while_streaming.extend(ran)
        yield b"2"

    async def view(request):
        record.schedule("view")
        return StreamingHttpResponse(stream())

    set_view(view)

    assert asyncio.run(asgi_request(ASGIHandler())) == b"12"
    join_raincheck_threads()
    assert ran_while_streaming == []
    assert sorted(ran) == ["stream", "view"]


def test_asgi_tasks_and_threads_in_view(set_view):
    ran_in_view = []

    async def view(request):
        async def child():
            record.schedule("task")

        await asyncio.gather(child(), child())
        await sync_to_async(record.schedule)("sync_to_async")
        await sync_to_async(record.schedule, thread_sensitive=False)("thread pool")
        await sync_to_async(join_raincheck_threads)()
        ran_in_view.extend(ran)
        return HttpResponse()

    set_view(view)

    asyncio.run(asgi_request(ASGIHandler()))
    join_raincheck_threads()
    assert ran_in_view == []
    assert sorted(ran) == ["sync_to_async", "task", "task", "thread pool"]


def test_asgi_task_that_outlives_the_request(set_view):
    async def run():
        release = asyncio.Event()
        tasks = []

        async def late():
            await release.wait()
            record.schedule("late")

        async def view(request):
            tasks.append(asyncio.ensure_future(late()))
            return HttpResponse()

        set_view(view)
        await asgi_request(ASGIHandler())
        release.set()
        await tasks[0]

    asyncio.run(run())
    join_raincheck_threads()
    assert ran == ["late"]


def test_thread_in_view(set_view):
    """A new thread only belongs to the request if it's given the request's context."""

    ran_in_view = []

    def view(request):
        for target, args in (
            (contextvars.Context().run, (record.schedule, "no context")),
            (contextvars.copy_context().run, (record.schedule, "context")),
        ):
            thread = threading.Thread(target=target, args=args)
            thread.start()
            thread.join(TIMEOUT)

        join_raincheck_threads()
        ran_in_view.extend(ran)
        return HttpResponse()

    set_view(view)

    wsgi_request(WSGIHandler())
    join_raincheck_threads()
    assert ran_in_view == ["no context"]
    assert ran == ["no context", "context"]


def test_client_in_asgi_view(set_view):
    ran_in_view = []

    def view(request):
        record.schedule("outer before")
        Client().get("/1/")
        record.schedule("outer after")
        join_raincheck_threads()
        ran_in_view.extend(ran)
        return HttpResponse()

    set_view(view, fast_view)

    asyncio.run(asgi_request(ASGIHandler()))
    join_raincheck_threads()
    assert ran_in_view == ["fast"]
    assert sorted(ran) == ["fast", "outer after", "outer before"]


def test_client_in_view(set_view):
    """Finishing a nested request leaves the outer request's queue as it was."""

    ran_in_view = []

    def view(request):
        record.schedule("outer before")
        Client().get("/1/")
        record.schedule("outer after")
        join_raincheck_threads()
        ran_in_view.extend(ran)
        return HttpResponse()

    set_view(view, fast_view)

    wsgi_request(WSGIHandler())
    join_raincheck_threads()
    assert ran_in_view == ["fast"]
    assert sorted(ran) == ["fast", "outer after", "outer before"]


@pytest.mark.skipif(django.VERSION < (5, 0), reason="Disconnects are handled since Django 5.0")
def test_asgi_client_disconnects(set_view):
    """The view is cancelled, and what it had scheduled still runs."""

    async def run():
        started = asyncio.Event()

        async def view(request):
            record.schedule("cancelled")
            started.set()
            await asyncio.Event().wait()

        set_view(view)
        await asgi_request(ASGIHandler(), disconnect=started)

    asyncio.run(run())
    join_raincheck_threads()
    assert ran == ["cancelled"]


def test_client_streaming(client, set_view):
    def stream():
        record.schedule("stream")
        yield b"1"

    def view(request):
        return StreamingHttpResponse(stream())

    set_view(view)

    response = client.get("/")
    assert b"".join(response.streaming_content) == b"1"
    join_raincheck_threads()
    assert ran == ["stream"]


@pytest.mark.skipif(
    (5, 0) <= django.VERSION < (6, 1),
    reason="These versions don't share anything between the `request_started` receivers and an `AsyncClient` view",
)
def test_async_client(set_view):
    async def view(request):
        response = fast_view(request)
        await sync_to_async(join_raincheck_threads)()
        assert ran == []
        return response

    set_view(view)

    asyncio.run(AsyncClient().get("/"))
    join_raincheck_threads()
    assert ran == ["fast"]


def test_run_in_order(client, set_view, settings):
    settings.RAINCHECK_RUN_ASYNC = False

    def view(request):
        for i in range(5):
            record.schedule(i)

        assert ran == []
        return HttpResponse()

    set_view(view)

    client.get("/")
    assert ran == [0, 1, 2, 3, 4]
