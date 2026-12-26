import asyncio
import threading
from datetime import timedelta

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.handlers.asgi import ASGIHandler
from django.core.handlers.wsgi import WSGIHandler
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.http import HttpResponse
from django.utils import timezone

pytest.importorskip("django.tasks", reason="Django's tasks were added in 6.0")

from django.tasks import TaskResultStatus, default_task_backend, task, task_backends
from django.tasks.exceptions import InvalidTask
from django.tasks.signals import task_enqueued, task_finished, task_started
from tests import tasks
from tests.helpers import TIMEOUT, asgi_request, join_raincheck_threads, wsgi_request

from dj_raincheck.backends import RaincheckBackend


@pytest.fixture(autouse=True)
def clear_ran():
    tasks.ran.clear()
    yield
    join_raincheck_threads()


@pytest.fixture
def signals():
    """The name, sender, status and result for each of the signals that were sent, in order."""

    sent = []
    receivers = {}

    for name, signal in (
        ("enqueued", task_enqueued),
        ("started", task_started),
        ("finished", task_finished),
    ):

        def receiver(sender, task_result, name=name, **kwargs):
            sent.append((name, sender, task_result.status, task_result))

        signal.connect(receiver)
        receivers[signal] = receiver

    yield sent

    for signal, receiver in receivers.items():
        signal.disconnect(receiver)


@pytest.fixture
def finished(signals):
    """Wait for tasks to be done and return their results, which `enqueue()` doesn't."""

    def _finished():
        join_raincheck_threads()
        return [result for name, _, _, result in signals if name == "finished"]

    return _finished


def test_backend():
    assert isinstance(task_backends["default"], RaincheckBackend)
    assert not default_task_backend.supports_defer
    assert not default_task_backend.supports_get_result
    assert not default_task_backend.supports_priority
    assert default_task_backend.supports_async_task


@pytest.mark.parametrize("func", ["record", "record_async"])
def test_wsgi(set_view, func):
    def view(request):
        getattr(tasks, func).enqueue("task")
        join_raincheck_threads()
        assert tasks.ran == []
        return HttpResponse()

    set_view(view)

    wsgi_request(WSGIHandler())
    join_raincheck_threads()

    assert [name for name, _ in tasks.ran] == ["task"]
    assert tasks.ran[0][1] is not threading.current_thread()


@pytest.mark.parametrize("func", ["record", "record_async"])
def test_asgi(set_view, func):
    ran_in_view = []

    async def view(request):
        getattr(tasks, func).enqueue("enqueue")
        await getattr(tasks, func).aenqueue("aenqueue")
        await asyncio.to_thread(join_raincheck_threads)
        ran_in_view.extend(tasks.ran)
        return HttpResponse()

    set_view(view)

    asyncio.run(asgi_request(ASGIHandler()))
    join_raincheck_threads()

    assert ran_in_view == []
    assert sorted(name for name, _ in tasks.ran) == ["aenqueue", "enqueue"]


def test_asgi_overlapping_requests(set_view):
    async def run():
        scheduled = asyncio.Event()
        release = asyncio.Event()

        async def slow_view(request):
            await tasks.record.aenqueue("slow")
            scheduled.set()
            await release.wait()
            return HttpResponse()

        async def fast_view(request):
            await tasks.record.aenqueue("fast")
            return HttpResponse()

        set_view(slow_view, fast_view)
        handler = ASGIHandler()
        slow = asyncio.ensure_future(asgi_request(handler, "/"))
        await asyncio.wait_for(scheduled.wait(), TIMEOUT)

        await asgi_request(handler, "/1/")
        join_raincheck_threads()
        assert [name for name, _ in tasks.ran] == ["fast"]

        release.set()
        await slow

    asyncio.run(run())
    join_raincheck_threads()
    assert [name for name, _ in tasks.ran] == ["fast", "slow"]


def test_outside_of_a_request():
    tasks.enqueue_another.enqueue()
    join_raincheck_threads()

    assert [name for name, _ in tasks.ran] == ["another"]


def test_run_async_is_false(client, set_view, settings):
    settings.RAINCHECK_RUN_ASYNC = False

    def view(request):
        for i in range(3):
            tasks.record.enqueue(i)

        assert tasks.ran == []
        return HttpResponse()

    set_view(view)
    client.get("/")

    assert tasks.ran == [(i, threading.current_thread()) for i in range(3)]


