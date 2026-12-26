import threading

from django.db import connection, connections
from django.tasks import task

ran = []


@task
def record(name):
    ran.append((name, threading.current_thread()))
    return {"name": name, "values": (1, 2)}


@task
async def record_async(name):
    ran.append((name, threading.current_thread()))
    return name


@task(takes_context=True)
def record_attempt(context, name):
    ran.append((name, context.attempt))


@task
def fail():
    raise ValueError("Test error")


@task
def exit_process():
    raise SystemExit(1)


@task
def return_object():
    return object()


@task
def change_args(values):
    values.append("changed")


@task
def query():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")

    ran.append((connections["default"], connection.connection))


@task
def enqueue_another():
    record.enqueue("another")
