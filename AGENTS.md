# AGENTS.md

`dj-raincheck` runs functions after the response of the current request, in a thread in the same
process. It's for "fire-and-forget" work that is fine to lose: nothing is stored or retried.

## Conventions

Follows [django-lib-conventions](https://github.com/adamghill/django-lib-conventions)
(`../django-lib-conventions/docs/conventions.md`), and not dj-bebop's layer for drop-in libraries.
What's different here:

- It's a fork of [django-after-response](https://github.com/defrex/django-after-response), so
  `LICENSE` and the authors in `pyproject.toml` keep the original ones.
- There is no `just bench` (the reason is in `pyproject.toml`).
- The settings, `RAINCHECK_RUN_ASYNC` and `RAINCHECK_IMMEDIATE`, are from before the convention of
  one `DJ_RAINCHECK` dict. Renaming them would break projects that set them.
- Tests are in `tests/`, not `tests/unit/`. Those marked `slow` only run with `just test -m slow`.

```bash
just sync     # .venv and the git hooks
just check    # lint, type-check and test: run before you commit
just matrix   # every supported Python and Django
```

## How it works

- `store.py`: the queue of each request, and how to find the current one.
- `signals.py`: `request_started` starts a queue. `request_finished` closes it and runs what's in it.
- `runner.py`: runs one function, in a new thread unless `RAINCHECK_RUN_ASYNC` is `False`.
- `decorators.py`: `@raincheck` and `schedule()`.
- `backends.py`: the backend for Django's tasks.

## Rules

- **A function only waits for its own request.** Requests overlap, so never share a queue between
  them.
- **A thread closes the database connections that it opened,** and never those of the caller.
- **Without a current request, a function starts straight away.** It must never wait in a queue that
  nothing will run.
- **Only `backends.py` imports `django.tasks`,** and nothing imports `backends.py`, because Django 5.2
  doesn't have tasks. `tests/test_backends.py` is skipped there.
- Test overlapping requests with real handlers (`tests/helpers.py`) and events, never with `sleep`.

## Django and asgiref internals

Check these for each new release of Django or asgiref:

- `asgiref.sync.SyncToAsync.thread_sensitive_context`: the context variable with the current
  `ThreadSensitiveContext` (`store.py`). Django's `ASGIHandler` enters one for each request, before it
  sends `request_started`. Django 5.2 and 6.0 need this, because they run the receivers in another
  `asyncio` task than the view.
- `asgiref` copies context variables back from the thread of a sync view or receiver, but can skip
  those with an equal value. That's why `RequestQueue` has no `__eq__`.
- `ASGIHandler` sends `request_started` with `scope`, and `WSGIHandler` with `environ`
  (`signals.py`).
- `django.tasks.TaskResult` is a frozen dataclass: `_update_result` in `backends.py` sets its fields,
  including the private `_return_value`, with `object.__setattr__`. `ImmediateBackend` does the same.
- `TaskResult` copies its `args` and `kwargs` when it's created, so that `enqueue()` can return a
  separate copy.
- `django.tasks.base.TaskError` and `django.utils.json.normalize_json` aren't documented.
- Django's receiver of `task_finished` logs the exception that is being handled, so the signal for a
  failed task is sent inside the `except` block.