def test_immediate(client, set_view, settings):
    settings.RAINCHECK_IMMEDIATE = True

    def view(request):
        result = tasks.record.enqueue("task")

        assert tasks.ran == [("task", threading.current_thread())]
        assert result.status == TaskResultStatus.SUCCESSFUL
        assert result.return_value == {"name": "task", "values": [1, 2]}

        # A failure is on the result instead of being raised
        assert tasks.fail.enqueue().status == TaskResultStatus.FAILED
        return HttpResponse()

    set_view(view)

    assert client.get("/").status_code == 200


def test_result(finished):
    before = timezone.now()
    enqueued = tasks.record.enqueue("task")
    (result,) = finished()

    assert result.id == enqueued.id
    assert result.backend == "default"
    assert result.status == TaskResultStatus.SUCCESSFUL
    assert result.return_value == {"name": "task", "values": [1, 2]}
    assert result.errors == []
    assert result.attempts == 1
    assert len(result.worker_ids) == 1
    assert before <= result.enqueued_at <= result.started_at <= result.finished_at
    assert result.last_attempted_at == result.started_at


def test_enqueued_result_does_not_change(finished):
    enqueued = tasks.record.enqueue("task")
    finished()

    assert enqueued.status == TaskResultStatus.READY
    assert enqueued.enqueued_at is not None
    assert enqueued.started_at is None
    assert enqueued.finished_at is None
    assert enqueued.worker_ids == []

    with pytest.raises(ValueError, match="Task has not finished yet"):
        _ = enqueued.return_value

    with pytest.raises(NotImplementedError):
        enqueued.refresh()


@pytest.mark.parametrize(
    ("func", "error"),
    [("fail", ValueError), ("exit_process", SystemExit), ("return_object", TypeError)],
)
def test_failure(finished, caplog, func, error):
    getattr(tasks, func).enqueue()
    tasks.record.enqueue("other")
    results = {result.task.name: result for result in finished()}
    result = results[func]

    assert result.status == TaskResultStatus.FAILED
    assert result.finished_at is not None
    assert [e.exception_class for e in result.errors] == [error]
    assert error.__name__ in result.errors[0].traceback
    assert results["record"].status == TaskResultStatus.SUCCESSFUL

    # Django logs the failure, and it's only logged once
    (log_record,) = [r for r in caplog.records if r.levelname == "ERROR"]
    assert log_record.exc_info[0] is error


def test_signals(signals):
    enqueued = tasks.record.enqueue("task")
    join_raincheck_threads()

    assert [(name, sender) for name, sender, _, _ in signals] == [
        ("enqueued", RaincheckBackend),
        ("started", RaincheckBackend),
        ("finished", RaincheckBackend),
    ]
    assert [status for _, _, status, _ in signals] == ["READY", "RUNNING", "SUCCESSFUL"]
    assert {result.id for _, _, _, result in signals} == {enqueued.id}


def test_takes_context():
    tasks.record_attempt.enqueue("task")
    join_raincheck_threads()

    assert tasks.ran == [("task", 1)]


def test_args_are_isolated(finished):
    values = ["original"]
    enqueued = tasks.change_args.enqueue(values)
    values.append("changed by the caller")
    (result,) = finished()

    assert result.args == [["original", "changed"]]
    assert enqueued.args == [["original"]]


def test_args_must_be_json():
    with pytest.raises(TypeError, match="Unsupported type"):
        tasks.record.enqueue(object())


def test_invalid_tasks():
    with pytest.raises(InvalidTask, match="run_after"):
        tasks.record.using(run_after=timezone.now() + timedelta(days=1))

    with pytest.raises(InvalidTask, match="priority"):
        tasks.record.using(priority=1)

    with pytest.raises(InvalidTask, match="Queue 'missing' is not valid"):
        tasks.record.using(queue_name="missing")

    with pytest.raises(InvalidTask, match="module level"):

        @task
        def nested():
            pass


@pytest.mark.django_db(transaction=True)
def test_database_connection_is_closed():
    tasks.query.enqueue()
    join_raincheck_threads()

    wrapper, raw_connection = tasks.ran[0]
    assert raw_connection is not None
    assert wrapper.connection is None


def test_app_is_not_installed(settings):
    settings.INSTALLED_APPS = []

    with pytest.raises(ImproperlyConfigured, match="'dj_raincheck' must be in INSTALLED_APPS"):
        tasks.record.enqueue("task")

    with pytest.raises(SystemCheckError, match=r"dj_raincheck\.E001"):
        call_command("check")


def test_check():
    call_command("check")
