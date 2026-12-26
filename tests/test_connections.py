import pytest
from django.db import connection, connections, transaction
from django.http import HttpResponse
from tests.helpers import join_raincheck_threads

from dj_raincheck import raincheck


@pytest.fixture
def query():
    """A scheduled function that uses the database, and a list of the connection each call used."""

    used = []

    @raincheck
    def func(*, error=False):
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")

        used.append((connections["default"], connection.connection))

        if error:
            raise ValueError("Test error")

    func.used = used
    return func


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("error", [True, False])
def test_closed_after_a_thread(client, set_view, query, error):
    def view(request):
        query.schedule(error=error)
        return HttpResponse()

    set_view(view)

    client.get("/")
    join_raincheck_threads()

    wrapper, raw_connection = query.used[0]
    assert wrapper is not connections["default"]
    assert raw_connection is not None
    assert wrapper.connection is None


@pytest.mark.django_db
def test_kept_open_in_current_thread(client, set_view, settings, query):
    settings.RAINCHECK_RUN_ASYNC = False

    def view(request):
        query.schedule()
        return HttpResponse()

    set_view(view)

    client.get("/")
    # Outside of a request, and in the caller's own transaction
    with transaction.atomic():
        query.schedule()
        assert connection.in_atomic_block

    assert len(query.used) == 2

    for wrapper, raw_connection in query.used:
        assert wrapper is connections["default"]
        assert wrapper.connection is raw_connection
