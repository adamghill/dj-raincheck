# Changelog

## Unreleased

- **Breaking:** Remove support for Python 3.10.
- **Breaking:** Remove support for Django before 5.2.
- Add support for Python 3.15.

## 0.6.0

- Add `dj_raincheck.backends.RaincheckBackend`, which runs [Django tasks](https://docs.djangoproject.com/en/stable/topics/tasks/) after the current request. It needs Django 6.0+.
- Fix scheduled functions running too early when requests overlap. Each request now has its own queue, so a function only waits for the request that scheduled it.
- Fix database connections being left open by the threads that run scheduled functions.
- Fix functions that are scheduled outside of a request (e.g. in a management command) never running. They now start straight away.

## 0.5.0

- Add GitHub Actions.

## 0.4.0

- Support `@raincheck()` as decorator.

## 0.3.0

- First version forked from [django-after-response](https://github.com/defrex/django-after-response).
