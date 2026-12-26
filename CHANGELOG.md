# 0.6.0

- Fix scheduled functions running too early when requests overlap. Each request now has its own queue, so a function only waits for the request that scheduled it.
- Fix database connections being left open by the threads that run scheduled functions.
- Fix functions that are scheduled outside of a request (e.g. in a management command) never running. They now start straight away.

# 0.5.0

- Add GitHub Actions.

# 0.4.0

- Support `@raincheck()` as decorator.

# 0.3.0

- First version forked from [django-after-response](https://github.com/defrex/django-after-response).
