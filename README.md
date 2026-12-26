# dj-raincheck ☔️

> Schedule functions to run after a request in Django without additional infrastructure.

Background tasks are great, but they are often overpowered for certain tasks and can require additional services. `dj-raincheck` is a simpler alternative. It will execute code after the request is complete, without the need for additional background tasks, daemons, or queues.

## Installation 💻

```shell
uv add dj-raincheck

OR

pip install dj-raincheck
```

## Usage 🧑‍🔧

1. Add `dj_raincheck` to your `INSTALLED_APPS` in `settings.py`.

```python
# settings.py

INSTALLED_APPS = (
    ...
    "dj_raincheck",
)
```

2. Create a function that you want to run after the current request/response lifecycle.

```python
# tasks.py

from django.core.mail import send_mail
from dj_raincheck import raincheck

@raincheck
def send_email(to: str, subject: str, body: str) -> None:
    send_mail(subject, body, 'me@example.com', [to])
```

3. Queue the function in view code to be run after the current request/response lifecycle by calling its `schedule` method and passing in the necessary args or kwargs.

```python
# views.py

from .tasks import send_email

# Function-based view example
def index(request):
    ...

    send_email.schedule('customer@example.com', 'Confirm Signup', body)

    return render(...)

# Class-based view example
class IndexView(View):
    def get(self, request, *args, **kwargs):
        ...

        send_email.schedule('customer@example.com', 'Confirm Signup', body)

        return render(...)
```

### Transactions

Database changes made by the view are committed before scheduled functions run, including with `ATOMIC_REQUESTS`.

[Outside of a request](#outside-of-a-request-) there is no response to wait for, so inside of a transaction use `transaction.on_commit` to make sure that the function can see the changes.

```python
from django.db import transaction

with transaction.atomic():
    order = Order.objects.create()
    transaction.on_commit(lambda: send_receipt.schedule(order.id))
```

## Outside of a request ⛺

When there is no current request, `schedule()` starts the function straight away. It still runs in a new thread, unless `RAINCHECK_RUN_ASYNC` is `False`. This happens in:

- management commands and the shell (the process waits for the functions to finish before it exits)
- scheduled functions that schedule another function
- `asyncio` tasks that are still running after their request has finished
- threads started by a view with `threading.Thread`, because Python doesn't tell them which request they belong to (use `contextvars.copy_context().run` as the thread's target, or `asgiref`'s `sync_to_async`, to wait for the request)
- views called by Django's `AsyncClient` in tests, only for Django 5.2 and 6.0 (requests from an ASGI server and from `Client` are not affected)

## Django Tasks 📋

Django 6.0 added a [tasks framework](https://docs.djangoproject.com/en/stable/topics/tasks/). `dj-raincheck` includes a backend for it, so you can write ordinary Django tasks and have them run after the current request/response lifecycle. `@raincheck` isn't needed for these, and also works with Django 5.2.

1. Add `dj_raincheck` to your `INSTALLED_APPS` and use its backend in `settings.py`.

```python
# settings.py

INSTALLED_APPS = (
    ...
    "dj_raincheck",
)

TASKS = {"default": {"BACKEND": "dj_raincheck.backends.RaincheckBackend"}}
```

2. Create a task.

```python
# tasks.py

from django.core.mail import send_mail
from django.tasks import task

from .models import Order

@task
def send_receipt(order_id: int) -> None:
    order = Order.objects.get(id=order_id)
    send_mail("Your receipt", order.receipt, "me@example.com", [order.email])
```

3. Enqueue the task in view code. `await send_receipt.aenqueue(order.id)` works in async views.

```python
# views.py

from .tasks import send_receipt

def checkout(request):
    order = Order.objects.create(...)
    send_receipt.enqueue(order.id)

    return render(...)
```

Everything above about [transactions](#transactions) and running [outside of a request](#outside-of-a-request-) is the same for tasks, and so are the settings below.

### Limits

- Arguments and return values have to be JSON-friendly, so pass an ID instead of a model instance.
- Tasks can't be delayed with `run_after` or have a `priority`. Django raises `InvalidTask` for either one.
- Results can't be looked up later. `enqueue()` returns a result that always has the `READY` status and doesn't change when the task runs. To know how a task went, use Django's [`task_finished`](https://docs.djangoproject.com/en/stable/ref/signals/#django.tasks.signals.task_finished) signal or its `django.tasks` logger, which logs failures. The exception is `RAINCHECK_IMMEDIATE`, where the task is already done, so the returned result has its status, return value and errors.
- Tasks aren't persisted, so any that haven't finished are lost if the process dies. They aren't retried either.

When you outgrow these limits, you can switch to a backend that stores tasks in a database by changing `TASKS`. The tasks and the code that enqueues them can stay the same.

## Settings ⚙️

### `RAINCHECK_RUN_ASYNC`

`True` by default. Set to `False` to execute the jobs in the current thread as opposed to starting a new thread for each function.

NOTE: This is primarily for debugging purposes. When set to `False`, Django will wait for all scheduled functions to complete before closing the request, which can significantly increase response times.

### `RAINCHECK_IMMEDIATE`

`False` by default. Set to `True` to execute scheduled functions immediately when `schedule()` is called, rather than queuing them to run after the response is completed.

NOTE: When set to `True`, functions will execute synchronously during the request/response cycle. An exception in a function is raised by `schedule()`, but an exception in a Django task is stored on the result that `enqueue()` returns.

## How does this work? ✨

1. `dj-raincheck` attaches callbacks to the [`request_started`](https://docs.djangoproject.com/en/stable/ref/signals/#django.core.signals.request_started) and [`request_finished`](https://docs.djangoproject.com/en/stable/ref/signals/#django.core.signals.request_finished) signals provided by Django, and gives each request its own queue
2. Using the `@raincheck` decorator adds a `schedule` function to the original function
3. Calling `schedule()` adds the original function, args, and kwargs to the current request's queue
4. When the current request is complete, `dj-raincheck` takes all scheduled functions from its queue and starts a new thread for each one
5. When a function is done, the database connections that its thread opened are closed

## Drawbacks 😢

`dj-raincheck` does not persist data to the disk or a database, so there are no guarantees if will be executed if the current request thread hangs or dies.

This is an explicit design trade-off to provide operational simplicity. `dj-raincheck` is useful for "fire-and-forget" tasks which, if they happen to fail, would be ok. If an application requires transactional guarantees, I recommend using [django-tasks](https://github.com/RealOrangeOne/django-tasks) instead.

## Supported Webservers 🕸️

- ✅ Django development server
- ✅ `gunicorn`
- ✅ `uvicorn`
- 🤷 `uWSGI` (might require [enabling threads](https://uwsgi-docs.readthedocs.io/en/latest/WSGIquickstart.html#a-note-on-python-threads))

Please make a PR for other production webservers with your findings.

## Inspiration 🙏

- Forked from [django-after-response](https://github.com/defrex/django-after-response)

## License

[MIT](LICENSE)
