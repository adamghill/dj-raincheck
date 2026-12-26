"""A backend for Django's tasks framework.

It needs Django 6.0+, so nothing else in this package imports it.
"""

from dataclasses import replace
from traceback import format_exception
from typing import Any

from django.apps import apps
from django.conf import settings
from django.core import checks
from django.core.exceptions import ImproperlyConfigured
from django.tasks import Task, TaskContext, TaskResult, TaskResultStatus
from django.tasks.backends.base import BaseTaskBackend
from django.tasks.base import TaskError
from django.tasks.signals import task_enqueued, task_finished, task_started
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.json import normalize_json

from dj_raincheck.runner import schedule_function

NOT_INSTALLED_MESSAGE = "'dj_raincheck' must be in INSTALLED_APPS"


def _update_result(task_result: TaskResult, **fields: Any) -> None:
    """Set fields on a result.

    Results are frozen, and Django has no public way for a backend to update one or to set its
    return value (`_return_value`). This does the same as the backends that are included in Django.
    """

    for name, value in fields.items():
        object.__setattr__(task_result, name, value)


class RaincheckBackend(BaseTaskBackend):
    """Runs tasks after the response of the request that enqueued them.

    This is what `schedule()` does for functions.
    """

    supports_defer = False
    supports_async_task = True
    supports_get_result = False
    # Tasks each start in their own thread at about the same time, so there is no order to
    # prioritize
    supports_priority = False

    def __init__(self, alias: str, params: dict[str, Any]):
        super().__init__(alias, params)
        self.worker_id = get_random_string(32)

    def check(self, **kwargs: Any) -> list[checks.CheckMessage]:
        messages = [*super().check(**kwargs)]

        if not apps.is_installed("dj_raincheck"):
            messages.append(
                checks.Error(
                    NOT_INSTALLED_MESSAGE,
                    hint=(
                        f"The '{self.alias}' backend in TASKS needs it to know when a request has "
                        "finished."
                    ),
                    id="dj_raincheck.E001",
                )
            )

        return messages

    def enqueue(self, task: Task, args: Any, kwargs: Any) -> TaskResult:
        """Queue up a task to run after the current request, or now if there is no current request.

        The returned result is a copy that stays as it was when the task was enqueued, because the
        original is updated by another thread. With `RAINCHECK_IMMEDIATE`, the task is already done
        so its actual result is returned.
        """

        # Without the app no request has a queue, so tasks would run too early
        if not apps.is_installed("dj_raincheck"):
            raise ImproperlyConfigured(NOT_INSTALLED_MESSAGE)

        self.validate_task(task)

        task_result = TaskResult(
            task=task,
            id=get_random_string(32),
            status=TaskResultStatus.READY,
            enqueued_at=timezone.now(),
            started_at=None,
            last_attempted_at=None,
            finished_at=None,
            args=args,
            kwargs=kwargs,
            backend=self.alias,
            errors=[],
            worker_ids=[],
        )
        task_enqueued.send(type(self), task_result=task_result)

        if getattr(settings, "RAINCHECK_IMMEDIATE", False):
            self._execute_task(task_result)

            return task_result

        # Creating a `TaskResult` also copies its `args` and `kwargs`
        enqueued_result = replace(task_result, errors=[], worker_ids=[])
        schedule_function(self._execute_task, (task_result,), {})

        return enqueued_result

    def _execute_task(self, task_result: TaskResult) -> None:
        """Execute the task and update its result with the outcome."""

        task = task_result.task
        started_at = timezone.now()

        _update_result(
            task_result,
            status=TaskResultStatus.RUNNING,
            started_at=started_at,
            last_attempted_at=started_at,
        )
        task_result.worker_ids.append(self.worker_id)
        task_started.send(type(self), task_result=task_result)

        context = [TaskContext(task_result=task_result)] if task.takes_context else []

        try:
            return_value = normalize_json(
                task.call(*context, *task_result.args, **task_result.kwargs)
            )
        except KeyboardInterrupt:
            raise
        except BaseException as e:  # noqa: BLE001 - any failure of a task goes on its result
            exception_type = type(e)
            task_result.errors.append(
                TaskError(
                    exception_class_path=f"{exception_type.__module__}.{exception_type.__qualname__}",
                    traceback="".join(format_exception(e)),
                )
            )
            _update_result(task_result, finished_at=timezone.now(), status=TaskResultStatus.FAILED)
            # Send this while handling the exception, because Django's receiver logs the current
            # exception
            task_finished.send(type(self), task_result=task_result)
        else:
            _update_result(
                task_result,
                _return_value=return_value,
                finished_at=timezone.now(),
                status=TaskResultStatus.SUCCESSFUL,
            )
            task_finished.send(type(self), task_result=task_result)
